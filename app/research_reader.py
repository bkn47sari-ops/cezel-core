"""Bounded text extraction for HTML supplied by a trusted retrieval adapter.

This module never fetches URLs. Network retrieval remains a separate,
disabled capability until a DNS-pinned transport is implemented.
"""
from __future__ import annotations

from html.parser import HTMLParser
import re

MAX_HTML_BYTES = 1_000_000
MAX_EXTRACTED_CHARS = 20_000
SKIP_TAGS = {"script", "style", "noscript", "svg", "template", "iframe", "object"}


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.title_parts: list[str] = []
        self.skip_depth = 0
        self.in_title = False

    def handle_starttag(self, tag: str, attrs) -> None:
        tag = tag.casefold()
        if tag in SKIP_TAGS:
            self.skip_depth += 1
        elif tag == "title" and not self.skip_depth:
            self.in_title = True
        elif tag in {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "section"} and not self.skip_depth:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.casefold()
        if tag in SKIP_TAGS and self.skip_depth:
            self.skip_depth -= 1
        elif tag == "title":
            self.in_title = False
        elif tag in {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "section"} and not self.skip_depth:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self.skip_depth:
            return
        if self.in_title:
            self.title_parts.append(data)
        else:
            self.parts.append(data)


def extract_html_text(html: str) -> dict[str, object]:
    if not isinstance(html, str):
        raise ValueError("html_must_be_text")
    if len(html.encode("utf-8")) > MAX_HTML_BYTES:
        raise ValueError("html_payload_too_large")

    parser = _TextExtractor()
    parser.feed(html)
    parser.close()
    raw_text = " ".join(parser.parts)
    normalized = re.sub(r"[\t\r\f\v ]+", " ", raw_text)
    normalized = re.sub(r" *\n *", "\n", normalized)
    normalized = re.sub(r"\n{3,}", "\n\n", normalized).strip()
    title = re.sub(r"\s+", " ", " ".join(parser.title_parts)).strip()
    return {
        "title": title[:300],
        "text": normalized[:MAX_EXTRACTED_CHARS],
        "character_count": min(len(normalized), MAX_EXTRACTED_CHARS),
        "truncated": len(normalized) > MAX_EXTRACTED_CHARS,
        "raw_html_stored": False,
        "network_request_made": False,
    }
