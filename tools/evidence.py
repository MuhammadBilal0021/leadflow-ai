"""One extra web search per company to find the facts (location, size, funding) that discovery snippets miss."""
from datetime import datetime, timezone
import os
import re

import requests
from tavily import TavilyClient

from agent.runtime import RunStopped, check_run, count_usage, run_bounded
from tools.search import search_provider
from tools.urls import clean_url

MAX_EVIDENCE_SOURCES = 2
MAX_EVIDENCE_CHARS = 2500
MAX_SOURCES_PER_LEAD = 7
LEGAL_SUFFIX_RE = re.compile(
    r"[,.]?\s+\b(inc|incorporated|llc|ltd|limited|gmbh|ag|plc|corp|corporation|co|sa|bv|oy|ab|pty)\b\.?$",
    re.IGNORECASE)


def evidence_enabled():
    return (os.getenv("EVIDENCE_SEARCH", "true").strip().lower() not in {"0", "false", "no", "off"}
            and search_provider() == "tavily" and bool(os.getenv("TAVILY_API_KEY", "").strip()))


def core_name(name):
    """Company name without legal suffixes or punctuation-only tails: "Stovall Construction, Inc." -> "Stovall Construction"."""
    name = " ".join(str(name or "").split())
    previous = None
    while previous != name:
        previous, name = name, LEGAL_SUFFIX_RE.sub("", name).strip(" ,.")
    return name


def mentions_company(text, name):
    """True when the text names the company as whole words (case-insensitive, flexible spacing/punctuation)."""
    words = re.findall(r"[A-Za-z0-9]+", core_name(name))
    if not words or len("".join(words)) < 3:
        return False
    pattern = r"(?<![A-Za-z0-9])" + r"[\W_]*".join(re.escape(word) for word in words) + r"(?![A-Za-z0-9])"
    return bool(re.search(pattern, str(text or ""), flags=re.IGNORECASE))


def evidence_query(lead, target_industry):
    return f'"{core_name(lead["company_name"])}" {target_industry} headquarters employees funding'[:300]


def add_evidence(lead, client, target_industry):
    """Search once for this company and attach up to two results that actually mention it."""
    check_run()
    lead = dict(lead, sources=list(lead.get("sources", [])))
    count_usage(search_requests=1)
    try:
        response = client.search(query=evidence_query(lead, target_industry), search_depth="basic",
                                  max_results=5, include_usage=True, timeout=12)
    except RunStopped:
        raise
    except Exception:
        check_run()
        lead["evidence_status"] = "unavailable"
        return lead
    count_usage(search_credits=(response.get("usage") or {}).get("credits", 0))
    known = {source["url"] for source in lead["sources"]}
    added = 0
    for raw in response.get("results") or []:
        if added >= MAX_EVIDENCE_SOURCES or len(lead["sources"]) >= MAX_SOURCES_PER_LEAD:
            break
        try:
            url = clean_url(raw.get("url", ""))
        except (ValueError, UnicodeError):
            continue
        text = str(raw.get("content", ""))[:MAX_EVIDENCE_CHARS]
        # Only keep evidence that is about this company, so facts about other companies cannot qualify it.
        if url in known or not mentions_company(f'{raw.get("title", "")} {text}', lead["company_name"]):
            continue
        lead["sources"].append({"id": f"s{len(lead['sources'])}", "url": url, "text": text,
                                "kind": "evidence_search", "retrieved_at": datetime.now(timezone.utc).isoformat()})
        known.add(url)
        added += 1
    lead["evidence_status"] = "found" if added else "none_found"
    return lead


def add_evidence_to_leads(leads, target_industry):
    if not leads or not evidence_enabled():
        return leads
    with requests.Session() as session:
        client = TavilyClient(api_key=os.environ["TAVILY_API_KEY"].strip(), session=session)
        return run_bounded(leads, lambda lead: add_evidence(lead, client, target_industry), max_workers=4)
