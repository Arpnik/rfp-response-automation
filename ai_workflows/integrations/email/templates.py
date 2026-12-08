"""HTML email templates: lane tables, safe HTML from the reviewer's editor, and the plain-text copy.

Every outbound email is sent as HTML with a plain-text alternative. The HTML a reviewer edits is plain
markup (no styles); `email_document` adds the inline styles mail clients need just before sending.
"""

import html
import re
from html.parser import HTMLParser
from typing import ClassVar

import nh3

ALLOWED_TAGS = {
    "p", "br", "b", "strong", "i", "em", "u", "s", "ul", "ol", "li", "h2", "h3", "hr", "a",
    "table", "thead", "tbody", "tr", "th", "td", "colgroup", "col",
}  # fmt: skip
ALLOWED_ATTRS = {"a": {"href"}, "td": {"colspan", "rowspan"}, "th": {"colspan", "rowspan"}}

SERVICE_LABELS = {
    "STANDARD_GENERAL_CARGO": "General cargo",
    "DANGEROUS_GOODS": "Dangerous goods",
    "FRAGILE_HANDLING": "Fragile handling",
    "HIGH_VALUE_SECURITY": "High-value security",
    "OVERSIZED_CARGO": "Oversized cargo",
    "TEMPERATURE_CONTROLLED_2_8C": "Temperature controlled (2–8 °C)",
}
LANE_TABLE_MARKER = "[LANE TABLE]"  # where the LLM's quote text wants the app's lane table


def service_label(code: str) -> str:
    return SERVICE_LABELS.get(code, code.replace("_", " ").capitalize())


def services_text(codes: list[str] | None) -> str:
    return ", ".join(service_label(c) for c in codes or []) or "—"


def route_text(path: str | None) -> str:
    """'FRA-LHR-JFK' -> 'FRA → LHR → JFK'."""
    codes = re.findall(r"[A-Z]{3}", path or "")
    return " → ".join(codes) if codes else (path or "")


def number(value: float | int | None, decimals: int = 0) -> str:
    if value is None or value == "":
        return ""
    return f"{float(value):,.{decimals}f}"


def sanitize_html(markup: str) -> str:
    """Only the tags and attributes an email needs: no scripts, styles, images, or event handlers."""
    return _flatten_wrappers(_clean(markup))


def _clean(markup: str) -> str:
    return nh3.clean(
        markup or "",
        tags=ALLOWED_TAGS,
        attributes=ALLOWED_ATTRS,
        url_schemes={"http", "https", "mailto"},
        link_rel="noopener noreferrer",
    ).strip()


def _flatten_wrappers(markup: str) -> str:
    """The editor wraps each table cell's and list item's text in <p>; drop those so the sent email has no
    paragraph gaps inside the table (several paragraphs in one cell become line breaks)."""

    def cell(m: re.Match) -> str:
        inner = re.sub(r"</p>\s*<p>", "<br>", m.group(3))
        return m.group(1) + re.sub(r"</?p>", "", inner) + m.group(4)

    out = re.sub(r"(<(td|th)\b[^>]*>)(.*?)(</\2>)", cell, markup, flags=re.S)
    out = re.sub(r"<li>\s*<p>", "<li>", out)
    return re.sub(r"</p>\s*</li>", "</li>", out)


def text_to_html(text: str) -> str:
    """Plain text to paragraphs: blank lines split paragraphs, single newlines become <br>."""
    paras = [p.strip("\n") for p in re.split(r"\n\s*\n", (text or "").strip()) if p.strip()]
    return "".join(f"<p>{html.escape(p).replace(chr(10), '<br>')}</p>" for p in paras)


def looks_like_html(text: str) -> bool:
    return bool(re.match(r"\s*<(p|table|div|h[1-6]|ul|ol)\b", text or "", re.I))


def table_html(columns: list[str], rows: list[list[str]], footer: list[str] | None = None) -> str:
    """A plain <table>; cells are escaped. A row with a single cell spans the remaining columns."""

    def cells(values: list[str], tag: str) -> str:
        out = "".join(f"<{tag}>{html.escape(str(v))}</{tag}>" for v in values[:-1])
        span = len(columns) - len(values) + 1
        last = html.escape(str(values[-1])) if values else ""
        return out + (f'<{tag} colspan="{span}">{last}</{tag}>' if span > 1 else f"<{tag}>{last}</{tag}>")

    head = "<thead><tr>" + "".join(f"<th>{html.escape(c)}</th>" for c in columns) + "</tr></thead>"
    body = "".join(f"<tr>{cells(r, 'td')}</tr>" for r in rows)
    if footer:
        body += f"<tr>{cells(footer, 'th')}</tr>"
    return f"<table>{head}<tbody>{body}</tbody></table>"


# ---------- sending: inline styles for mail clients ----------

FONT = "font-family:Arial,Helvetica,sans-serif;font-size:14px;line-height:1.5;color:#1e293b"
_STYLES = {
    "table": "border-collapse:collapse;margin:12px 0;font-size:13px;width:100%",
    "th": "background:#1e3a5f;color:#ffffff;text-align:left;padding:7px 9px;border:1px solid #1e3a5f;font-weight:600",
    "td": "padding:7px 9px;border:1px solid #cbd5e1;vertical-align:top",
    "p": "margin:0 0 12px",
    "h2": "font-size:18px;margin:16px 0 8px;color:#1e3a5f",
    "h3": "font-size:15px;margin:14px 0 6px;color:#1e3a5f",
    "ul": "margin:0 0 12px;padding-left:22px",
    "ol": "margin:0 0 12px;padding-left:22px",
}


