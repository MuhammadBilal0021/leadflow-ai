"""A fixed, observable search -> enrich -> score -> draft LangGraph workflow."""
from functools import wraps
import time
from langgraph.graph import StateGraph, END
from agent.state import AgentState
from agent.runtime import check_run, emit, current_run
from tools.search import search_companies, extract_company_info, merge_duplicate_leads, drop_non_target_organisations
from tools.scraper import enrich_all_leads
from tools.evidence import add_evidence_to_leads, needed_facts, read_blocked_websites, read_profile_pages
from tools.scorer import criterion_inputs, score_all_leads
from tools.email_writer import write_all_emails
from tools.signals import add_signals_to_leads


def stage(name):
    def decorate(fn):
        @wraps(fn)
        def run(state):
            check_run()
            emit({"type": "stage", "stage": name})
            start = time.monotonic()
            try:
                return fn(state)
            finally:
                context = current_run.get()
                if context:
                    context.metrics["stage_seconds"][name] = round(time.monotonic() - start, 3)
        return run
    return decorate


@stage("search")
def search_node(state):
    result = search_companies(state["target_industry"], state["icp_description"],
                              state.get("search_queries", []), state.get("num_leads", 10))
    if result["error"]:
        return {"leads": [], "errors": [result["error"]], "status": "failed",
                "is_complete": False, "final_summary": result["error"]}
    leads = merge_duplicate_leads([extract_company_info(raw) for raw in result["results"]])
    leads = drop_non_target_organisations(leads, state["target_industry"])
    return {"leads": leads[:state.get("num_leads", 10)],
            "search_queries": result["queries_used"], "errors": result.get("warnings", [])}


@stage("enrich")
def enrich_node(state):
    """Cheapest-first facts: profile pages (~0.2 credits each), own website reader (free), Tavily reader for
    websites that block us (~0.2), then a 1-credit search only for companies still missing a needed fact."""
    industry = state["target_industry"]
    requirements = criterion_inputs(industry, state["icp_description"], state.get("qualification_criteria", []))
    needed = needed_facts(requirements)
    leads = read_profile_pages(state.get("leads", []))
    leads = enrich_all_leads(leads)          # profile pages often list the website, which this then reads
    leads = read_blocked_websites(leads)
    leads = add_evidence_to_leads(leads, industry, needed, requirements)
    leads = _enrich_still_profile_only(leads)  # fact-search text can reveal more websites
    # Company pages and fact searches often reveal a trade body or investor that the search snippet hid.
    return {"leads": drop_non_target_organisations(leads, industry)}


def _enrich_still_profile_only(leads):
    retry = [i for i, lead in enumerate(leads) if lead.get("enrichment_status") == "profile_only"]
    if not retry:
        return leads
    leads = list(leads)
    for i, lead in zip(retry, enrich_all_leads([leads[i] for i in retry])):
        leads[i] = lead
    return leads


@stage("score")
def score_node(state):
    return {"leads": score_all_leads(state.get("leads", []), state["icp_description"],
        state["target_industry"], state.get("qualification_criteria", []))}


@stage("email")
def email_node(state):
    # Timing signals first, so drafts can mention a recent round, AI hiring or an AI product.
    leads = add_signals_to_leads(state.get("leads", []), state.get("target_industry", ""))
    leads = write_all_emails(leads, state["icp_description"], state["sender_context"])
    failures = sum(l.get("scoring_status") == "failed" or l.get("email_status") == "failed" for l in leads)
    errors = list(state.get("errors", []))
    if failures:
        errors.append(f"{failures} leads have unavailable scoring or drafts.")
    timed_out = sum(l.get("scoring_status") == "time_limit" or l.get("email_status") == "time_limit" for l in leads)
    if timed_out:
        errors.append(f"The run's time limit was reached: {timed_out} companies were not fully scored or drafted. "
                      "Run again with fewer companies to finish them.")
    qualified = sum(l["qualification_status"] == "qualified" for l in leads)
    review = sum(l["qualification_status"] == "needs_review" for l in leads)
    return {"leads": leads, "is_complete": True, "status": "partial" if errors else "complete",
            "errors": errors,
            "final_summary": f"Found {len(leads)} candidates. {qualified} source-supported matches; "
                             f"{review} need review. Email drafts require human review."}


def build_graph():
    graph = StateGraph(AgentState)
    for name, fn in [("search", search_node), ("enrich", enrich_node),
                     ("score", score_node), ("email", email_node)]:
        graph.add_node(name, fn)
    graph.set_entry_point("search")
    graph.add_conditional_edges("search", lambda state: "failed" if state.get("status") == "failed" else "ok",
                               {"failed": END, "ok": "enrich"})
    graph.add_edge("enrich", "score")
    graph.add_edge("score", "email")
    graph.add_edge("email", END)
    return graph.compile()
