"""Regressions for problems found in live runs: naming, filtering, ICP splitting, quota fallback and time limits."""
import os
import time
import unittest
from unittest.mock import MagicMock, patch

from google.genai.errors import ClientError

# Graph tests must never reach the paid per-company evidence search, even when .env has a Tavily key.
os.environ["EVIDENCE_SEARCH"] = "false"
os.environ["TAVILY_PAGE_READS"] = "false"
os.environ["SIGNALS_SEARCH"] = "false"
import tools.llm as llm
from agent.runtime import RunContext, current_run
from tools.scorer import split_icp_clauses, criterion_inputs, score_lead
from tools.search import (_is_editorial_or_listicle, build_search_queries, company_display_name,
                          extract_company_info, merge_duplicate_leads, search_icp_terms)
from tools.urls import clean_url, profile_kind


def keep(url, title=""):
    url = clean_url(url)
    kind = profile_kind(url)
    return kind != "directory" and not _is_editorial_or_listicle(url, title, kind)


class NamingTests(unittest.TestCase):
    def test_profile_subpages_use_the_company_slug(self):
        cases = {
            ("https://www.crunchbase.com/organization/jet-hr/news_and_analysis", "Jet HR - News"): "Jet HR",
            ("https://www.crunchbase.com/organization/fluid-hr/profiles_and_contacts", "Profiles & Contacts"): "Fluid Hr",
            ("https://www.crunchbase.com/organization/accounting-seed/financial_details",
             "Accounting Seed - Financial Details"): "Accounting Seed",
            ("https://www.linkedin.com/company/unaai", "Una AI"): "Una AI",
            ("https://www.crunchbase.com/organization/gavel-gown-software",
             "Gavel & Gown Software - Crunchbase Company Profile & Funding"): "Gavel & Gown Software",
            ("https://www.ycombinator.com/companies/cranston-ai",
             "Cranston AI: AI Tax prep and accounting software for CPA firms"): "Cranston AI",
            ("https://cr.linkedin.com/company/stovall-construction-inc-", "Stovall Construction, Inc. | LinkedIn"):
                "Stovall Construction, Inc.",
        }
        for (url, title), expected in cases.items():
            with self.subTest(url=url):
                self.assertEqual(company_display_name(clean_url(url), title), expected)

    def test_title_that_disagrees_with_profile_slug_is_not_trusted(self):
        url = clean_url("https://www.crunchbase.com/organization/patagonia-health")
        self.assertEqual(company_display_name(url, "A Free, Integrated Cloud-Based EHR"), "Patagonia Health")

    def test_generic_page_titles_fall_back_to_the_site_name(self):
        self.assertEqual(company_display_name(clean_url("https://www.getpliant.com/en/"), "Press"), "Getpliant")
        self.assertEqual(extract_company_info({"url": "https://pentera.io/", "title": "Pentera | Exposure Management",
                                               "content": "x"})["company_name"], "Pentera")


