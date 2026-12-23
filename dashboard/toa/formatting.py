"""Render TOA's stored rich stimulus with the same limited HTML vocabulary."""

from __future__ import annotations

from markupsafe import Markup, escape
import nh3

RICH_PREFIX = "<!--toa-rich-->"
RICH_TAGS = {"b", "strong", "i", "em", "u", "s", "span", "div", "p", "br", "ul", "ol", "li"}


def format_stimulus(value: str | None) -> Markup:
    text = value or ""
    if text.startswith(RICH_PREFIX):
        cleaned = nh3.clean(
            text[len(RICH_PREFIX):],
            tags=RICH_TAGS,
            attributes={"*": {"style"}},
            filter_style_properties={"text-align", "font-size", "line-height"},
            clean_content_tags={"script", "style", "iframe", "object", "svg", "math"},
        )
        return Markup(cleaned)
    return Markup("<br>".join(str(escape(line)) for line in text.split("\n")))
