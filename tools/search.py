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
from tools.llm import gemini_api_key, active_model, _generation_config
from tools.scorer import split_icp_clauses
from tools.urls import clean_url, profile_kind, company_key, PROFILE_HOSTS

EXCLUDED_DOMAINS = [
    "reddit.com", "quora.com", "youtube.com", "g2.com", "capterra.com",
    "techcrunch.com", "forbes.com", "bloomberg.com", "businessinsider.com",
    "insider.com", "venturebeat.com", "prnewswire.com", "businesswire.com",
    "globenewswire.com", "medium.com", "substack.com", "wikipedia.org",
    "cnbc.com", "reuters.com", "wsj.com", "ft.com",
    "growthlist.co", "fundup.ai", "topstartups.io", "multiples.vc", "newsfilter.io",
    "facebook.com", "instagram.com", "twitter.com", "x.com", "tiktok.com", "pinterest.com",
    "bizbuysell.com", "gregslist.com", "cutshort.io", "indeed.com", "ziprecruiter.com", "podbean.com",
    "vertexaisearch.cloud.google.com", "tavily.com",
]
EDITORIAL_PATH_PARTS = (
    "/blog/", "/news/", "/guides/", "/article/", "/articles/", "/press/",
    "/press-release/", "/press-releases/", "/insights/", "/resources/",
    "/stories/", "/tag/", "/category/", "/topics/", "/list-of-",
    "/recently-funded", "/public-comps", "/conferences", "/industry/", "/industries/",
    "/glossary/", "/wiki/", "/dictionary/", "/events/",
)
# Path segments (or hyphenated words within them) that mark a non-company page on a company's own site.
NON_COMPANY_SEGMENT_WORDS = {
    "blog", "news", "press", "newsroom", "careers", "career", "jobs", "job", "podcast", "webinar", "webinars",
    # A vendor's page about selling *to* an industry ("/solutions/for-healthcare") is not a company in it.
    "solutions", "solution", "marketing", "customers", "case", "studies",
}
# Organisations that are not operating companies (trade bodies, lists of companies).
NON_COMPANY_TITLE_RE = re.compile(
    r"\b(association|federation|alliance|consortium|chamber of commerce|trade body)\b|"
    r"\b(companies|startups|firms|vendors|businesses)\s+(in|headquartered|based|located|from|for)\b",
    re.IGNORECASE,
)
NON_HTML_EXTS = (".pdf", ".doc", ".docx", ".ppt", ".pptx", ".xls", ".xlsx", ".csv", ".xml")
LISTICLE_TITLE_RE = re.compile(
    r"(^|\b)(\d[\d,+]*\s+[a-z\s]{0,35}\b(startups|companies|tools|platforms|firms|vendors|vc firms|apps)\b|"
    r"(top|best)\s+\d*\b|list of|alternatives|competitors|to watch|"
    r"recently funded|public comps|valuation multiples|financial news|magazine|conferences|"
    r"(raises|raised|secures|secured|closes|closed|announces|acquires)\b)",
    re.IGNORECASE,
)


def _is_editorial_or_listicle(url: str, title: str, kind: str | None) -> bool:
    parsed = urlsplit(url)
    host = (parsed.hostname or "").removeprefix("www.")
    if any(host == domain or host.endswith("." + domain) for domain in EXCLUDED_DOMAINS):
        return True
    if host.endswith(".gov") or ".gov." in host or host.endswith(".edu"):
        return True
    if any(word in host for word in ("magazine", "newsfilter", "newswire")):
        return True
    lowered_title = title.lower()
    if " vs " in lowered_title or LISTICLE_TITLE_RE.search(title) or NON_COMPANY_TITLE_RE.search(title):
        return True
    path = parsed.path.lower()
    if path.endswith(NON_HTML_EXTS):
        return True
    if not kind:
        if any(part in path for part in EDITORIAL_PATH_PARTS) or re.search(r"/(?:19|20)\d{2}/", path):
            return True
        words = {word for segment in path.split("/") for word in segment.split("-")}
        if words & NON_COMPANY_SEGMENT_WORDS:
            return True
    return False


def condense_icp_for_query(icp_description, max_chars=140):
    text = " ".join(str(icp_description or "").split())
    if len(text) <= max_chars:
        return text
    clipped = text[:max_chars].rsplit(" ", 1)[0].rstrip(",;:")
    return clipped or text[:max_chars]


