"""Discover candidates while preserving profile identity and source provenance."""
from datetime import datetime, timezone
import json
import os
import re
import requests
from urllib.parse import urlsplit
from google import genai
from google.genai import types
from pydantic import BaseModel, ConfigDict, Field
from tavily import TavilyClient
from agent.runtime import check_run, count_usage
from tools.llm import gemini_api_key, gemini_model
from tools.urls import clean_url, profile_kind, company_key, PROFILE_HOSTS

EXCLUDED_DOMAINS = [
    "reddit.com", "quora.com", "youtube.com", "g2.com", "capterra.com",
    "techcrunch.com", "forbes.com", "bloomberg.com", "businessinsider.com",
    "insider.com", "venturebeat.com", "prnewswire.com", "businesswire.com",
    "globenewswire.com", "medium.com", "substack.com", "wikipedia.org",
    "cnbc.com", "reuters.com", "wsj.com", "ft.com",
    "vertexaisearch.cloud.google.com",
]
EDITORIAL_PATH_PARTS = (
    "/blog/", "/news/", "/guides/", "/article/", "/articles/", "/press/",
    "/press-release/", "/press-releases/", "/insights/", "/resources/",
    "/stories/", "/tag/", "/category/", "/topics/",
)
LISTICLE_TITLE_RE = re.compile(
    r"(^|\b)(\d+\s+[a-z\s]{0,30}\b(startups|companies|tools|platforms|firms|vendors)\b|"
    r"(top|best)\s+\d*\b|list of|alternatives|competitors|to watch|"
    r"(raises|raised|secures|secured|closes|closed|announces|acquires)\b)",
    re.IGNORECASE,
)


def _is_editorial_or_listicle(url: str, title: str, kind: str | None) -> bool:
    parsed = urlsplit(url)
    host = (parsed.hostname or "").removeprefix("www.")
    if any(host == domain or host.endswith("." + domain) for domain in EXCLUDED_DOMAINS):
        return True
    lowered_title = title.lower()
    if " vs " in lowered_title or LISTICLE_TITLE_RE.search(title):
        return True
    if not kind:
        path = parsed.path.lower()
        if any(part in path for part in EDITORIAL_PATH_PARTS) or re.search(r"/(?:19|20)\d{2}/", path):
            return True
    return False


def condense_icp_for_query(icp_description, max_chars=140):
    text = " ".join(str(icp_description or "").split())
    if len(text) <= max_chars:
        return text
    clipped = text[:max_chars].rsplit(" ", 1)[0].rstrip(",;:")
    return clipped or text[:max_chars]


def build_search_queries(target_industry, icp_description):
    # Keep key ICP constraints concise so long paragraphs do not degrade search queries.
    industry = " ".join(str(target_industry or "").split())[:80]
    icp = condense_icp_for_query(icp_description)
    return [
        f'{industry} {icp} company about',
        f'{industry} {icp} startup funding employees',
        f'site:crunchbase.com/organization/ {industry} {icp}',
        f'site:linkedin.com/company/ {industry} {icp}',
    ]


class GroundedCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    company_name: str = Field(min_length=1, max_length=200)
    website_url: str = Field(min_length=1, max_length=2048)
    evidence_summary: str = Field(min_length=12, max_length=2500)
    source_urls: list[str] = Field(default_factory=list, max_length=3)


class GroundedSearchResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    candidates: list[GroundedCandidate] = Field(default_factory=list, max_length=20)


def search_provider():
    configured = os.getenv("SEARCH_PROVIDER", "auto").strip().lower()
    if configured in {"tavily", "gemini"}:
        return configured
    return "tavily" if os.getenv("TAVILY_API_KEY", "").strip() else "gemini"


def _add_candidate(candidates, raw_url, title, text, kind_label="search_snippet", extra_urls=()):
    try:
        url = clean_url(raw_url or "")
        kind = profile_kind(url)
        if kind == "directory":
            return
        clean_title = str(title or "")[:200]
        if _is_editorial_or_listicle(url, clean_title, kind):
            return
        identity = company_key(url)
    except (ValueError, UnicodeError):
        return
    now = datetime.now(timezone.utc).isoformat()
    source = {"url": url, "text": str(text or "")[:5000], "kind": kind_label, "retrieved_at": now}
    if identity in candidates:
        sources = candidates[identity]["additional_sources"]
        if len(sources) < 2 and all(s["url"] != url for s in sources) and candidates[identity]["url"] != url:
            sources.append(source)
    else:
        candidates[identity] = dict(
            url=url, title=clean_title, content=source["text"], retrieved_at=now, additional_sources=[]
        )
    for extra in extra_urls:
        try:
            extra_url = clean_url(extra or "")
            extra_kind = profile_kind(extra_url)
            if extra_kind == "directory" or _is_editorial_or_listicle(extra_url, "", extra_kind):
                continue
        except (ValueError, UnicodeError):
            continue
        sources = candidates[identity]["additional_sources"]
        if len(sources) < 2 and all(s["url"] != extra_url for s in sources) and candidates[identity]["url"] != extra_url:
            sources.append({"url": extra_url, "text": source["text"], "kind": kind_label, "retrieved_at": now})


