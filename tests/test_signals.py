"""Timing signals: recent funding, AI hiring and AI products, each backed by an exact quote and link."""
import os
from datetime import date
import unittest
from unittest.mock import MagicMock, patch

os.environ["SIGNALS_SEARCH"] = "false"
from tools.signals import add_signals_to_leads, ai_signal_from_sources, signals_from_results

TODAY = date(2026, 11, 29)


def lead(name="Acme", status="qualified", sources=None):
    return {"company_name": name, "qualification_status": status, "scoring_status": "complete",
            "sources": sources or []}


class SignalDetectionTests(unittest.TestCase):
    def test_recent_funding_is_found_with_its_quote(self):
        results = [{"url": "https://news.example/acme", "title": "Acme funding news",
                    "content": "Background text. Acme raised a $12M Series A led by Atomico in March 2026. More."}]
        [signal] = signals_from_results(lead(), results, TODAY)
        self.assertEqual(signal["type"], "recent_funding")
        self.assertEqual(signal["quote"], "Acme raised a $12M Series A led by Atomico in March 2026.")
        self.assertEqual(signal["url"], "https://news.example/acme")

    def test_old_rounds_and_other_companies_rounds_are_ignored(self):
        results = [{"url": "https://news.example/a", "title": "History",
                    "content": "Acme raised a Series A in 2019. Globex raised a $30M Series B in 2026."}]
        self.assertEqual(signals_from_results(lead(), results, TODAY), [])

    def test_negated_and_lifetime_total_funding_are_not_recent_rounds(self):
        # Real results from a live check: a "not raised" statement and data-site lifetime totals.
        for content in ["Financial Cents has not raised any funding yet.",
                        "Truewind has raised $17M in funding from investors like Y Combinator.",
                        "Acme raised a total of $40M across four funding rounds."]:
            name = content.split(" has")[0].split(" raised")[0]
            with self.subTest(content=content):
                results = [{"url": "https://tracxn.example/x", "title": "Profile", "content": content}]
                self.assertEqual(signals_from_results(lead(name), results, TODAY), [])

    def test_dated_rounds_older_than_a_year_are_not_recent(self):
        for content, recent in [("Truewind Announces Series A Investment - Jan 16, 2025 - Truewind raised $13M.", False),
                                ("Acme raised a $5M seed round on 2026-03-02.", True),
                                ("Acme raised a seed round in March 2026.", True),
                                ("Acme raised a seed round in October 2025.", False)]:
            name = content.split(" ")[0]
            with self.subTest(content=content):
                results = [{"url": "https://news.example/x", "title": "News", "content": content}]
                self.assertEqual(bool(signals_from_results(lead(name), results, TODAY)), recent)

    def test_tavily_publish_dates_are_read_and_old_pages_rejected(self):
        old = [{"url": "https://news.example/a", "title": "x", "published_date": "Sun, 01 Dec 2024 00:00:00 GMT",
                "content": "Acme raised a seed round."}]
        self.assertEqual(signals_from_results(lead(), old, TODAY), [])
        new = [dict(old[0], published_date="Mon, 01 Dec 2025 00:00:00 GMT")]
        [signal] = signals_from_results(lead(), new, TODAY)
        self.assertEqual(signal["published"], "2025-12-01")

    def test_namesakes_and_other_companies_rounds_are_not_credited(self):
        # Both seen in a live legal-tech run.
        namesake = [{"url": "https://mapco.example/paradigm", "title": "Paradigm raised $1200M - New Venture Capital Funds",
                     "content": "Paradigm raised $1200M for its crypto venture fund."}]
        self.assertEqual(signals_from_results(lead("Paradigm"), namesake, TODAY, "Legal tech software"), [])
        other = [{"url": "https://news.example/x", "title": "Legal news",
                  "content": "Funding For Legal AI Technology Berlin-based legal tech company Xayn, developer of "
                             "Europe's first sovereign model, raised a $20M Series B in 2026."}]
        self.assertEqual(signals_from_results(lead("Legal AI Technology"), other, TODAY, "Legal tech software"), [])
        real = [{"url": "https://news.example/remi", "title": "Digital health funding",
                 "content": "German Start-Up Remi Health raises €5m to scale its digital diagnostics platform."}]
        [signal] = signals_from_results(lead("Remi Health"), real, TODAY, "Digital health")
        self.assertEqual(signal["type"], "recent_funding")

    def test_an_employees_post_is_not_a_job_opening(self):
        results = [{"url": "https://www.linkedin.com/posts/erik_ai-lead", "title": "AI Lead | Innovation - Founda Health",
                    "content": "Erik is AI Lead at Founda Health."},
                   {"url": "https://www.linkedin.com/jobs/view/123", "title": "Machine Learning Engineer - Founda Health",
                    "content": "Founda Health is looking for an ML engineer."}]
        [signal] = signals_from_results(lead("Founda Health"), results, TODAY)
        self.assertEqual(signal["type"], "hiring_ai")
        self.assertEqual(signal["url"], "https://www.linkedin.com/jobs/view/123")

    def test_ai_hiring_is_found_on_job_pages_that_name_the_company(self):
        results = [{"url": "https://jobs.lever.co/acme/123", "title": "Senior AI Engineer - Acme",
                    "content": "Build LLM agents for our customers. Remote."},
                   {"url": "https://jobs.lever.co/globex/9", "title": "ML Engineer - Globex", "content": "Globex team."}]
        [signal] = signals_from_results(lead(), results, TODAY)
        self.assertEqual(signal["type"], "hiring_ai")
        self.assertIn("AI Engineer", signal["quote"])
        self.assertEqual(signal["url"], "https://jobs.lever.co/acme/123")

    def test_ai_product_comes_free_from_the_companys_own_pages(self):
        acme = lead(sources=[
            {"kind": "search_snippet", "url": "https://x.example", "text": "Acme uses AI everywhere."},
            {"kind": "company_page", "url": "https://acme.example/", "text": "Welcome. Acme's AI agents draft tax returns."}])
        signal = ai_signal_from_sources(acme)
        self.assertEqual(signal["type"], "ai_product")
        self.assertEqual(signal["quote"], "Acme's AI agents draft tax returns.")
        self.assertEqual(signal["url"], "https://acme.example/")
        self.assertIsNone(ai_signal_from_sources(lead(sources=[
            {"kind": "company_page", "url": "u", "text": "We said goodbye to paperwork."}])))  # "said" is not "AI"


