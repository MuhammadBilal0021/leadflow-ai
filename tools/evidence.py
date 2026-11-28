"""Cheapest-first company facts (a "waterfall"): fill what the requirements need, paying only for what is missing.

1. Tavily page reads of each company's profile page (LinkedIn, Crunchbase, YC...) and of company websites our own
   reader could not open: one request per 20 pages, about 0.2 credits per page read.
2. Our own website reader (free) runs in between, in tools/scraper.py.
3. One Tavily web search (1 credit) per company, only for companies still missing a needed fact.
"""
from datetime import datetime, timezone
import os
import re

import requests
from tavily import TavilyClient

from agent.runtime import RunStopped, check_run, count_usage, run_bounded
from tools.rules import check, classify_requirement, employee_count, latest_stage
from tools.search import search_provider
from tools.urls import clean_url

MAX_EVIDENCE_SOURCES = 2
MAX_EVIDENCE_CHARS = 2500
MAX_PAGE_CHARS = 3000
MAX_SOURCES_PER_LEAD = 8
PAGE_BATCH = 20
PAGE_QUERY = "company headquarters location, number of employees or team size, funding round or stage, founded year"
LEGAL_SUFFIX_RE = re.compile(
    r"[,.]?\s+\b(inc|incorporated|llc|ltd|limited|gmbh|ag|plc|corp|corporation|co|sa|bv|oy|ab|pty)\b\.?$",
    re.IGNORECASE)
LOCATION_REQUIREMENT_RE = re.compile(r"based|headquarter|located|\bhq\b|\bin [A-Z][a-z]+", re.IGNORECASE)
LOCATION_EVIDENCE_RE = re.compile(r"\b(headquarter(?:s|ed)|\bhq\b|based in|located in|location\s*:)", re.IGNORECASE)


def _flag(name):
    return os.getenv(name, "true").strip().lower() not in {"0", "false", "no", "off"}


def _tavily_ready():
    return search_provider() == "tavily" and bool(os.getenv("TAVILY_API_KEY", "").strip())


def evidence_enabled():
    return _flag("EVIDENCE_SEARCH") and _tavily_ready()


def page_reads_enabled():
    return _flag("TAVILY_PAGE_READS") and _tavily_ready()


def _client(session):
    return TavilyClient(api_key=os.environ["TAVILY_API_KEY"].strip(), session=session)


# ---------- which facts the requirements need, and which a company already has ----------

def needed_facts(requirements):
    """{'size', 'funding', 'location'} subset that the requirements ask about."""
    needed = set()
    for item in requirements:
        text = item["requirement"] if isinstance(item, dict) else str(item)
        kind = classify_requirement(text)
        if kind:
            needed.add(kind)
        elif not text.lower().startswith("industry:") and LOCATION_REQUIREMENT_RE.search(text):
            needed.add("location")
    return needed


def facts_present(lead):
    texts = [str(source.get("text", "")) for source in lead.get("sources", [])]
    present = set()
    if any(employee_count(text) for text in texts):
        present.add("size")
    if any(latest_stage(text) for text in texts):
        present.add("funding")
    if any(LOCATION_EVIDENCE_RE.search(text) for text in texts):
        present.add("location")
    return present


def missing_facts(lead, needed):
    return set(needed) - facts_present(lead)


# ---------- step 1: Tavily page reads ----------

def _page_key(url):
    try:
        parts = clean_url(url).split("://", 1)[1]
    except (ValueError, UnicodeError, IndexError):
        return str(url)
    return parts.lower().removeprefix("www.").rstrip("/")