class FilterTests(unittest.TestCase):
    def test_non_company_pages_seen_in_live_runs_are_rejected(self):
        for url in [
            "https://temporal.io/careers/a1e22a53-a8c2-410d-9385-814a488dd6c1",
            "https://www.getpliant.com/en/press",
            "https://wearerevamped.com/remote-jobs",
            "https://www.facebook.com/NTXDirtworx/videos/call-for-your-free-quote/765437322701649",
            "https://www.bizbuysell.com/building-and-construction-businesses-for-sale",
            "https://gregslist.com/size/medium",
            "https://cutshort.io/companies/saas",
            "https://www.ycombinator.com/companies/spenmo/jobs/Y8MmRct-senior-software-engineer",
        ]:
            with self.subTest(url=url):
                self.assertFalse(keep(url))

    def test_company_pages_are_kept(self):
        for url in ["https://pentera.io/", "https://www.bitsight.com/", "https://www.ycombinator.com/companies/bluebook",
                    "https://www.linkedin.com/company/accounting-seed", "https://acme.example/products/payroll"]:
            with self.subTest(url=url):
                self.assertTrue(keep(url))

    def test_duplicate_companies_from_different_sites_are_merged(self):
        raw = [
            {"url": "https://www.crunchbase.com/organization/accounting-seed", "title": "Accounting Seed - Crunchbase",
             "content": "crunchbase text"},
            {"url": "https://www.linkedin.com/company/accounting-seed", "title": "Accounting Seed | LinkedIn",
             "content": "linkedin text"},
            {"url": "https://www.linkedin.com/company/bluebook", "title": "Bluebook", "content": "other"},
        ]
        leads = merge_duplicate_leads([extract_company_info(r) for r in raw])
        self.assertEqual([lead["company_name"] for lead in leads], ["Accounting Seed", "Bluebook"])
        self.assertEqual([s["id"] for s in leads[0]["sources"]], ["s0", "s1"])
        self.assertEqual({s["text"] for s in leads[0]["sources"]}, {"crunchbase text", "linkedin text"})


class IcpTests(unittest.TestCase):
    def test_thousands_separators_do_not_split_requirements(self):
        self.assertEqual(split_icp_clauses("Headquartered in Germany, 1,000+ employees"),
                         ["Headquartered in Germany", "1,000+ employees"])
        self.assertEqual(split_icp_clauses("$1,000,000+ ARR; Europe"), ["$1,000,000+ ARR", "Europe"])
        self.assertEqual(split_icp_clauses("US-based,50-200 employees"), ["US-based", "50-200 employees"])

    def test_search_queries_leave_size_and_funding_to_the_scorer(self):
        self.assertEqual(search_icp_terms("US-based, 10-50 employees, bootstrapped or seed"), "US-based")
        self.assertEqual(search_icp_terms("Europe-based, Series A or Series B, B2B selling to hospitals"),
                         "Europe-based B2B selling to hospitals")
        for query in build_search_queries("Accounting software", "US-based, 10-50 employees, seed"):
            self.assertNotIn("employees", query)
            self.assertNotIn("seed", query.lower())
        requirements = [r["requirement"] for r in criterion_inputs("X", "US-based, 10-50 employees, seed")]
        self.assertIn("ICP requirement: 10-50 employees", requirements)


def quota_error():
    return ClientError(429, {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED",
                                       "message": "You exceeded your current quota, please check your plan."}})


def reset_model_state():
    for state in (llm._BLOCKED_UNTIL, llm._NEXT_ALLOWED_AT, llm._LAST_USED):
        state.clear()


