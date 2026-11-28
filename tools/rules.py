"""Deterministic checks for headcount and funding-stage requirements.

The model finds and quotes the evidence; code decides whether "31 employees" fits "10-50 employees" or whether
"raised a Series A" fits "bootstrapped or seed". A size or funding match that code cannot confirm from the quoted
text is downgraded to unknown, so vague evidence ("Early Stage VC", "well-funded") cannot qualify a company.
"""
import math
import re

INF = math.inf
_NUM = r"\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?\s*[kK]\b|\d+"
EMPLOYEE_WORDS = r"(?:employees?|staff|people|headcount|team members|ftes?|workers)"
SIZE_CONTEXT = r"(?:employees?|headcount|team size|staff|company size|workforce|people)"

# Funding stages in order. Pre-seed and accelerator rounds count as seed-stage when a requirement allows seed.
STAGE_ORDER = ["bootstrapped", "pre_seed", "seed", "series_a", "series_b", "series_c", "series_d", "series_e",
               "series_f", "series_g", "series_h", "public", "acquired"]
STAGE_LABEL = {"bootstrapped": "bootstrapped", "pre_seed": "pre-seed", "seed": "seed", "public": "public",
               "acquired": "acquired", **{f"series_{c}": f"Series {c.upper()}" for c in "abcdefgh"}}


def _number(text):
    text = text.replace(",", "").strip()
    if text[-1:] in "kK":
        return float(text[:-1]) * 1000
    return float(text)


def classify_requirement(requirement):
    """'size', 'funding' or None for a requirement label such as 'ICP requirement: 10-50 employees'."""
    if re.match(r"\s*Industry:", requirement, flags=re.IGNORECASE):
        return None
    text = re.sub(r"^ICP requirement:\s*", "", requirement, flags=re.IGNORECASE)
    size, stages = employee_range(text), allowed_stages(text)
    if size and stages:
        return None  # "Series A with 50-200 employees": one rule cannot judge both halves; leave it to the model
    return "size" if size else "funding" if stages else None


def employee_range(text):
    """(low, high) from '10-50 employees', '1,000+ employees', 'under 200 staff', 'more than 500 people'."""
    text = str(text or "")
    if not re.search(EMPLOYEE_WORDS, text, re.IGNORECASE):
        return None
    m = re.search(rf"({_NUM})\s*(?:-|–|—|to)\s*({_NUM})\s*\+?\s*{EMPLOYEE_WORDS}", text, re.IGNORECASE)
    if m:
        return (_number(m.group(1)), _number(m.group(2)))
    m = re.search(rf"({_NUM})\s*\+\s*{EMPLOYEE_WORDS}", text, re.IGNORECASE) or \
        re.search(rf"(?:over|more than|above|at least|>=?)\s*({_NUM})\s*{EMPLOYEE_WORDS}", text, re.IGNORECASE)
    if m:
        return (_number(m.group(1)), INF)
    m = re.search(rf"(?:under|fewer than|less than|below|up to|at most|<=?)\s*({_NUM})\s*{EMPLOYEE_WORDS}",
                  text, re.IGNORECASE)
    if m:
        return (0.0, _number(m.group(1)))
    return None


def employee_count(text):
    """(low, high) headcount stated in evidence: '217 employees', '51-200 employees', '## Headcount - Now: 31'."""
    text = " ".join(evidence_text(text).split())
    m = re.search(rf"({_NUM})\s*(?:-|–|to)\s*({_NUM})\s*\+?\s*(?:total\s+)?{EMPLOYEE_WORDS}", text, re.IGNORECASE) \
        or re.search(rf"{SIZE_CONTEXT}\b[^.\d]{{0,25}}?({_NUM})\s*(?:-|–|to)\s*({_NUM})", text, re.IGNORECASE)
    if m:
        return (_number(m.group(1)), _number(m.group(2)))
    m = re.search(rf"({_NUM})\s*\+\s*{EMPLOYEE_WORDS}", text, re.IGNORECASE)
    if m:
        return (_number(m.group(1)), INF)
    m = re.search(rf"({_NUM})\s*(?:total\s+|full[- ]time\s+)?{EMPLOYEE_WORDS}", text, re.IGNORECASE) \
        or re.search(rf"{SIZE_CONTEXT}\b[^.\d]{{0,25}}?({_NUM})(\+?)(?![\d.,]*\s*(?:%|years?|countries|customers|offices))",
                     text, re.IGNORECASE)
    if m:
        n = _number(m.group(1))
        return (n, INF) if m.lastindex and m.lastindex >= 2 and m.group(2) == "+" else (n, n)
    return None


# Phrases that describe a company's customers or market, not the company itself:
# "we serve Series B-D companies", "built for seed-stage startups", "for companies with 50-500 employees".
AUDIENCE_NOUNS = r"(?:companies|startups|teams|customers|firms|businesses|clients|founders|brands|scale-?ups|" \
                 r"organi[sz]ations|enterprises|smbs?)"
STAGE_AUDIENCE_RE = re.compile(
    r"\b(?:pre-?seed|seed|series\s+[a-h](?:\s*(?:-|–|to|/|,|or|and|&)\s*(?:series\s+)?[a-h]\b)*)"
    rf"(?:[\s-]*stage)?(?:[\s-]*(?:funded|backed))?\s+(?:and\s+\w+\s+)?{AUDIENCE_NOUNS}\b", re.IGNORECASE)
