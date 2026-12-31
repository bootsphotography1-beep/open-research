"""Extract short, attributed passages from user-supplied public reading lists."""
import ipaddress
import re
import socket
from html.parser import HTMLParser
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .sync import _url


def public(url):
    parts = urlsplit(url)
    if not _url(url) or parts.scheme != "https" or parts.port not in (443, None):
        raise ValueError("public HTTPS sources only")
    for addr in socket.getaddrinfo(parts.hostname, 443):
        if not ipaddress.ip_address(addr[4][0]).is_global:
            raise ValueError("non-public source")
    return url


class Redirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return super().redirect_request(req, fp, code, msg, headers, public(newurl))


class Passages(HTMLParser):
    def __init__(self):
        super().__init__()
        self.notes = []
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "nav", "footer", "svg", "noscript"):
            self.hidden += 1
        if self.hidden:
            return
        fields = dict(attrs)
        if tag == "meta" and fields.get("name") in ("description", "twitter:description"):
            self.notes.append(fields.get("content") or "")
        if tag in ("p", "li", "blockquote"):
            self.parts = []

    def handle_data(self, text):
        if not self.hidden:
            self.parts.append(text)

    def handle_endtag(self, tag):
        if tag in ("script", "style", "nav", "footer", "svg", "noscript"):
            self.hidden = max(0, self.hidden - 1)
        if tag in ("p", "li", "blockquote") and not self.hidden:
            self.notes.append(" ".join(self.parts))
            self.parts = []


def read(url, topic):
    req = Request(public(url), headers={"User-Agent": "Open-Research/0.2"})
    with build_opener(Redirect).open(req, timeout=8) as page:
        if page.headers.get_content_type() != "text/html":
            return []
        parser = Passages()
        parser.feed(page.read(1_500_000).decode("utf8", "replace"))
        final = page.geturl()
    keys = set(re.findall(r"[a-z]{4,}", topic.lower()))
    notes = dict.fromkeys(" ".join(s.split()) for s in parser.notes)
    candidates = [s for s in notes if len(s) >= 65 and not re.search(
        r"accept cookies|cookie policy|privacy policy|enable javascript|captcha|sign in to", s, re.I)]
    candidates.sort(key=lambda s: len(keys.intersection(re.findall(r"[a-z]+", s.lower()))),
                    reverse=True)
    return [{"claim": "Source excerpt: “" + (s[:420] + "…" if len(s) > 420 else s) + "”",
             "urls": [final]} for s in candidates[:2]]