class ProviderAndTimeTests(unittest.TestCase):
    def setUp(self):
        reset_model_state()
        self.env = patch.dict(os.environ, {"GEMINI_API_KEY": "test", "GEMINI_MODEL": "primary-model",
                                           "GEMINI_FALLBACK_MODEL": "fallback-model", "GEMINI_RPM": ""})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        reset_model_state()

    def test_exhausted_primary_model_is_skipped_on_later_calls(self):
        from pydantic import BaseModel

        class Out(BaseModel):
            ok: bool

        models = []

        def generate(model, contents, config):
            models.append(model)
            if model == "primary-model":
                raise quota_error()
            response = MagicMock()
            response.text = '{"ok": true}'
            return response

        client = MagicMock()
        client.__enter__.return_value.models.generate_content.side_effect = generate
        with patch("tools.llm.genai.Client", return_value=client):
            for _ in range(3):
                self.assertTrue(llm.complete_json("x", {}, Out).ok)
        self.assertEqual(models, ["primary-model", "fallback-model", "fallback-model", "fallback-model"])

    def test_waits_never_run_past_the_deadline(self):
        context = RunContext(deadline=time.monotonic() + 0.2)
        start = time.monotonic()
        context.wait(10)
        self.assertLess(time.monotonic() - start, 1)

    def test_scoring_degrades_instead_of_losing_the_run_near_the_deadline(self):
        lead = extract_company_info({"url": "https://acme.example/", "title": "Acme", "content": "Acme makes HR software."})
        context = RunContext(deadline=time.monotonic() + 20)
        token = current_run.set(context)
        try:
            with patch("tools.scorer.complete_json") as llm_call:
                result = score_lead(lead, "US-based", "HR")
            llm_call.assert_not_called()
        finally:
            current_run.reset(token)
        self.assertEqual(result["scoring_status"], "time_limit")
        self.assertEqual(result["qualification_status"], "needs_review")

    def test_graph_finishes_as_partial_when_time_runs_short(self):
        from agent.graph import build_graph
        raw = [{"url": f"https://co{i}.example/", "title": f"Co {i}", "content": "text"} for i in range(3)]
        context = RunContext(deadline=time.monotonic() + 25)
        token = current_run.set(context)
        try:
            with patch("agent.graph.search_companies", return_value={"results": raw, "error": None, "queries_used": []}), \
                 patch("agent.graph.enrich_all_leads", side_effect=lambda leads: leads):
                result = build_graph().invoke(dict(
                    target_industry="HR", icp_description="US-based", sender_context="pitch", qualification_criteria=[],
                    num_leads=3, leads=[], errors=[], search_queries=[], is_complete=False, final_summary=""))
        finally:
            current_run.reset(token)
        self.assertEqual(result["status"], "partial")
        self.assertEqual({lead["scoring_status"] for lead in result["leads"]}, {"time_limit"})
        self.assertTrue(any("time limit" in error for error in result["errors"]))


class SecondRoundTests(unittest.TestCase):
    """Problems seen in the 20-company digital-health and accounting runs."""

    def test_more_non_company_pages_are_rejected(self):
        for url, title in [
            ("https://tavily.com/knowledge/company/XGpiEuxQxVWd", "Digital Health"),
            ("https://commercetools.com/solutions/for-healthcare", "Healthcare eCommerce Platform & Procurement"),
            ("https://www.salesforce.com/healthcare/b2b-healthcare-marketing", "B2B Healthcare Marketing"),
            ("https://example.org/", "European Digital Health Association"),
            ("https://example.com/", "Cybersecurity companies headquartered in Germany"),
        ]:
            with self.subTest(url=url):
                self.assertFalse(keep(url, title))

    def test_website_taglines_are_not_used_as_company_names(self):
        self.assertEqual(company_display_name(clean_url("https://taxdome.com/"),
                                              "Practice management software for accountants"), "Taxdome")
        self.assertEqual(company_display_name(clean_url("https://tax.thomsonreuters.com/us/en/cs-professional-suite"),
                                              "Accounting practice management software"), "Thomsonreuters")
        self.assertEqual(company_display_name(clean_url("https://www.getcanopy.com/"), "Canopy | Tax practice"), "Canopy")
        self.assertEqual(company_display_name(clean_url("https://acme.co.uk/"), "Acme Payments"), "Acme Payments")

    def test_trade_bodies_and_investors_are_dropped_unless_investors_are_wanted(self):
        from tools.search import drop_non_target_organisations

        def lead(name, text):
            return {"company_name": name, "sources": [{"text": text}]}
        leads = [
            lead("MedTech Europe", "MedTech Europe is the European trade association for the medical technology industry."),
            lead("Hpi Ventures", "Early-stage fund."),
            lead("Tapio Capital", "Tapio Capital is an early-stage venture capital firm built for founders."),
            lead("Founda", "Founda is a Dutch digital health company connecting hospitals and patients."),
        ]
        self.assertEqual([l["company_name"] for l in drop_non_target_organisations(leads, "Digital health")], ["Founda"])
        self.assertEqual([l["company_name"] for l in drop_non_target_organisations(leads, "Venture capital")],
                         ["Hpi Ventures", "Tapio Capital", "Founda"])

    def test_trade_body_revealed_only_by_a_later_source_is_dropped(self):
        from tools.search import drop_non_target_organisations
        medtech = {"company_name": company_display_name(clean_url("https://www.medtecheurope.org/"),
                                                        "MedTech Europe, from diagnosis to cure"),
                   "sources": [{"text": "Europe's medical technology sector delivers world-class solutions."},
                               {"text": "About us. MedTech Europe is the European trade association representing "
                                        "the medical technology industries."}]}
        agency = {"company_name": "European Health and Digital Executive Agency", "sources": [{"text": "Funding calls."}]}
        member = {"company_name": "Founda", "sources": [{"text": "Founda is a member of a digital health association."}]}
        self.assertEqual(medtech["company_name"], "MedTech Europe")
        self.assertEqual([l["company_name"] for l in drop_non_target_organisations([medtech, agency, member], "Digital health")],
                         ["Founda"])