# Size, stage and money phrases make web search worse (they match listicles); the scorer still checks them.
SIZE_OR_FUNDING_PHRASES = re.compile(
    r"\b(?:with|of|and|or)?\s*(?:"
    r"[\d,.]+\s*(?:\+|-|–|to)?\s*[\d,.]*\s*\+?\s*(?:employees|employee|staff|people|headcount|FTEs?)"
    r"|(?:team size|headcount)\s*[:\w\d,.+\-– ]*"
    r"|(?:pre-?)?seed(?:\s*(?:stage|funded|funding|round))?"
    r"|series\s+[a-e](?:\s*(?:,|or|and|/|-|to)\s*(?:series\s+)?[a-e])*(?:\s*(?:funded|funding|stage|round))?"
    r"|bootstrapped|venture[- ]backed|vc[- ]backed|(?:recently\s+)?funded"
    r"|\$?[\d,.]+\s*(?:k|m|mm|b|million|billion)?\+?\s*(?:in\s+)?(?:arr|revenue|funding|raised)"
    r")\b",
    re.IGNORECASE)


def search_icp_terms(icp_description):
    clauses = [SIZE_OR_FUNDING_PHRASES.sub(" ", clause) for clause in split_icp_clauses(icp_description)]
    words = []
    for clause in clauses:
        clause = re.sub(r"\b(?:with|and|or|of)\s*$", "", " ".join(clause.split()), flags=re.IGNORECASE).strip(" ,-")
        if len(clause) >= 2:
            words.append(clause)
    return condense_icp_for_query(" ".join(words))