def read_pages(leads, pick_url, kind, mark=None):
    """Read one page per lead through Tavily's reader, in batches of 20; attach each page as a source."""
    wanted = {}
    for index, lead in enumerate(leads):
        url = pick_url(lead)
        if url:
            wanted.setdefault(_page_key(url), (url, []))[1].append(index)
    if not wanted:
        return leads
    leads = [dict(lead, sources=list(lead.get("sources", []))) for lead in leads]
    items = list(wanted.values())
    with requests.Session() as session:
        client = _client(session)
        for start in range(0, len(items), PAGE_BATCH):
            check_run()
            batch = items[start:start + PAGE_BATCH]
            try:
                response = client.extract(urls=[url for url, _ in batch], query=PAGE_QUERY, chunks_per_source=3,
                                          extract_depth="basic", include_usage=True, timeout=25)
            except RunStopped:
                raise
            except Exception:
                check_run()
                continue
            count_usage(search_credits=(response.get("usage") or {}).get("credits", 0))
            by_key = {_page_key(r.get("url", "")): r for r in response.get("results") or []}
            for url, indexes in batch:
                result = by_key.get(_page_key(url))
                text = " ".join(str((result or {}).get("raw_content") or "").split())[:MAX_PAGE_CHARS]
                if len(text) < 20:
                    continue
                count_usage(page_reads=1)
                for i in indexes:
                    lead = leads[i]
                    if len(lead["sources"]) >= MAX_SOURCES_PER_LEAD:
                        continue
                    lead["sources"].append({"id": f"s{len(lead['sources'])}", "url": url, "text": text, "kind": kind,
                                            "retrieved_at": datetime.now(timezone.utc).isoformat()})
                    if mark:
                        lead.update(mark)
    return leads


def read_profile_pages(leads):
    """Profile pages (LinkedIn, Crunchbase, YC, ...) list size, location and stage; the app never fetches them itself."""
    if not page_reads_enabled():
        return leads
    return read_pages(leads, lambda lead: lead.get("profile_url"), "profile_page")


def read_blocked_websites(leads):
    """Company websites our reader could not open (bot protection, slow servers) through Tavily's reader."""
    if not page_reads_enabled():
        return leads
    return read_pages(leads, lambda lead: lead.get("website") if lead.get("enrichment_status") == "unavailable" else None,
                      "company_page", mark={"enrichment_status": "enriched_by_reader"})


# ---------- step 3: targeted web search ----------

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


QUERY_TERMS = {"location": "headquarters", "size": "employees", "funding": "funding round"}


def evidence_query(lead, target_industry, missing=None):
    terms = " ".join(QUERY_TERMS[k] for k in ("location", "size", "funding") if not missing or k in missing)
    return f'"{core_name(lead["company_name"])}" {target_industry} {terms or "headquarters employees funding"}'[:300]


def add_evidence(lead, client, target_industry, missing=None):
    """Search once for this company and attach up to two results that actually mention it."""
    check_run()
    lead = dict(lead, sources=list(lead.get("sources", [])))
    count_usage(search_requests=1)
    try:
        response = client.search(query=evidence_query(lead, target_industry, missing), search_depth="basic",
                                  max_results=5, include_usage=True, timeout=12)
    except RunStopped:
        raise
    except Exception:
        check_run()
        lead["evidence_status"] = "unavailable"
        return lead
    count_usage(search_credits=(response.get("usage") or {}).get("credits", 0))
    known = {source.get("url") for source in lead["sources"]}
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


def already_ruled_out(lead, requirements):
    """True when a source already contradicts a headcount or funding requirement, so more evidence cannot qualify it."""
    texts = [str(source.get("text", "")) for source in lead.get("sources", [])]
    for item in requirements or []:
        requirement = item["requirement"] if isinstance(item, dict) else str(item)
        if classify_requirement(requirement) and any(
                (result := check(requirement, [text])) and result[0] == "mismatch" for text in texts):
            return True
    return False


def add_evidence_to_leads(leads, target_industry, needed=None, requirements=None):
    """Search only for companies still missing a needed fact and not already ruled out.

    needed=None searches for every company (no requirement-based planning).
    """
    if not leads or not evidence_enabled():
        return leads
    plan = []
    for lead in leads:
        if needed is None:
            plan.append((None, None))
        elif not missing_facts(lead, needed):
            plan.append((set(), "not_needed"))
        elif already_ruled_out(lead, requirements):
            plan.append((set(), "ruled_out"))
        else:
            plan.append((missing_facts(lead, needed), None))
    if all(skip for _, skip in plan):
        return [dict(lead, evidence_status=skip) for lead, (_, skip) in zip(leads, plan)]
    with requests.Session() as session:
        client = _client(session)

        def run(pair):
            lead, (missing, skip) = pair
            if skip:
                return dict(lead, evidence_status=skip)
            return add_evidence(lead, client, target_industry, missing)
        return run_bounded(list(zip(leads, plan)), run, max_workers=4)
