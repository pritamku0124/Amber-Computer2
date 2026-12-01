"""Turn an HTML page into clean text lines a spec extractor can read.

* Table rows become "Header: Value" lines (`<tr><th>Power</th><td>75 W</td></tr>` -> "Power: 75 W").
* `<dt>/<dd>` pairs become "Term: Definition".
* Scripts, styles and HIDDEN elements are dropped. Hidden text is a classic place
  to plant prompt-injection instructions, and humans can't see it anyway.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from html.parser import HTMLParser

SKIP_TAGS = {"script", "style", "noscript", "template", "svg", "iframe", "object"}
VOID_TAGS = {"br", "img", "meta", "link", "input", "hr", "source", "wbr", "area", "base", "col", "embed", "track"}
BLOCK_TAGS = {
    "p", "div", "br", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article",
    "header", "footer", "table", "tbody", "thead", "dl", "dd", "main", "aside", "nav", "form", "hr",
}


def _is_hidden(attrs: dict[str, str | None]) -> bool:
    style = (attrs.get("style") or "").replace(" ", "").lower()
    return (
        "hidden" in attrs
        or attrs.get("aria-hidden") == "true"
        or "display:none" in style
        or "visibility:hidden" in style
    )


@dataclass
class PageText:
    title: str | None
    lines: list[str] = field(default_factory=list)


class _Extractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.lines: list[str] = []
        self.buf: list[str] = []
        self.title: str | None = None
        self._in_title = False
        self._skip_tag: str | None = None
        self._skip_depth = 0
        self._row: list[str] | None = None
        self._cell: list[str] | None = None

    def _flush(self):
        text = re.sub(r"\s+", " ", "".join(self.buf)).strip()
        if text:
            self.lines.append(text)
        self.buf = []

    def handle_starttag(self, tag, attrs):
        if self._skip_tag:
            if tag == self._skip_tag and tag not in VOID_TAGS:
                self._skip_depth += 1
            return
        attr_map = dict(attrs)
        if tag in SKIP_TAGS or (tag not in VOID_TAGS and _is_hidden(attr_map)):
            self._skip_tag, self._skip_depth = tag, 1
            return
        if tag == "title":
            self._in_title = True
        elif tag == "tr":
            self._flush()
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []
        elif tag == "dt":
            self._flush()
        elif tag in BLOCK_TAGS:
            self._flush()

    def handle_endtag(self, tag):
        if self._skip_tag:
            if tag == self._skip_tag:
                self._skip_depth -= 1
                if self._skip_depth == 0:
                    self._skip_tag = None
            return
        if tag == "title":
            self._in_title = False
        elif tag in ("td", "th") and self._cell is not None and self._row is not None:
            cell = re.sub(r"\s+", " ", "".join(self._cell)).strip()
            if cell:
                self._row.append(cell)
            self._cell = None
        elif tag == "tr" and self._row is not None:
            if self._row:
                first, rest = self._row[0], self._row[1:]
                self.lines.append(f"{first}: {' | '.join(rest)}" if rest else first)
            self._row = None
        elif tag == "dt":
            self.buf.append(": ")
        elif tag in BLOCK_TAGS:
            self._flush()

    def handle_data(self, data):
        if self._skip_tag:
            return
        if self._in_title:
            self.title = ((self.title or "") + data).strip()
        elif self._cell is not None:
            self._cell.append(data)
        else:
            self.buf.append(data)

    def close(self):
        super().close()
        self._flush()


def html_to_text(html: str) -> PageText:
    parser = _Extractor()
    parser.feed(html)
    parser.close()
    # dt/dd produce "Term: " + newline + "Definition"; join those back together.
    merged: list[str] = []
    for line in parser.lines:
        if merged and merged[-1].endswith(":"):
            merged[-1] = f"{merged[-1]} {line}"
        else:
            merged.append(line)
    return PageText(title=parser.title, lines=merged)
