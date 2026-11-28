"""Bounded fetching pinned to a validated IP, with TLS hostname verification."""
from datetime import datetime, timezone
import socket
import time
from urllib.parse import urlsplit, urljoin

from bs4 import BeautifulSoup
import urllib3

from agent.runtime import check_run, RunStopped, run_bounded
from tools.urls import clean_url, profile_kind, public_ip

MAX_BYTES = 512 * 1024
MAX_REDIRECTS = 3


def public_addresses(host, port):
    answers = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    addresses = list(dict.fromkeys(item[4][0] for item in answers))
    if not addresses:
        raise ValueError("No DNS addresses")
    for address in addresses:
        if not public_ip(address):
            raise ValueError("Blocked non-public DNS address")
    return addresses


def _content_length(headers):
    raw = (headers.get("Content-Length") or "").strip()
    if not raw:
        return 0
    try:
        return max(0, int(raw))
    except ValueError:
        return 0


def _response_charset(headers):
    content_type = headers.get("Content-Type", "")
    for part in content_type.split(";")[1:]:
        name, _, value = part.strip().partition("=")
        if name.lower() == "charset" and value:
            return value.strip().strip('"').strip("'")
    return "utf-8"


def _open_url(address, port, parsed, remaining):
    options = dict(host=address, port=port, maxsize=1, retries=False,
                   timeout=urllib3.Timeout(connect=min(3, remaining), read=min(3, remaining)))
    if parsed.scheme == "https":
        pool = urllib3.HTTPSConnectionPool(**options, server_hostname=parsed.hostname,
                                          assert_hostname=parsed.hostname, cert_reqs="CERT_REQUIRED")
    else:
        pool = urllib3.HTTPConnectionPool(**options)
    path = parsed.path + ("?" + parsed.query if parsed.query else "")
    try:
        response = pool.urlopen("GET", path, headers={"Host": parsed.netloc,
            "User-Agent": "LeadFlowResearch/1.0", "Accept": "text/html", "Accept-Encoding": "identity"},
            redirect=False, preload_content=False, retries=False)
        return pool, response
    except Exception:
        pool.close()
        raise


def fetch_html(url, timeout=6):
    deadline = time.monotonic() + timeout
    for _ in range(MAX_REDIRECTS + 1):
        check_run()
        url = clean_url(url)
        parsed = urlsplit(url)
        port = 443 if parsed.scheme == "https" else 80
        addresses = public_addresses(parsed.hostname, port)
        pool, response = None, None
        last_error = None
        for address in addresses:
            check_run()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("Fetch deadline exceeded")
            try:
                pool, response = _open_url(address, port, parsed, remaining)
                break
            except (OSError, urllib3.exceptions.HTTPError) as exc:
                last_error = exc
        if response is None:
            raise last_error or OSError("Unable to connect to public addresses")
        try:
            if response.status in {301, 302, 303, 307, 308}:
                location = (response.headers.get("Location") or "").strip()
                if not location:
                    raise ValueError("Redirect missing Location")
                url = urljoin(url, location)
                continue
            if response.status != 200 or "text/html" not in response.headers.get("Content-Type", "").lower():
                raise ValueError("Not an HTML success response")
            if response.headers.get("Content-Encoding", "identity").lower() != "identity":
                raise ValueError("Compressed responses are not accepted")
            if _content_length(response.headers) > MAX_BYTES:
                raise ValueError("Page too large")
            body = bytearray()
            while True:
                check_run()
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("Fetch deadline exceeded")
                connection = response.connection
                if connection and connection.sock:
                    connection.sock.settimeout(min(3, remaining))
                chunk = response.read1(min(32768, MAX_BYTES + 1 - len(body)), decode_content=False)
                if not chunk:
                    encoding = _response_charset(response.headers)
                    try:
                        return bytes(body).decode(encoding, errors="replace"), url
                    except LookupError:
                        return bytes(body).decode("utf-8", errors="replace"), url
                body.extend(chunk)
                if len(body) > MAX_BYTES:
                    raise ValueError("Page too large")
        finally:
            if response:
                response.close()
            pool.close()
    raise ValueError("Too many redirects")


def page_text(html):
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "nav", "footer", "header", "noscript", "iframe"]):
        tag.decompose()
    meta = soup.find("meta", attrs={"name": "description"})
    description = meta.get("content", "") if meta else ""
    return " ".join((description + " " + soup.get_text(" ", strip=True)).split())[:6000]


def enrich_lead(lead):
    check_run()
    lead = dict(lead)
    url = lead.get("website")
    if not url or profile_kind(url):
        lead["enrichment_status"] = "profile_only"
        return lead
    base = urlsplit(clean_url(url))
    candidates = list(dict.fromkeys([
        clean_url(url),
        f"{base.scheme}://{base.netloc}/about",
        f"{base.scheme}://{base.netloc}/",
    ]))
    for candidate in candidates:
        try:
            html, final_url = fetch_html(candidate)
            text = page_text(html)
            if len(text) < 80:
                continue
            sources = list(lead.get("sources", []))
            sources.append({"id": f"s{len(sources)}", "url": final_url, "text": text,
                "kind": "company_page", "retrieved_at": datetime.now(timezone.utc).isoformat()})
            lead.update(sources=sources, enrichment_status="enriched")
            return lead
        except RunStopped:
            raise
        except (ValueError, OSError, urllib3.exceptions.HTTPError):
            continue
    lead["enrichment_status"] = "unavailable"
    return lead


def enrich_all_leads(leads):
    return run_bounded(leads, enrich_lead, max_workers=4)