def _search_with_tavily(queries, num_results):
    key = os.getenv("TAVILY_API_KEY", "").strip()
    if not key:
        raise RuntimeError("Live search is not configured")
    candidates, used, failures = {}, [], 0
    with requests.Session() as session:
        client = TavilyClient(api_key=key, session=session)
        for query in queries:
            check_run()
            count_usage(search_requests=1)
            try:
                response = client.search(query=query, search_depth="basic", max_results=10,
                    include_usage=True, timeout=12, exclude_domains=EXCLUDED_DOMAINS)
                used.append(query)
                count_usage(search_credits=(response.get("usage") or {}).get("credits", 0))
            except Exception:
                check_run()
                failures += 1
                continue
            for raw in response.get("results") or []:
                _add_candidate(candidates, raw.get("url", ""), raw.get("title", ""), raw.get("content", ""))
    check_run()
    return {"results": list(candidates.values())[:num_results], "queries_used": used,
            "warnings": [f"{failures} search queries were unavailable."] if failures else [],
            "error": "Search provider unavailable. Try again later." if queries and not used else None}


def _search_with_gemini(target_industry, icp_description, queries, num_results):
    key = gemini_api_key()
    if not key:
        raise RuntimeError("Live search is not configured")
    candidates = {}
    used = []
    prompt = json.dumps({
        "task": "Find real companies matching the target industry and ICP using Google Search.",
        "target_industry": target_industry,
        "icp_description": condense_icp_for_query(icp_description, max_chars=400),
        "requested_count": num_results,
        "rules": [
            "Return only real companies with direct company website URLs or Crunchbase/LinkedIn company pages.",
            "Do not return news articles, listicles, blog posts, or search redirect URLs.",
            "Include factual evidence_summary grounded in the search results.",
        ],
    }, ensure_ascii=False)
    try:
        check_run()
        count_usage(llm_requests=1)
        with genai.Client(api_key=key, http_options=types.HttpOptions(timeout=25_000)) as client:
            response = client.models.generate_content(
                model=gemini_model(),
                contents=prompt,
                config=types.GenerateContentConfig(
                    tools=[types.Tool(google_search=types.GoogleSearch())],
                    response_mime_type="application/json",
                    response_schema=GroundedSearchResult,
                    temperature=0.1,
                    max_output_tokens=2400,
                ),
            )
        usage = getattr(response, "usage_metadata", None)
        if usage:
            count_usage(
                input_tokens=getattr(usage, "prompt_token_count", 0) or 0,
                output_tokens=getattr(usage, "candidates_token_count", 0) or 0,
            )
        meta_queries = []
        cands = getattr(response, "candidates", None) or []
        if cands and getattr(cands[0], "grounding_metadata", None):
            meta_queries = list(getattr(cands[0].grounding_metadata, "web_search_queries", None) or [])
        used = meta_queries or queries[:1]
        count_usage(search_requests=len(used))
        text = getattr(response, "text", None)
        if text:
            parsed = GroundedSearchResult.model_validate_json(text)
        elif getattr(response, "parsed", None) is not None:
            parsed = GroundedSearchResult.model_validate(response.parsed)
        else:
            parsed = GroundedSearchResult(candidates=[])
        for item in parsed.candidates:
            _add_candidate(
                candidates,
                item.website_url,
                item.company_name,
                item.evidence_summary,
                kind_label="gemini_search_grounding",
                extra_urls=item.source_urls,
            )
    except Exception:
        check_run()
        return {"results": [], "queries_used": [], "warnings": [],
                "error": "Search provider unavailable. Try again later."}
    check_run()
    return {"results": list(candidates.values())[:num_results], "queries_used": used,
            "warnings": [], "error": None}


def search_companies(target_industry, icp_description, already_searched, num_results=10):
    if not 1 <= num_results <= 20:
        raise ValueError("Lead count must be between 1 and 20")
    queries = [q for q in build_search_queries(target_industry, icp_description)
               if q not in already_searched]
    if search_provider() == "tavily":
        return _search_with_tavily(queries, num_results)
    return _search_with_gemini(target_industry, icp_description, queries, num_results)


def extract_company_info(raw):
    url = clean_url(raw["url"])
    kind = profile_kind(url)
    title = raw.get("title", "") or "Unknown company"
    name = title
    for sep in [" | ", " - ", " :: "]:
        name = name.split(sep)[0]
    if kind in PROFILE_HOSTS:
        parts = [part for part in urlsplit(url).path.split("/") if part]
        if len(parts) >= 2:
            name = parts[-1].replace("-", " ").title()
    sources = [{"url": url, "text": raw.get("content", "")[:5000], "kind": "search_snippet",
                "retrieved_at": raw.get("retrieved_at", datetime.now(timezone.utc).isoformat())}]
    sources.extend(raw.get("additional_sources", [])[:2])
    sources = [dict(source, id=f"s{i}") for i, source in enumerate(sources)]
    return {"id": company_key(url), "company_name": name.strip()[:200],
            "website": "" if kind else url, "profile_url": url if kind else "",
            "linkedin_url": url if kind == "linkedin.com" else "", "description": sources[0]["text"][:600],
            "sources": sources, "score": None, "score_reason": "", "qualification_status": "needs_review",
            "scoring_status": "pending", "email_status": "not_requested", "email_draft": ""}