def build_search_queries(target_industry, icp_description):
    # Target company profile indexes and company sites rather than SEO listicles.
    industry = " ".join(str(target_industry or "").split())[:80]
    icp = search_icp_terms(icp_description)
    terms = " ".join(f"{industry} {icp}".split())
    return [
        f'site:linkedin.com/company/ {terms}',
        f'site:crunchbase.com/organization/ {terms}',
        f'{terms} company official website',
        f'site:ycombinator.com/companies/ {terms}',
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
            return None
        clean_title = str(title or "")[:200]
        if _is_editorial_or_listicle(url, clean_title, kind):
            return None
        identity = company_key(url)
    except (ValueError, UnicodeError):
        return None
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
    return identity


def _interleave_buckets(candidates, buckets, limit):
    selected = []
    seen = set()
    offsets = [0] * len(buckets)
    while len(selected) < limit:
        progressed = False
        for i, bucket in enumerate(buckets):
            while offsets[i] < len(bucket) and bucket[offsets[i]] in seen:
                offsets[i] += 1
            if offsets[i] < len(bucket):
                key = bucket[offsets[i]]
                offsets[i] += 1
                seen.add(key)
                selected.append(candidates[key])
                progressed = True
                if len(selected) >= limit:
                    return selected
        if not progressed:
            break
    return selected


def _search_with_tavily(queries, num_results):
    key = os.getenv("TAVILY_API_KEY", "").strip()
    if not key:
        raise RuntimeError("Live search is not configured")
    candidates, buckets, used, failures = {}, [], [], 0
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
            bucket = []
            for raw in response.get("results") or []:
                identity = _add_candidate(candidates, raw.get("url", ""), raw.get("title", ""), raw.get("content", ""))
                if identity and identity not in bucket:
                    bucket.append(identity)
            if bucket:
                buckets.append(bucket)
    check_run()
    # Over-fetch so cross-site duplicates can be merged and the list still reaches num_results.
    results = _interleave_buckets(candidates, buckets, num_results * 2)
    return {"results": results, "queries_used": used,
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
            cfg = _generation_config(active_model(), None, GroundedSearchResult)
            cfg.tools = [types.Tool(google_search=types.GoogleSearch())]
            response = client.models.generate_content(
                model=active_model(),
                contents=prompt,
                config=cfg,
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


GENERIC_TITLES = {
    "about", "about us", "home", "homepage", "press", "news", "newsroom", "careers", "jobs", "blog", "contact",
    "pricing", "people", "team", "overview", "financial details", "profiles & contacts", "profiles and contacts",
    "news and analysis", "company profile", "linkedin", "crunchbase", "unknown company",
}


def _norm(value):
    return re.sub(r"[^a-z0-9]", "", str(value or "").lower())


def _title_name(title):
    name = str(title or "")
    for sep in [" | ", " - ", " – ", " — ", " :: ", ": "]:
        name = name.split(sep)[0]
    name = " ".join(name.split())
    usable = 1 <= len(name) <= 80 and len(name.split()) <= 8 and name.lower() not in GENERIC_TITLES
    return name if usable else ""


def company_display_name(url, title):
    """Prefer the page title's company name; for profiles, trust it only when it agrees with the profile slug."""
    kind = profile_kind(url)
    from_title = _title_name(title)
    if kind in PROFILE_HOSTS:
        slug = company_key(url).rsplit("/", 1)[-1]
        if from_title and (_norm(slug) in _norm(from_title) or _norm(from_title) in _norm(slug)):
            return from_title
        return " ".join(slug.replace("_", " ").replace("-", " ").split()).title() or "Unknown company"
    label = _site_label(urlsplit(url).hostname or "")
    # A website title is often a tagline ("Practice management software for accountants"); trust it only when it
    # names the site itself.
    # "MedTech Europe, from diagnosis to cure" -> "MedTech Europe": try the part before a comma first.
    for candidate in dict.fromkeys([from_title.split(", ")[0].strip(), from_title]) if from_title else []:
        first_word = _norm(candidate.split()[0]) if candidate else ""
        if candidate and (_norm(label) in _norm(candidate) or _norm(candidate) in _norm(label)
                          or (len(first_word) >= 3 and first_word in _norm(label))):
            return candidate
    return label.replace("-", " ").title() or "Unknown company"


def _site_label(host):
    """The registrable name of a host: tax.thomsonreuters.com -> thomsonreuters, acme.co.uk -> acme."""
    labels = host.lower().removeprefix("www.").split(".")
    if len(labels) >= 3 and len(labels[-1]) == 2 and labels[-2] in {"co", "com", "org", "net", "ac"}:
        return labels[-3]
    return labels[-2] if len(labels) >= 2 else labels[0]


# Links in profile text that are never the company's own website.
NOT_A_COMPANY_SITE = {
    "linkedin.com", "crunchbase.com", "ycombinator.com", "github.com", "google.com", "goo.gl", "bit.ly", "apple.com",
    "medium.com", "wellfound.com", "angel.co", "tracxn.com", "pitchbook.com", "glassdoor.com", "g2.com",
}
WEBSITE_LINE_RE = re.compile(r"\bWebsite:\s*(\S+)", re.IGNORECASE)
LINK_RE = re.compile(r"https?://[^\s)\]\"'<>,]+|\bwww\.[a-z0-9-]+(?:\.[a-z0-9-]+)+[^\s)\]\"'<>,]*", re.IGNORECASE)
LEGAL_SUFFIXES = {"inc", "llc", "ltd", "limited", "gmbh", "corp", "corporation", "co", "plc", "ag", "sa", "bv", "oy", "ab"}


def _name_matches_domain(name, host):
    words = [w for w in re.findall(r"[a-z0-9]+", str(name or "").lower()) if w not in LEGAL_SUFFIXES]
    full, label = "".join(words), _norm(_site_label(host))
    return len(full) >= 4 and len(label) >= 4 and (full in label or label in full)


def resolve_website(lead):
    """Find a profile-only company's own website in its source text; only accept a domain that matches its name."""
    texts = [str(source.get("text", "")) for source in lead.get("sources", [])]
    candidates = [m.group(1) for text in texts for m in WEBSITE_LINE_RE.finditer(text)]
    candidates += [m.group(0) for text in texts for m in LINK_RE.finditer(text)]
    for raw in candidates:
        raw = raw.rstrip(".;:)]")
        try:
            url = clean_url(raw if raw.lower().startswith("http") else "https://" + raw)
            if profile_kind(url):
                continue
        except (ValueError, UnicodeError):
            continue
        host = urlsplit(url).hostname or ""
        bare = host.removeprefix("www.")
        if any(bare == domain or bare.endswith("." + domain) for domain in NOT_A_COMPANY_SITE | set(EXCLUDED_DOMAINS)):
            continue
        if _name_matches_domain(lead.get("company_name"), host):
            return f"{urlsplit(url).scheme}://{urlsplit(url).netloc}/"
    return ""


NOT_AN_OPERATING_COMPANY_RE = re.compile(
    # "X is a member of an association" describes a company, not an association.
    r"\b(?:is|are)\s+(?:the|a|an)\b(?![^.]{0,60}?\b(?:member|part|partner|supporter|founder|founding)\b)"
    r"[^.]{0,60}?\b(?:trade association|industry association|association|federation|"
    r"trade body|industry body|non-?profit|executive agency|government agency|public body)\b", re.IGNORECASE)
# Public bodies named as such ("European Health and Digital Executive Agency").
PUBLIC_BODY_NAME_RE = re.compile(r"\b(agency|ministry|commission|authority|department of)\b", re.IGNORECASE)
INVESTOR_RE = re.compile(
    r"\b(?:is|are)\s+(?:the|a|an)\b[^.]{0,60}?\b(?:venture capital|vc firm|investment firm|private equity|"
    r"venture fund|investor)\b", re.IGNORECASE)
INVESTOR_NAME_RE = re.compile(r"\b(ventures|capital|vc)\s*$", re.IGNORECASE)
INVESTING_INDUSTRY_RE = re.compile(r"venture|invest|capital|private equity|\bvc\b|fund", re.IGNORECASE)


def _self_descriptions(lead):
    """The first source's opening, plus any sentence in any source that starts with the company's own name."""
    sources = lead.get("sources") or []
    texts = [" ".join(str(sources[0].get("text", "")).split())[:500]] if sources else []
    words = re.findall(r"[A-Za-z0-9]+", lead.get("company_name", ""))
    if words:
        name = r"[\W_]*".join(re.escape(word) for word in words)
        for source in sources:
            text = " ".join(str(source.get("text", "")).split())
            texts += [m.group(0) for m in re.finditer(r"(?<![A-Za-z0-9])" + name + r"[^.]{0,120}", text, re.IGNORECASE)]
    return texts


def drop_non_target_organisations(leads, target_industry):
    """Remove trade bodies and public agencies, and investors unless the user is looking for investors."""
    looking_for_investors = bool(INVESTING_INDUSTRY_RE.search(str(target_industry or "")))
    kept = []
    for lead in leads:
        descriptions = _self_descriptions(lead)
        if any(NOT_AN_OPERATING_COMPANY_RE.search(text) for text in descriptions) or \
                PUBLIC_BODY_NAME_RE.search(lead["company_name"]):
            continue
        if not looking_for_investors and (any(INVESTOR_RE.search(text) for text in descriptions)
                                          or INVESTOR_NAME_RE.search(lead["company_name"])):
            continue
        kept.append(lead)
    return kept


def merge_duplicate_leads(leads, max_sources=5):
    """Merge candidates that name the same company on different sites (e.g. Crunchbase and LinkedIn)."""
    merged, by_name = [], {}
    for lead in leads:
        key = _norm(lead["company_name"])
        target = by_name.get(key) if len(key) >= 3 else None
        if target is None:
            lead = dict(lead, sources=list(lead["sources"]))
            merged.append(lead)
            if len(key) >= 3:
                by_name[key] = lead
            continue
        for field in ["website", "profile_url", "linkedin_url"]:
            if not target.get(field) and lead.get(field):
                target[field] = lead[field]
        known = {source["url"] for source in target["sources"]}
        for source in lead["sources"]:
            if source["url"] not in known and len(target["sources"]) < max_sources:
                target["sources"].append(source)
                known.add(source["url"])
    for lead in merged:
        lead["sources"] = [dict(source, id=f"s{i}") for i, source in enumerate(lead["sources"])]
    return merged


def extract_company_info(raw):
    url = clean_url(raw["url"])
    kind = profile_kind(url)
    name = company_display_name(url, raw.get("title", ""))
    sources = [{"url": url, "text": raw.get("content", "")[:5000], "kind": "search_snippet",
                "retrieved_at": raw.get("retrieved_at", datetime.now(timezone.utc).isoformat())}]
    sources.extend(raw.get("additional_sources", [])[:2])
    sources = [dict(source, id=f"s{i}") for i, source in enumerate(sources)]
    return {"id": company_key(url), "company_name": name.strip()[:200],
            "website": "" if kind else url, "profile_url": url if kind else "",
            "linkedin_url": url if kind == "linkedin.com" else "", "description": sources[0]["text"][:600],
            "sources": sources, "score": None, "score_reason": "", "qualification_status": "needs_review",
            "scoring_status": "pending", "email_status": "not_requested", "email_draft": ""}