class SignalSearchTests(unittest.TestCase):
    def test_only_qualified_and_review_companies_are_searched(self):
        client = MagicMock()
        client.search.return_value = {"usage": {"credits": 1}, "results": [
            {"url": "https://news.example/a", "title": "x", "content": "Acme raised a seed round in 2026."}]}
        leads = [lead("Acme", "qualified"), lead("Beta", "needs_review"), lead("Gamma", "not_qualified")]
        with patch.dict(os.environ, {"SIGNALS_SEARCH": "true", "TAVILY_API_KEY": "x", "SEARCH_PROVIDER": "tavily"}), \
             patch("tools.signals.TavilyClient", return_value=client):
            result = add_signals_to_leads(leads)
        self.assertEqual(client.search.call_count, 2)
        self.assertEqual([r["signals_status"] for r in result], ["searched", "searched", "free_only"])
        self.assertEqual([s["type"] for s in result[0]["signals"]], ["recent_funding"])
        self.assertEqual(client.search.call_args_list[0].kwargs["time_range"], "year")

    def test_switched_off_means_no_paid_search(self):
        with patch.dict(os.environ, {"SIGNALS_SEARCH": "false", "TAVILY_API_KEY": "x", "SEARCH_PROVIDER": "tavily"}), \
             patch("tools.signals.TavilyClient") as tavily:
            result = add_signals_to_leads([lead()])
        tavily.assert_not_called()
        self.assertEqual(result[0]["signals_status"], "free_only")

    def test_search_failure_keeps_the_free_signal(self):
        client = MagicMock()
        client.search.side_effect = RuntimeError("down")
        acme = lead(sources=[{"kind": "profile_page", "url": "u", "text": "Acme builds machine learning tools."}])
        with patch.dict(os.environ, {"SIGNALS_SEARCH": "true", "TAVILY_API_KEY": "x", "SEARCH_PROVIDER": "tavily"}), \
             patch("tools.signals.TavilyClient", return_value=client):
            [result] = add_signals_to_leads([acme])
        self.assertEqual(result["signals_status"], "unavailable")
        self.assertEqual([s["type"] for s in result["signals"]], ["ai_product"])


if __name__ == "__main__":
    unittest.main()
