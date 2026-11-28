"""Regressions for problems found in live runs: naming, filtering, ICP splitting, quota fallback and time limits."""
import os
import time
import unittest
from unittest.mock import MagicMock, patch

from google.genai.errors import ClientError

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


class ProviderAndTimeTests(unittest.TestCase):
    def setUp(self):
        llm._BLOCKED_UNTIL.clear()
        self.env = patch.dict(os.environ, {"GEMINI_API_KEY": "test", "GEMINI_MODEL": "primary-model",
                                           "GEMINI_FALLBACK_MODEL": "fallback-model", "GEMINI_RPM": ""})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        llm._BLOCKED_UNTIL.clear()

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


if __name__ == "__main__":
    unittest.main()
