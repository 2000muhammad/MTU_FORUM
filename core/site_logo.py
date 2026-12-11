"""Find the logo of a web site from its address.

The page is downloaded by the server, so the address is checked first: only
http/https, and never a host that resolves to a private, loopback or other
internal address (an administrator must not be able to make the server read
internal services). Redirects are followed by hand so every hop is checked.
"""
import ipaddress
import re
import socket
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

import requests

MAX_HTML_BYTES = 400_000
MAX_REDIRECTS = 4
TIMEOUT_SECONDS = 6
USER_AGENT = "Mozilla/5.0 (compatible; site-logo-fetcher)"


class LogoLookupError(Exception):
    pass


def _is_public_host(hostname):
    try:
        addresses = {item[4][0] for item in socket.getaddrinfo(hostname, None)}
    except (socket.gaierror, UnicodeError):
        return False
    if not addresses:
        return False
    for address in addresses:
        ip = ipaddress.ip_address(address.split("%")[0])
        if not ip.is_global or ip.is_multicast:
            return False
    return True


def _checked_url(url):
    parsed = urlparse(url or "")
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise LogoLookupError("Адрес сайта должен начинаться с http:// или https://.")
    if not _is_public_host(parsed.hostname):
        raise LogoLookupError("Адрес сайта недоступен или указывает на внутреннюю сеть.")
    return url


def _download_html(url):
    for _ in range(MAX_REDIRECTS + 1):
        _checked_url(url)
        try:
            response = requests.get(
                url,
                timeout=TIMEOUT_SECONDS,
                allow_redirects=False,
                stream=True,
                headers={"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml"},
            )
        except requests.RequestException as exc:
            raise LogoLookupError("Сайт не ответил.") from exc
        try:
            if response.is_redirect or response.status_code in {301, 302, 303, 307, 308}:
                location = response.headers.get("Location")
                if not location:
                    raise LogoLookupError("Сайт вернул перенаправление без адреса.")
                url = urljoin(url, location)
                continue
            if response.status_code >= 400:
                raise LogoLookupError(f"Сайт ответил ошибкой {response.status_code}.")
            body = b""
            for chunk in response.iter_content(16_384):
                body += chunk
                if len(body) >= MAX_HTML_BYTES:
                    break
            return url, body[:MAX_HTML_BYTES].decode(response.encoding or "utf-8", "replace")
        finally:
            response.close()
    raise LogoLookupError("Слишком много перенаправлений.")


class _IconParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.candidates = []  # (priority, size, href)
        self.base = None

    def handle_starttag(self, tag, attrs):
        attrs = {key.lower(): (value or "") for key, value in attrs}
        if tag == "base" and attrs.get("href") and self.base is None:
            self.base = attrs["href"]
        elif tag == "link" and attrs.get("href"):
            rel = set(attrs.get("rel", "").lower().split())
            if rel & {"apple-touch-icon", "apple-touch-icon-precomposed"}:
                priority = 3
            elif "icon" in rel:
                priority = 2
            else:
                return
            sizes = [int(value) for value in re.findall(r"(\d+)x\d+", attrs.get("sizes", "").lower())]
            self.candidates.append((priority, max(sizes, default=0), attrs["href"]))
        elif tag == "meta" and attrs.get("content"):
            name = (attrs.get("property") or attrs.get("name") or "").lower()
            if name in {"og:image", "og:image:url", "twitter:image"}:
                self.candidates.append((1, 0, attrs["content"]))


def discover_logo_url(site_url):
    """Return the address of the best logo/icon declared by the site.

    Order: apple-touch-icon, then the largest <link rel="icon">, then the
    social preview image. Raises LogoLookupError when nothing usable is found.
    """
    final_url, html = _download_html(site_url)
    parser = _IconParser()
    try:
        parser.feed(html)
    except Exception as exc:  # malformed markup must not break saving a record
        raise LogoLookupError("Не удалось разобрать страницу сайта.") from exc
    base = urljoin(final_url, parser.base) if parser.base else final_url
    for _priority, _size, href in sorted(parser.candidates, key=lambda item: (item[0], item[1]), reverse=True):
        candidate = urljoin(base, href.strip())
        if urlparse(candidate).scheme in {"http", "https"} and len(candidate) <= 500:
            return candidate
    raise LogoLookupError("На сайте не найден логотип.")