class QuickWinTests(unittest.TestCase):
    """Short quotes, partial page reads, websites found in profiles, and two models side by side."""

    def setUp(self):
        reset_model_state()
        self.env = patch.dict(os.environ, {"GEMINI_API_KEY": "test", "GEMINI_MODEL": "model-a",
                                           "GEMINI_FALLBACK_MODEL": "model-b", "GEMINI_RPM": "",
                                           "GEMINI_SPREAD_LOAD": "true"})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        reset_model_state()

    def test_short_verbatim_quote_no_longer_fails_the_company_and_is_shown_in_context(self):
        from tools.scorer import Assessment, apply_assessment
        text = "Industry: Software Development. ## Employees - Now: 450 [...] ## Products and services"
        lead = {"company_name": "Karbon", "sources": [{"id": "s0", "url": "https://x.example", "text": text,
                                                       "kind": "evidence_search", "retrieved_at": "t"}]}
        requirements = criterion_inputs("Accounting software", "1,000+ employees")
        raw = {"score": 30, "reason": "Too small.", "facts": [
                   {"field": "employees", "value": "450", "citation": {"source_id": "s0", "quote": "Now: 450"}}],
               "criteria": [{"id": "c0", "verdict": "unknown", "citations": []},
                            {"id": "c1", "verdict": "mismatch", "citations": [{"source_id": "s0", "quote": "Now: 450"}]}]}
        result = apply_assessment(lead, Assessment.model_validate(raw), requirements)
        quote = result["criteria"][1]["citations"][0]["quote"]
        self.assertIn("Employees - Now: 450", quote)
        self.assertEqual(result["facts"]["employees"]["value"], "450")
        self.assertEqual(result["qualification_status"], "not_qualified")
        bad = dict(raw, criteria=[raw["criteria"][0], {"id": "c1", "verdict": "match",
                                                       "citations": [{"source_id": "s0", "quote": "Now: 12"}]}])
        checked = apply_assessment(lead, Assessment.model_validate(bad), requirements)["criteria"][1]
        # The invented short quote is dropped; the verified headcount fact still decides the requirement.
        self.assertNotIn("Now: 12", " ".join(c["quote"] for c in checked["citations"]))
        self.assertEqual(checked["verdict"], "mismatch")
        self.assertEqual(checked["rule_note"], "450 employees is outside 1,000+")

    def test_website_is_found_in_profile_text_only_when_the_domain_matches(self):
        from tools.search import resolve_website

        def lead(name, text):
            return {"company_name": name, "sources": [{"text": text}]}
        self.assertEqual(resolve_website(lead("Founda", "Website: http://www.foundahealth.com Industry: Hospitals")),
                         "http://www.foundahealth.com/")
        self.assertEqual(resolve_website(lead("Mudrantar Corp", "See www.mudrantar.com.")), "https://www.mudrantar.com/")
        self.assertEqual(resolve_website(lead("OfficeTools by CARET", "Website: www.officetools.com")),
                         "https://www.officetools.com/")
        for text in ["Website: https://www.unrelated-agency.com", "https://www.linkedin.com/company/founda",
                     "https://twitter.com/founda", "https://founda.medium.com/post", "no links here"]:
            with self.subTest(text=text):
                self.assertEqual(resolve_website(lead("Founda", text)), "")

    def test_enrichment_reads_the_website_found_in_a_profile(self):
        from tools.scraper import enrich_lead
        lead = {"company_name": "Founda", "website": "", "profile_url": "https://www.linkedin.com/company/founda",
                "sources": [{"id": "s0", "text": "Website: https://www.foundahealth.com", "url": "u", "kind": "k",
                             "retrieved_at": "t"}]}
        page = "<html><body><p>" + "Founda connects hospitals across Europe. " * 5 + "</p></body></html>"
        with patch("tools.scraper.fetch_html", return_value=(page, "https://www.foundahealth.com/about")) as fetch:
            result = enrich_lead(lead)
        self.assertEqual(fetch.call_args.args[0], "https://www.foundahealth.com/")
        self.assertEqual(result["website"], "https://www.foundahealth.com/")
        self.assertEqual(result["website_source"], "found_in_profile")
        self.assertEqual(result["enrichment_status"], "enriched")
        self.assertEqual(result["sources"][-1]["kind"], "company_page")

    def test_requests_alternate_between_models_and_respect_each_models_pace(self):
        self.assertEqual([llm._reserve_model(llm.candidate_models())[0] for _ in range(4)],
                         ["model-a", "model-b", "model-a", "model-b"])
        reset_model_state()
        with patch.dict(os.environ, {"GEMINI_RPM": "60"}):
            waits = [llm._reserve_model(llm.candidate_models()) for _ in range(4)]
        self.assertEqual([m for m, _ in waits], ["model-a", "model-b", "model-a", "model-b"])
        self.assertLess(waits[1][1], 0.1)             # the second model has its own free slot
        self.assertAlmostEqual(waits[2][1], 1.0, 1)   # model-a waits for its own 60-per-minute pace

    def test_spreading_can_be_turned_off(self):
        with patch.dict(os.environ, {"GEMINI_SPREAD_LOAD": "false"}):
            self.assertEqual(llm.candidate_models(), ["model-a"])
            llm._block_model("model-a", 60)
            self.assertEqual(llm.candidate_models(), ["model-b"])