SIZE_AUDIENCE_RE = re.compile(
    rf"\b{AUDIENCE_NOUNS}\s+(?:with|of|from|up to|between|having)\s+[^.]{{0,30}}?\b(?:employees|staff|people)\b",
    re.IGNORECASE)


def evidence_text(text):
    """Evidence with customer/market descriptions removed, so they are not read as the company's own facts."""
    return SIZE_AUDIENCE_RE.sub(" ", STAGE_AUDIENCE_RE.sub(" ", str(text or "")))


def _stages_in(text):
    text = str(text or "").lower()
    found = []
    if re.search(r"\bbootstrapped\b|\bself[- ]funded\b|\bno outside (?:funding|investment)\b", text):
        found.append("bootstrapped")
    if re.search(r"\bpre[- ]?seed\b|\baccelerator\b|\bincubator\b", text):
        found.append("pre_seed")
    if re.search(r"(?<!pre-)(?<!pre )(?<!pre)\bseed\b", text):
        found.append("seed")
    for letters in re.findall(r"\bseries\s+([a-h])\b((?:\s*(?:,|or|and|/|&|-|–|to)\s*(?:series\s+)?[a-h]\b)*)", text):
        for letter in re.findall(r"\b([a-h])\b", letters[0] + " " + letters[1]):
            found.append(f"series_{letter}")
    if re.search(r"\b(?:ipo|publicly traded|public company|listed on (?:the )?(?:nyse|nasdaq|lse))\b", text):
        found.append("public")
    if re.search(r"\bacquired by\b|\bwas acquired\b", text):
        found.append("acquired")
    return found


def allowed_stages(text):
    """Stages a requirement accepts: 'Series A or B' -> {series_a, series_b}; 'seed to Series B' -> seed..B."""
    stages = _stages_in(text)
    if not stages:
        return set()
    ordered = sorted(set(stages), key=STAGE_ORDER.index)
    is_range = re.search(r"\bto\b|through|–|\b[a-h]\s*-\s*(?:series\s+)?[a-h]\b|seed\s*-\s*series", str(text),
                         re.IGNORECASE)
    if is_range and len(ordered) >= 2:
        ordered = STAGE_ORDER[STAGE_ORDER.index(ordered[0]):STAGE_ORDER.index(ordered[-1]) + 1]
    allowed = set(ordered)
    if "seed" in allowed:
        allowed.add("pre_seed")
    return allowed


def latest_stage(text):
    """The most advanced funding stage stated in evidence about the company itself, or None."""
    stages = _stages_in(evidence_text(text))
    return max(stages, key=STAGE_ORDER.index) if stages else None


def _fmt(value):
    return "no upper limit" if value == INF else f"{int(value):,}"


def _range_text(low, high):
    if high == INF:
        return f"{_fmt(low)}+"
    return _fmt(low) if low == high else f"{_fmt(low)}-{_fmt(high)}"


def check(requirement, evidence_texts):
    """Return (verdict, note) for a size or funding requirement, or None when no rule applies or can decide."""
    kind = classify_requirement(requirement)
    if kind == "size":
        want = employee_range(requirement)
        for text in evidence_texts:
            have = employee_count(text)
            if not have:
                continue
            if want[0] <= have[0] and have[1] <= want[1]:
                return "match", f"{_range_text(*have)} employees is within {_range_text(*want)}"
            if have[1] < want[0] or have[0] > want[1]:
                return "mismatch", f"{_range_text(*have)} employees is outside {_range_text(*want)}"
        return None
    if kind == "funding":
        allowed = allowed_stages(re.sub(r"^ICP requirement:\s*", "", requirement, flags=re.IGNORECASE))
        stages = [s for s in (latest_stage(text) for text in evidence_texts) if s]
        if not stages:
            return None
        stage = max(stages, key=STAGE_ORDER.index)
        wanted = ", ".join(STAGE_LABEL[s] for s in sorted(allowed, key=STAGE_ORDER.index))
        if stage in allowed:
            return "match", f"latest stage found: {STAGE_LABEL[stage]} (accepted: {wanted})"
        return "mismatch", f"latest stage found: {STAGE_LABEL[stage]} (accepted: {wanted})"
    return None


def apply_rules(criteria, facts):
    """Overrule the model on size and funding requirements where the quoted evidence decides it.

    `criteria` are validated criteria (each citation already verified to exist verbatim in a source);
    `facts` are validated facts with citations. Returns new criteria dicts.
    """
    checked = []
    for criterion in criteria:
        kind = classify_requirement(criterion["requirement"])
        if not kind:
            checked.append(criterion)
            continue
        fact = facts.get("employees" if kind == "size" else "funding") or {}
        citations = list(criterion.get("citations", []))
        if fact.get("citation") and all(c["quote"] != fact["citation"]["quote"] for c in citations):
            citations.append(fact["citation"])
        texts = [c["quote"] for c in citations]
        if fact.get("value"):
            texts.insert(0, fact["value"] + (" employees" if kind == "size" and fact["value"].strip().isdigit() else ""))
        result = check(criterion["requirement"], texts)
        if result:
            verdict, note = result
            relevant = [c for c in citations if check(criterion["requirement"], [c["quote"]])] or citations
            checked.append(dict(criterion, verdict=verdict, citations=relevant, checked_by="rule", rule_note=note))
        elif criterion["verdict"] == "match":
            # A size or funding match must be confirmable from the quote itself.
            checked.append(dict(criterion, verdict="unknown", checked_by="rule",
                                rule_note="The quote does not state a headcount or funding stage that can be checked."))
        else:
            checked.append(criterion)
    return checked
