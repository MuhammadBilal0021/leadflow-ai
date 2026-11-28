import os
import unittest
from unittest.mock import patch, MagicMock

# Graph tests must never reach the paid per-company evidence search, even when .env has a Tavily key.
os.environ["EVIDENCE_SEARCH"] = "false"
os.environ["TAVILY_PAGE_READS"] = "false"
os.environ["SIGNALS_SEARCH"] = "false"
from agent.graph import build_graph
from tools.search import search_companies, extract_company_info
from agent.demo import run_demo, fixture_data
from evals.evaluate import evaluate


class WorkflowTests(unittest.TestCase):
    def initial(self):
        return dict(target_industry="HR tech SaaS", icp_description="US-based",
                    sender_context="MY OFFER", qualification_criteria=[], num_leads=3,
                    leads=[], errors=[], search_queries=[], is_complete=False, final_summary="")

    def test_search_failure_stops_workflow(self):
        with patch("agent.graph.search_companies", return_value={"error": "Search unavailable"}), \
             patch("agent.graph.enrich_all_leads") as enrich, patch("agent.graph.write_all_emails") as emails:
            result = build_graph().invoke(self.initial())
        self.assertEqual(result["status"], "failed")
        self.assertFalse(result["is_complete"])
        enrich.assert_not_called()
        emails.assert_not_called()

    def test_sorted_order_and_pitch_survive_graph(self):
        raw = [{"url": "https://a.example", "title": "A", "content": "a"},
               {"url": "https://b.example", "title": "B", "content": "b"}]
        def scored(leads, *args):
            return [dict(leads[1], score=90, scoring_status="complete", qualification_status="qualified"),
                    dict(leads[0], score=50, scoring_status="complete", qualification_status="needs_review")]
        with patch("agent.graph.search_companies", return_value={"results": raw, "error": None, "queries_used": []}), \
             patch("agent.graph.enrich_all_leads", side_effect=lambda leads: leads), \
             patch("agent.graph.score_all_leads", side_effect=scored), \
             patch("agent.graph.write_all_emails", side_effect=lambda leads,*args:leads) as emails:
            result = build_graph().invoke(self.initial())
        self.assertEqual([lead["score"] for lead in result["leads"]], [90, 50])
        self.assertEqual(emails.call_args.args[2], "MY OFFER")
        self.assertEqual(result["status"], "complete")

    def test_partial_scoring_failure_exposed(self):
        raw = [{"url": "https://a.example", "title": "A", "content": "a"}]
        with patch("agent.graph.search_companies", return_value={"results": raw, "error": None, "queries_used": []}), \
             patch("agent.graph.enrich_all_leads", side_effect=lambda leads: leads), \
             patch("agent.graph.score_all_leads", side_effect=lambda leads,*args:[dict(leads[0],scoring_status="failed")]), \
             patch("agent.graph.write_all_emails", side_effect=lambda leads,*args:leads):
            result = build_graph().invoke(self.initial())
        self.assertEqual(result["status"], "partial")
        self.assertTrue(result["errors"])

    def test_profiles_distinct_and_not_guessed_websites(self):
        raw = [
            {"url": "https://crunchbase.com/organization/alpha", "title": "Alpha", "content": "A company"},
            {"url": "https://crunchbase.com/organization/beta", "title": "Beta", "content": "A company"},
            {"url": "https://builtin.com/company/gamma", "title": "Gamma", "content": "A company"},
            {"url": "https://builtin.com/company/delta", "title": "Delta", "content": "A company"},
            {"url": "https://www.crunchbase.com/organization/", "title": "Index", "content": "Directory"},
            {"url": "https://techcrunch.com/2026/01/01/cedarhire-raises-20m", "title": "CedarHire raises $20M Series A", "content": "News"},
            {"url": "https://example.com/blog/hr-startups", "title": "10 HR Tech Startups To Watch In 2026", "content": "Listicle"},
            {"url": "https://www.ycombinator.com/companies/industry/saas", "title": "SaaS Startups", "content": "Index"},
            {"url": "https://example.com/report.pdf", "title": "Report", "content": "PDF"},
            {"url": "https://example.com/list", "title": "14,140+ Funded SaaS Startups 2026", "content": "Directory"},
        ]
        client = MagicMock()
        client.search.return_value = {"results": raw}
        with patch.dict("os.environ", {"TAVILY_API_KEY": "placeholder"}), \
             patch("tools.search.TavilyClient", return_value=client):
            result = search_companies("HR", "US-based", [], 10)
        self.assertEqual(len(result["results"]), 4)
        lead = extract_company_info(result["results"][0])
        self.assertEqual(lead["website"], "")
        self.assertIn("/organization/", lead["profile_url"])
        bare = extract_company_info({"url": "https://www.crunchbase.com/organization/", "title": "Crunchbase Org", "content": "x"})
        self.assertEqual(bare["company_name"], "Crunchbase Org")

    def test_bounded_runner_preserves_context_and_order(self):
        from agent.runtime import RunContext, current_run, count_usage, run_bounded
        context = RunContext()
        token = current_run.set(context)
        try:
            def work(n):
                count_usage(llm_requests=1)
                return n * 2
            self.assertEqual(run_bounded([1, 2, 3, 4], work, max_workers=4), [2, 4, 6, 8])
            self.assertEqual(context.metrics_snapshot()["llm_requests"], 4)
        finally:
            current_run.reset(token)

    def test_demo_never_calls_providers(self):
        with patch("tools.llm.genai.Client", side_effect=AssertionError("network")), \
             patch("tools.search.TavilyClient", side_effect=AssertionError("network")):
            result = run_demo(dict(self.initial(), num_leads=6))
        self.assertEqual(len(result["leads"]), 6)
        self.assertEqual(sum(l["qualification_status"] == "qualified" for l in result["leads"]), 2)
        self.assertTrue(all("MY OFFER" in l["email_draft"] for l in result["leads"] if l["email_draft"]))

    def test_gemini_search_grounding_filters_redirects_and_editorials(self):
        from tools.search import GroundedCandidate, GroundedSearchResult
        payload = GroundedSearchResult(candidates=[
            GroundedCandidate(company_name="AcmeHR", website_url="https://acmehr.com/about",
                evidence_summary="AcmeHR is a US-based HR tech SaaS startup.", source_urls=[
                    "https://vertexaisearch.cloud.google.com/grounding-api-redirect/opaque123",
                    "https://www.linkedin.com/company/acmehr",
                ]),
            GroundedCandidate(company_name="TechCrunch News", website_url="https://techcrunch.com/2026/01/01/acme-raises",
                evidence_summary="AcmeHR raises $10M Series A.", source_urls=[]),
        ])
        response = MagicMock(text=payload.model_dump_json(), candidates=[], usage_metadata=None)
        client = MagicMock()
        client.__enter__.return_value = client
        client.models.generate_content.return_value = response
        with patch.dict("os.environ", {"GEMINI_API_KEY": "test-key", "TAVILY_API_KEY": "", "SEARCH_PROVIDER": "auto"}), \
             patch("tools.search.genai.Client", return_value=client):
            result = search_companies("HR tech", "US-based", [], 10)
        self.assertIsNone(result["error"])
        self.assertEqual(len(result["results"]), 1)
        lead = extract_company_info(result["results"][0])
        self.assertEqual(lead["website"], "https://acmehr.com/about")
        self.assertEqual(len(lead["sources"]), 2)
        self.assertTrue(all("vertexaisearch" not in s["url"] for s in lead["sources"]))

    def test_offline_evaluation_is_labelled_as_policy_regression(self):
        report = evaluate()
        self.assertEqual(len(report["cases"]), 6)
        self.assertTrue(all(row["passed"] for row in report["cases"]))
        self.assertEqual(report["evaluation"], "offline_policy_regression")
        self.assertIn("not model accuracy", report["limitations"])

    def test_long_icp_is_condensed_in_search_queries(self):
        from tools.search import build_search_queries
        long_icp = "US-based B2B SaaS startups with 50-200 employees and Series A funding " + ("extra detail " * 80)
        queries = build_search_queries("HR tech SaaS", long_icp)
        self.assertEqual(len(queries), 4)
        for query in queries:
            self.assertLess(len(query), 260)
            self.assertIn("US-based B2B SaaS", query)