class RuleTests(unittest.TestCase):
    """Code, not the model, decides headcount and funding-stage requirements from verified quotes."""

    def test_requirement_parsing(self):
        from tools.rules import allowed_stages, classify_requirement, employee_range
        self.assertEqual(employee_range("10-50 employees"), (10, 50))
        self.assertEqual(employee_range("1,000+ employees"), (1000, float("inf")))
        self.assertEqual(employee_range("under 200 staff"), (0, 200))
        self.assertEqual(sorted(allowed_stages("Series A or Series B")), ["series_a", "series_b"])
        self.assertEqual(sorted(allowed_stages("bootstrapped or seed")), ["bootstrapped", "pre_seed", "seed"])
        self.assertEqual(sorted(allowed_stages("seed to Series B")), ["pre_seed", "seed", "series_a", "series_b"])
        self.assertIsNone(classify_requirement("ICP requirement: Series A funded with 50-200 employees"))
        self.assertIsNone(classify_requirement("Industry: Seed-stage VC"))
        self.assertIsNone(classify_requirement("ICP requirement: US-based"))

    def test_evidence_parsing_from_real_quotes(self):
        from tools.rules import employee_count, latest_stage
        inf = float("inf")
        for text, expected in [("Canopy Tax had 217 employees in December 2024", (217, 217)),
                               ("## Headcount - Now: 31", (31, 31)), ("Company size: 51-200 employees", (51, 200)),
                               ("Team Size:4", (4, 4)), ("Powered by a workforce of 1000+ professionals", (1000, inf)),
                               ("Trusted by 3,500+ organizations", None), ("Employees grew 30% last year", None)]:
            with self.subTest(text=text):
                self.assertEqual(employee_count(text), expected)
        for text, expected in [("Last round: Pre Seed Round 2019-03-03", "pre_seed"),
                               ("raised $40 million in Series B funding", "series_b"),
                               ("Series A 2024-12-11 13.00M USD - Seed Round 2023 - Pre Seed Round", "series_a"),
                               ("Latest Deal Type Early Stage VC", None),
                               ("The company was acquired by Intuit in 2021", "acquired")]:
            with self.subTest(text=text):
                self.assertEqual(latest_stage(text), expected)

    def test_rules_override_the_model_and_block_unverifiable_matches(self):
        from tools.rules import apply_rules

        def criterion(requirement, verdict, *quotes):
            return {"id": "c1", "requirement": requirement, "verdict": verdict,
                    "citations": [{"quote": q, "url": "u", "kind": "k", "retrieved_at": "t", "source_id": "s0"}
                                  for q in quotes]}
        results = apply_rules([
            criterion("ICP requirement: 10-50 employees", "mismatch", "## Headcount - Now: 31"),
            criterion("ICP requirement: bootstrapped or seed", "match", "Latest Deal Type Early Stage VC"),
            criterion("ICP requirement: Series A or Series B", "match", "Its latest funding round was a Seed round."),
            criterion("ICP requirement: US-based", "match", "Headquarters: Austin, Texas"),
        ], {})
        self.assertEqual([r["verdict"] for r in results], ["match", "unknown", "mismatch", "match"])
        self.assertEqual(results[0]["rule_note"], "31 employees is within 10-50")
        self.assertEqual(results[0]["checked_by"], "rule")
        self.assertNotIn("checked_by", results[3])  # location is still judged by the model

    def test_verified_fact_decides_when_the_model_left_it_unknown(self):
        from tools.rules import apply_rules
        fact = {"status": "source_supported", "value": "217",
                "citation": {"quote": "Canopy Tax had 217 employees in December 2024.", "url": "u", "kind": "k",
                             "retrieved_at": "t", "source_id": "s1"}}
        [result] = apply_rules([{"id": "c1", "requirement": "ICP requirement: 10-50 employees", "verdict": "unknown",
                                 "citations": []}], {"employees": fact})
        self.assertEqual(result["verdict"], "mismatch")
        self.assertEqual(result["citations"][0]["quote"], "Canopy Tax had 217 employees in December 2024.")