def _inline_styles(markup: str) -> str:
    def add(m: re.Match) -> str:
        tag, rest = m.group(1).lower(), m.group(2) or ""
        return f'<{tag}{rest} style="{_STYLES[tag]}">'

    out = re.sub(r"<(table|th|td|p|h2|h3|ul|ol)(\s[^>]*)?>", add, markup, flags=re.I)
    # Zebra-striped body rows, inline because mail clients drop :nth-child selectors.
    n = 0

    def stripe(m: re.Match) -> str:
        nonlocal n
        n += 1
        return '<tr style="background:#f8fafc">' if n % 2 == 0 else "<tr>"

    return re.sub(r"<tbody>.*?</tbody>", lambda m: re.sub(r"<tr>", stripe, m.group(0)), out, flags=re.S)


def email_document(body_html: str, reference: str) -> str:
    """The full HTML email: the (sanitized) body with inline styles, and the reference footer."""
    ref = html.escape(reference)
    footer = (
        f'<hr style="border:none;border-top:1px solid #cbd5e1;margin:20px 0 10px">'
        f'<p style="margin:0;font-size:12px;color:#64748b">Reference: <b>{ref}</b><br>'
        f"To respond, either reply to this same email, or if you write a new email, keep the reference "
        f"{ref} in its subject line.</p>"
    )
    return (
        '<!DOCTYPE html><html><head><meta charset="utf-8"></head>'
        f'<body style="margin:0;padding:16px;background:#ffffff"><div style="{FONT};max-width:900px">'
        f"{_inline_styles(sanitize_html(body_html))}{footer}</div></body></html>"
    )


# ---------- plain-text copy ----------


_QUOTE_IN, _QUOTE_OUT = "\x00quote-start\x00", "\x00quote-end\x00"


class _TextBuilder(HTMLParser):
    """HTML to readable text. Tables become one ' | '-separated line per row, so each lane's facts stay
    on its own line (the quote fact check and pricing-reply quoting rely on that)."""

    BLOCK: ClassVar[set[str]] = {"p", "div", "h1", "h2", "h3", "h4", "ul", "ol", "table", "hr"}
    SKIP: ClassVar[set[str]] = {"style", "script", "head", "title"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.row: list[str] | None = None
        self.cell: list[str] | None = None
        self.href: str | None = None
        self.link_text: list[str] = []
        self.skip = 0  # inside <style>/<script>/<head>: not text

    def _emit(self, text: str) -> None:
        if self.href:
            self.link_text.append(text)
        (self.cell if self.cell is not None else self.out).append(text)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self.SKIP:
            self.skip += 1
            return
        if tag == "blockquote":
            self.out.append(f"\n{_QUOTE_IN}\n")
        if tag in self.BLOCK:
            self.out.append("\n\n")
        if tag == "hr":
            self.out.append("--\n")
        elif tag == "br":
            self._emit("\n")
        elif tag == "li":
            self.out.append("\n- ")
        elif tag == "tr":
            self.row = []
        elif tag in ("td", "th"):
            self.cell = []
        elif tag == "a":
            self.href, self.link_text = dict(attrs).get("href"), []

    def handle_endtag(self, tag: str) -> None:
        if tag in self.SKIP:
            self.skip = max(0, self.skip - 1)
        elif tag == "blockquote":
            self.out.append(f"\n{_QUOTE_OUT}\n")
        elif tag in ("td", "th") and self.cell is not None and self.row is not None:
            self.row.append(" ".join("".join(self.cell).split()))
            self.cell = None
        elif tag == "tr" and self.row is not None:
            self.out.append(" | ".join(self.row) + "\n")
            self.row = None
        elif tag == "a" and self.href:
            href, shown = self.href, "".join(self.link_text).strip()
            self.href = None
            if href.startswith(("http", "mailto")) and shown != href.removeprefix("mailto:"):
                self._emit(f" ({href.removeprefix('mailto:')})")

    def handle_data(self, data: str) -> None:
        if self.skip:
            return
        if self.row is not None and self.cell is None:
            return  # whitespace between cells
        self._emit(re.sub(r"\s+", " ", data) if self.cell is None else data)


def html_to_text(markup: str) -> str:
    b = _TextBuilder()
    b.feed(markup or "")
    b.close()
    lines: list[str] = []
    depth = 0
    for line in "".join(b.out).splitlines():
        line = line.strip()
        if line in (_QUOTE_IN, _QUOTE_OUT):
            depth = max(0, depth + (1 if line == _QUOTE_IN else -1))
            continue
        line = ("> " * depth + line).rstrip() if depth else line
        if line.replace(">", "").strip() or (lines and lines[-1].replace(">", "").strip()):
            lines.append(line)  # one empty (or empty quoted) line at most in a row
    text = "\n".join(lines)
    return re.sub(r"\n{3,}", "\n\n", text).strip()
