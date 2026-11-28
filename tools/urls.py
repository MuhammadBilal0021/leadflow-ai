"""URL syntax and company identity; DNS enforcement is in the fetcher."""
import ipaddress
import re
from urllib.parse import urlsplit, urlunsplit

PROFILE_HOSTS = {
    "crunchbase.com": ("/organization/",),
    "linkedin.com": ("/company/",),
    "builtin.com": ("/company/",),
    "wellfound.com": ("/company/", "/companies/"),
    "angel.co": ("/company/",),
    "ycombinator.com": ("/companies/",),
    "tracxn.com": ("/d/companies/",),
    "pitchbook.com": ("/profiles/company/",),
    "dealroom.co": ("/companies/",),
    "clutch.co": ("/profile/",),
    "glassdoor.com": ("/Overview/",),
    "producthunt.com": ("/products/",),
}


def public_ip(value):
    address = ipaddress.ip_address(value)
    if not address.is_global or address.is_reserved or address.is_multicast:
        return False
    if address.version == 6:
        # Reject legacy site-local and translation/tunnel routes that may embed private IPv4.
        return (address in ipaddress.IPv6Network("2000::/3")
                and not address.sixtofour and not address.teredo
                and not address.ipv4_mapped and not address.is_site_local)
    return True


def clean_url(value: str) -> str:
    if not isinstance(value, str) or len(value) > 2048 or re.search(r'[\s\\<>"\x00-\x1f\x7f]', value):
        raise ValueError("Invalid URL")
    parsed = urlsplit(value)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Only HTTP(S) URLs without credentials are allowed")
    host = parsed.hostname.encode("idna").decode("ascii").lower().rstrip(".")
    if parsed.port not in {None, 80 if parsed.scheme == "http" else 443}:
        raise ValueError("Nonstandard ports are not allowed")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        if not re.fullmatch(r"[a-z0-9.-]+", host) or "." not in host:
            raise ValueError("Invalid public hostname") from None
    else:
        if not public_ip(address):
            raise ValueError("Non-public address")
    authority = f"[{host}]" if ":" in host else host
    return urlunsplit((parsed.scheme, authority, parsed.path or "/", parsed.query, ""))


NON_COMPANY_SLUGS = {
    "industry", "industries", "location", "locations", "batch", "batches",
    "jobs", "top-companies", "tags", "tag", "founders", "search", "about",
    "categories", "category", "collections", "collection",
}


def _profile_slug_parts(path: str, prefix: str) -> list[str]:
    if not path.startswith(prefix):
        return []
    rest = [part for part in path[len(prefix):].split("/") if part]
    if not rest or rest[0].lower() in NON_COMPANY_SLUGS:
        return []
    if prefix == "/companies/" and len(rest) > 1:
        return []
    prefix_parts = [part for part in prefix.split("/") if part]
    return prefix_parts + [rest[0]]


def profile_kind(url: str) -> str | None:
    parsed = urlsplit(clean_url(url))
    host = parsed.hostname.removeprefix("www.")
    for domain, prefixes in PROFILE_HOSTS.items():
        if host == domain or host.endswith("." + domain):
            for prefix in prefixes:
                if _profile_slug_parts(parsed.path, prefix):
                    return domain
            return "directory"
    return None


def company_key(url: str) -> str:
    parsed = urlsplit(clean_url(url))
    host = parsed.hostname.removeprefix("www.")
    kind = profile_kind(url)
    if kind:
        prefixes = PROFILE_HOSTS.get(kind, ())
        for prefix in prefixes:
            slug_parts = _profile_slug_parts(parsed.path, prefix)
            if slug_parts:
                return host + "/" + "/".join(part.lower() for part in slug_parts)
        return host + "/" + "/".join(parsed.path.strip("/").lower().split("/")[:2])
    return host
