"""Timing signals: why a company might buy now. Every signal is an exact quote from a source, with its link.

- ai_product: the company's own pages mention AI, LLMs or machine learning (free: uses text already collected).
- recent_funding: a recent news or web result says the company raised a round (one Tavily search per company).
- hiring_ai: a recent result shows the company hiring AI, ML or LLM engineers (same search).

Only companies that qualified or need review are searched, so rejected companies cost nothing extra.
Signals are found by code, not the model, so they cannot be invented; they can still be out of date or ambiguous.
"""
from datetime import date, datetime
from email.utils import parsedate_to_datetime
import os
import re

import requests
from tavily import TavilyClient

from agent.runtime import RunStopped, TimeBudgetExceeded, check_run, count_usage, require_time, run_bounded
from tools.evidence import core_name, mentions_company
from tools.search import search_provider
from tools.urls import clean_url

SIGNAL_TYPES = ("recent_funding", "hiring_ai", "ai_product")
MAX_QUOTE = 280
RECENT_DAYS = 365

AI_RE = re.compile(r"\b(?:AI|A\.I\.|artificial intelligence|machine learning|LLMs?|large language models?|"
                   r"generative AI|GenAI|AI agents?|agentic|copilot)\b")
FUNDING_RE = re.compile(
    r"\b(?:raised|raises|raising|secured|secures|closed|closes|announced|announces|lands|landed|completes|completed)\b"
    r"[^.]{0,90}?(?:\bseed\b|\bseries\s+[a-h]\b|\bfunding\b|\bround\b|\$\s?\d|€\s?\d|£\s?\d)"
    r"|\b(?:seed|series\s+[a-h])\s+(?:round|funding|financing)\b[^.]{0,60}?\b(?:led by|raised|closed|of \$)",
    re.IGNORECASE)
AI_ROLE_RE = re.compile(
    r"\b(?:AI|ML|LLM|machine learning|GenAI|generative AI|applied AI|NLP)\s+(?:/\s*ML\s+)?"
    r"(?:engineer|developer|scientist|researcher|lead|architect|specialist)s?\b"
    r"|\b(?:data|applied|research)\s+scientists?\b", re.IGNORECASE)
# "has not raised any funding yet", "no outside funding"
NEGATED_FUNDING_RE = re.compile(r"\b(?:not|never|no|yet to|hasn't|haven't|has not)\b[^.]{0,25}\b(?:raised|funding|funded)\b",
                                re.IGNORECASE)
# Lifetime totals on data sites ("has raised $17M in funding", "raised a total of") are not a recent round.
CUMULATIVE_FUNDING_RE = re.compile(r"\b(?:has|have|had)\s+raised\b|\btotal(?:\s+of)?\b|\bin total\b|\bto date\b|"
                                   r"\bacross\s+\w+\s+(?:funding\s+)?rounds\b|\btotal funding\b", re.IGNORECASE)
HIRING_RE = re.compile(r"\b(?:hiring|we're hiring|we are hiring|now hiring|join (?:our|the) team|open roles?|"
                       r"job opening|apply now|apply)\b", re.IGNORECASE)
# Applicant-tracking and job boards; LinkedIn and YC count only on their job paths (posts are not openings).
JOB_HOSTS = ("greenhouse.io", "lever.co", "ashbyhq.com", "workable.com", "smartrecruiters.com", "recruitee.com",
             "indeed.com", "workatastartup.com")
JOB_PATH_RE = re.compile(r"/jobs?/|/careers?/|/positions?/|/openings?/", re.IGNORECASE)
YEAR_RE = re.compile(r"\b(20\d{2})\b")


def signals_enabled():
    return (os.getenv("SIGNALS_SEARCH", "true").strip().lower() not in {"0", "false", "no", "off"}
            and search_provider() == "tavily" and bool(os.getenv("TAVILY_API_KEY", "").strip()))


def _sentences(text):
    text = " ".join(str(text or "").split())
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+|\s+#{1,6}\s+|\s+[|·•]\s+", text) if s.strip()]