class EvidenceSearchTests(unittest.TestCase):
    def test_company_name_matching_is_whole_word_and_ignores_legal_suffixes(self):
        from tools.evidence import core_name, mentions_company
        self.assertEqual(core_name("Stovall Construction, Inc."), "Stovall Construction")
        self.assertTrue(mentions_company("Stovall Construction is family owned", "Stovall Construction, Inc."))
        self.assertTrue(mentions_company("Accounting-Seed raised a Series B", "Accounting Seed"))
        self.assertFalse(mentions_company("I play the ukulele", "Uku"))
        self.assertFalse(mentions_company("anything", "AB"))

    def test_only_results_about_the_company_are_added(self):
        from tools import evidence
        client = MagicMock()
        client.search.return_value = {"usage": {"credits": 1}, "results": [
            {"url": "https://news.example/a", "title": "Founda raises Series A",
             "content": "Founda, based in Amsterdam, has 60 employees."},
            {"url": "https://news.example/b", "title": "Other company", "content": "Medinas raised a seed round."},
            {"url": "https://founda.example/", "title": "Already a source", "content": "Founda home"},
        ]}
        lead = {"company_name": "Founda", "sources": [
            {"id": "s0", "url": "https://founda.example/", "text": "x", "kind": "search_snippet", "retrieved_at": "t"}]}
        context = RunContext()
        token = current_run.set(context)
        try:
            result = evidence.add_evidence(lead, client, "Digital health")
        finally:
            current_run.reset(token)
        self.assertEqual([s["url"] for s in result["sources"]], ["https://founda.example/", "https://news.example/a"])
        self.assertEqual(result["sources"][1]["id"], "s1")
        self.assertEqual(result["sources"][1]["kind"], "evidence_search")
        self.assertEqual(result["evidence_status"], "found")
        self.assertEqual(context.metrics["search_credits"], 1)
        self.assertIn('"Founda"', client.search.call_args.kwargs["query"])
        self.assertEqual(len(lead["sources"]), 1)  # the input lead is not mutated

    def test_search_failure_keeps_the_lead(self):
        from tools import evidence
        client = MagicMock()
        client.search.side_effect = RuntimeError("provider down")
        result = evidence.add_evidence({"company_name": "Founda", "sources": []}, client, "Digital health")
        self.assertEqual(result["evidence_status"], "unavailable")

    def test_only_facts_the_requirements_need_are_looked_for(self):
        from tools import evidence
        needed = evidence.needed_facts(criterion_inputs("Accounting software", "US-based, 10-50 employees, seed"))
        self.assertEqual(needed, {"location", "size", "funding"})
        self.assertEqual(evidence.needed_facts(criterion_inputs("Developer tools", "Open-source core product")), set())
        lead = {"sources": [{"text": "Headquarters: Austin, Texas. Company size: 11-50 employees."}]}
        self.assertEqual(evidence.missing_facts(lead, needed), {"funding"})
        self.assertIn('"Acme" Accounting software funding round',
                      evidence.evidence_query({"company_name": "Acme Inc."}, "Accounting software", {"funding"}))

    def test_fact_search_is_skipped_for_companies_that_already_have_the_facts(self):
        from tools import evidence
        complete = {"company_name": "Done", "sources": [{"text": "Based in Austin. 31 employees. Raised a Seed round."}]}
        missing = {"company_name": "Founda", "sources": [{"text": "Founda is a Dutch health company."}]}
        client = MagicMock()
        client.search.return_value = {"results": [], "usage": {"credits": 1}}
        with patch.dict(os.environ, {"EVIDENCE_SEARCH": "true", "TAVILY_API_KEY": "x", "SEARCH_PROVIDER": "tavily"}), \
             patch("tools.evidence.TavilyClient", return_value=client):
            result = evidence.add_evidence_to_leads([complete, missing], "Digital health", {"location", "size", "funding"})
        self.assertEqual(client.search.call_count, 1)
        self.assertIn('"Founda"', client.search.call_args.kwargs["query"])
        self.assertEqual([r["evidence_status"] for r in result], ["not_needed", "none_found"])

    def test_profile_pages_are_read_in_one_batch_and_attached(self):
        from tools import evidence
        client = MagicMock()
        client.extract.return_value = {"usage": {"credits": 1}, "failed_results": [{"url": "https://www.linkedin.com/company/b"}],
                                       "results": [{"url": "https://www.ycombinator.com/companies/a/",
                                                    "raw_content": "A  Founded:2024 Team Size:4 Location:Stockholm, Sweden"}]}
        leads = [{"company_name": "A", "profile_url": "https://www.ycombinator.com/companies/a", "sources": []},
                 {"company_name": "B", "profile_url": "https://www.linkedin.com/company/b", "sources": []},
                 {"company_name": "C", "profile_url": "", "sources": []}]
        context = RunContext()
        token = current_run.set(context)
        try:
            with patch.dict(os.environ, {"TAVILY_PAGE_READS": "true", "TAVILY_API_KEY": "x", "SEARCH_PROVIDER": "tavily"}), \
                 patch("tools.evidence.TavilyClient", return_value=client):
                result = evidence.read_profile_pages(leads)
        finally:
            current_run.reset(token)
        self.assertEqual(client.extract.call_count, 1)
        self.assertEqual(len(client.extract.call_args.kwargs["urls"]), 2)
        self.assertEqual(result[0]["sources"][0]["kind"], "profile_page")
        self.assertIn("Team Size:4", result[0]["sources"][0]["text"])
        self.assertEqual(result[1]["sources"], [])
        self.assertEqual(context.metrics["page_reads"], 1)
        self.assertEqual(context.metrics["search_credits"], 1)
        self.assertEqual(leads[0]["sources"], [])  # inputs are not mutated

    def test_only_websites_we_could_not_open_are_sent_to_the_paid_reader(self):
        from tools import evidence
        client = MagicMock()
        client.extract.return_value = {"results": [{"url": "https://taxdome.com/", "raw_content": "TaxDome is headquartered in New York."}]}
        leads = [{"company_name": "TaxDome", "website": "https://taxdome.com/", "enrichment_status": "unavailable", "sources": []},
                 {"company_name": "Canopy", "website": "https://www.getcanopy.com/", "enrichment_status": "enriched", "sources": []}]
        with patch.dict(os.environ, {"TAVILY_PAGE_READS": "true", "TAVILY_API_KEY": "x", "SEARCH_PROVIDER": "tavily"}), \
             patch("tools.evidence.TavilyClient", return_value=client):
            result = evidence.read_blocked_websites(leads)
        self.assertEqual(client.extract.call_args.kwargs["urls"], ["https://taxdome.com/"])
        self.assertEqual(result[0]["enrichment_status"], "enriched_by_reader")
        self.assertEqual(result[0]["sources"][0]["kind"], "company_page")

    def test_customer_descriptions_are_not_read_as_the_companys_own_facts(self):
        from tools.rules import employee_count, latest_stage
        self.assertIsNone(latest_stage("We serve Series B-D companies representing over $1B in revenue"))
        self.assertIsNone(latest_stage("Built for seed-stage startups"))
        self.assertEqual(latest_stage("Seed-funded founders love us; we raised our Series B in 2024"), "series_b")
        self.assertIsNone(employee_count("Payroll for companies with 50-500 employees"))
        self.assertEqual(employee_count("Company size: 51-200 employees"), (51, 200))

    def test_companies_already_ruled_out_are_not_searched(self):
        from tools import evidence
        requirements = criterion_inputs("Accounting software", "US-based, 10-50 employees, seed")
        too_big = {"company_name": "Canopy", "sources": [{"url": "a", "text": "Company size: 201-500 employees"}]}
        open_case = {"company_name": "Founda", "sources": [{"url": "b", "text": "Founda makes accounting software."}]}
        client = MagicMock()
        client.search.return_value = {"results": []}
        with patch.dict(os.environ, {"EVIDENCE_SEARCH": "true", "TAVILY_API_KEY": "x", "SEARCH_PROVIDER": "tavily"}), \
             patch("tools.evidence.TavilyClient", return_value=client):
            result = evidence.add_evidence_to_leads([too_big, open_case], "Accounting software",
                                                    evidence.needed_facts(requirements), requirements)
        self.assertEqual([r["evidence_status"] for r in result], ["ruled_out", "none_found"])
        self.assertEqual(client.search.call_count, 1)

    def test_evidence_search_can_be_switched_off(self):
        from tools import evidence
        with patch.dict(os.environ, {"EVIDENCE_SEARCH": "false", "TAVILY_API_KEY": "x", "SEARCH_PROVIDER": "tavily"}), \
             patch("tools.evidence.TavilyClient") as tavily:
            leads = [{"company_name": "Founda", "sources": []}]
            self.assertIs(evidence.add_evidence_to_leads(leads, "x"), leads)
            tavily.assert_not_called()


if __name__ == "__main__":
    unittest.main()