def _quote_around(sentence, match):
    if len(sentence) <= MAX_QUOTE:
        return sentence
    start = max(0, match.start() - MAX_QUOTE // 2)
    return ("…" if start else "") + sentence[start:start + MAX_QUOTE].strip() + "…"


def _is_recent(published, sentence, today):
    """Recent unless the published date is over a year old or the sentence only names older years.

    The search itself is limited to pages from the past year, so an undated sentence counts as recent;
    a recent page retelling an old round ("raised a Series A in 2019") does not.
    """
    day = _published_day(published)
    if day and (today - day).days > RECENT_DAYS:
        return False
    dates = _dates_in(sentence)
    if dates:
        return (today - max(dates)).days <= RECENT_DAYS
    years = {int(y) for y in YEAR_RE.findall(sentence)}
    return not years or max(years) >= today.year - 1


MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
MONTH = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"


def _dates_in(sentence):
    """Dates written in a sentence: 'Jan 16, 2025', '16 January 2025', 'March 2026', '2025-01-16'.

    A month without a day counts as the end of that month, so "March 2026" is treated generously.
    """
    import calendar
    found = []
    text = sentence.lower()
    for y, m, d in re.findall(r"\b(20\d{2})-(\d{2})-(\d{2})\b", text):
        found.append((int(y), int(m), int(d)))
    for mon, d, y in re.findall(rf"\b{MONTH}\s+(\d{{1,2}}),?\s+(20\d{{2}})\b", text):
        found.append((int(y), MONTHS[mon[:3]], int(d)))
    for d, mon, y in re.findall(rf"\b(\d{{1,2}})\s+{MONTH}\s+(20\d{{2}})\b", text):
        found.append((int(y), MONTHS[mon[:3]], int(d)))
    for mon, y in re.findall(rf"\b{MONTH}\s+(20\d{{2}})\b", text):
        month = MONTHS[mon[:3]]
        found.append((int(y), month, calendar.monthrange(int(y), month)[1]))
    dates = []
    for y, m, d in found:
        try:
            dates.append(date(y, m, d))
        except ValueError:
            continue
    return dates


def _published_day(published):
    """Tavily returns RFC 2822 dates ("Mon, 01 Dec 2025 10:00:00 GMT"); also accept ISO dates."""
    if not published:
        return None
    text = str(published).strip()
    try:
        return datetime.fromisoformat(text[:10]).date()
    except ValueError:
        pass
    try:
        return parsedate_to_datetime(text).date()
    except (TypeError, ValueError, IndexError):
        return None


def _signal(kind, quote, url, published=None, source_kind=""):
    day = _published_day(published)
    return {"type": kind, "quote": quote, "url": url, "published": day.isoformat() if day else None,
            "source_kind": source_kind}


def ai_signal_from_sources(lead):
    """AI mentioned on the company's own website or profile page (no extra cost)."""
    for source in lead.get("sources", []):
        if source.get("kind") not in {"company_page", "profile_page"}:
            continue
        for sentence in _sentences(source.get("text")):
            match = AI_RE.search(sentence)
            if match and len(sentence) >= 20:
                return _signal("ai_product", _quote_around(sentence, match), source.get("url", ""),
                               source_kind=source.get("kind", ""))
    return None


GENERIC_INDUSTRY_WORDS = {"software", "company", "companies", "platform", "services", "solutions", "products",
                          "business", "startup", "startups", "management", "technology", "tech"}


def _relevance_terms(lead, industry):
    """Words that tie a page to this company rather than a namesake: industry words and its website's name."""
    terms = {w[:5] for w in re.findall(r"[a-z0-9]{4,}", str(industry or "").lower()) if w not in GENERIC_INDUSTRY_WORDS}
    website = str(lead.get("website") or "")
    label = re.sub(r"^https?://(www\.)?", "", website).split("/")[0].split(".")[0].lower()
    if len(label) >= 4:
        terms.add(label)
    return terms


def _about_this_company(text, lead, terms):
    """The page mentions an industry word or the company's website, outside the company's own name."""
    if not terms:
        return True
    without_name = re.sub(re.escape(core_name(lead["company_name"])), " ", str(text or ""), flags=re.IGNORECASE).lower()
    return any(term in without_name for term in terms)


def _name_is_the_subject(sentence, name, match):
    """'Remi Health raises €5m': the company name ends shortly before the funding verb, with no other company between."""
    words = re.findall(r"[A-Za-z0-9]+", core_name(name))
    if not words:
        return False
    pattern = r"(?<![A-Za-z0-9])" + r"[\W_]*".join(re.escape(w) for w in words) + r"(?![A-Za-z0-9])"
    for found in re.finditer(pattern, sentence, flags=re.IGNORECASE):
        gap = match.start() - found.end()
        if 0 <= gap <= 40:
            return True
    return False


def signals_from_results(lead, results, today=None, industry=""):
    """Recent funding and AI hiring signals from search results that name the company."""
    today = today or date.today()
    name = lead["company_name"]
    terms = _relevance_terms(lead, industry)
    found = {}
    for raw in results or []:
        try:
            url = clean_url(raw.get("url", ""))
        except (ValueError, UnicodeError):
            continue
        title = str(raw.get("title") or "")
        published = raw.get("published_date")
        host_and_path = re.sub(r"^https?://", "", url)
        host = host_and_path.split("/")[0].lower()
        job_page = (any(host == h or host.endswith("." + h) for h in JOB_HOSTS) or JOB_PATH_RE.search(host_and_path)
                    or HIRING_RE.search(title))
        relevant_page = _about_this_company(f"{title} {raw.get('content', '')} {url}", lead, terms)
        for sentence in [title] + _sentences(raw.get("content")):
            if "recent_funding" not in found and relevant_page and mentions_company(sentence, name):
                match = FUNDING_RE.search(sentence)
                if match and _name_is_the_subject(sentence, name, match) and _is_recent(published, sentence, today) \
                        and not NEGATED_FUNDING_RE.search(sentence) and not CUMULATIVE_FUNDING_RE.search(sentence):
                    found["recent_funding"] = _signal("recent_funding", _quote_around(sentence, match), url, published,
                                                      "signal_search")
            if "hiring_ai" not in found:
                match = AI_ROLE_RE.search(sentence)
                about_company = mentions_company(sentence, name) or mentions_company(title, name)
                if match and about_company and (job_page or HIRING_RE.search(sentence)):
                    found["hiring_ai"] = _signal("hiring_ai", _quote_around(sentence, match), url, published,
                                                 "signal_search")
    return [found[k] for k in ("recent_funding", "hiring_ai") if k in found]


def signal_query(lead):
    # Short query, company name as an exact phrase (searched with exact_match): extra keywords made the search
    # return generic "funding guide" and "startups hiring" articles that never named the company.
    return f'"{core_name(lead["company_name"])}" raised OR hiring OR launches'[:300]


def add_signals(lead, client, today=None, industry=""):
    lead = dict(lead)
    signals = [s for s in [ai_signal_from_sources(lead)] if s]
    status = "free_only"
    if client is not None:
        try:
            require_time(15)
            count_usage(search_requests=1)
            response = client.search(query=signal_query(lead), search_depth="basic", max_results=6,
                                     time_range="year", exact_match=True, exclude_domains=["tavily.com"],
                                     include_published_date=True, include_usage=True, timeout=12)
            count_usage(search_credits=(response.get("usage") or {}).get("credits", 0))
            signals = signals_from_results(lead, response.get("results"), today, industry) + signals
            status = "searched"
        except (RunStopped, TimeBudgetExceeded):
            check_run()
            status = "time_limit"
        except Exception:
            check_run()
            status = "unavailable"
    lead.update(signals=signals, signals_status=status)
    return lead


def add_signals_to_leads(leads, industry=""):
    """Free AI signal for every company; one paid search only for companies that qualified or need review."""
    if not leads:
        return leads
    wanted = [lead.get("qualification_status") in {"qualified", "needs_review"}
              and lead.get("scoring_status") == "complete" for lead in leads]
    if not signals_enabled() or not any(wanted):
        return [add_signals(lead, None) for lead in leads]
    with requests.Session() as session:
        client = TavilyClient(api_key=os.environ["TAVILY_API_KEY"].strip(), session=session)
        return run_bounded(list(zip(leads, wanted)),
                           lambda pair: add_signals(pair[0], client if pair[1] else None, industry=industry),
                           max_workers=4)
