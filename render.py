#!/usr/bin/python3.14
"""Markdown to HTML for MeKan. The only module that makes HTML from user text.

Python-Markdown is changed so that user text cannot inject HTML or script:
raw HTML and `<...>` autolinks are not recognised (they show as typed), and a
tree processor checks every link target against an allow-list of schemes.
"""

import re
import xml.etree.ElementTree as etree

import markdown
from flask import g, has_app_context
from markdown.inlinepatterns import InlineProcessor
from markdown.treeprocessors import Treeprocessor
from markdown.util import AtomicString
from markupsafe import Markup

ALLOWED_SCHEMES = ("http", "https", "mailto")
# A scheme as defined by RFC 3986. Anything else before the first ":" (spaces,
# entities, control characters such as Markdown's \x02 marker) fails to match.
_SCHEME_RE = re.compile(r"([A-Za-z][A-Za-z0-9+.\-]*):")
_TRAILING = ".,;:)]"

# Block processors removed for titles: only plain paragraphs remain, so
# "# x", "- a", "___", "[id]: url" and indented text stay text.
_INLINE_REMOVED_BLOCKS = ("empty", "indent", "code", "hashheader", "setextheader",
                          "hr", "olist", "ulist", "quote", "reference")


class BareUrlProcessor(InlineProcessor):
    """Turns a bare http(s) URL into a link, leaving trailing punctuation out."""

    # Never inside link text: `[https://a.org](https://b.org)` is one link.
    ANCESTOR_EXCLUDES = ("a",)

    def handleMatch(self, m: re.Match, data: str):
        url = m.group(1).rstrip(_TRAILING)
        link = etree.Element("a")
        link.set("href", url)
        link.text = AtomicString(url)  # not parsed again (keeps "_" in a_b_c)
        return link, m.start(0), m.start(0) + len(url)


class LinkCheckProcessor(Treeprocessor):
    """The allow-list: only http, https and mailto targets stay links."""

    def run(self, root: etree.Element) -> None:
        for el in root.iter():
            if el.tag == "img":
                # An image becomes a link to its source; MeKan shows no images.
                src, alt = el.get("src", ""), el.get("alt", "")
                el.attrib.clear()
                el.tag = "a"
                el.set("href", src)
                el.text = alt or src
            if el.tag != "a":
                continue
            target = el.get("href", "").strip()
            match = _SCHEME_RE.match(target)
            if match is None or match.group(1).lower() not in ALLOWED_SCHEMES:
                # Replaced by its text: a span without attributes.
                el.attrib.clear()
                el.tag = "span"
                continue
            el.attrib.clear()
            el.set("href", target)
            el.set("target", "_blank")
            el.set("rel", "noopener noreferrer")


def build_converter(inline: bool = False) -> markdown.Markdown:
    """A hardened Markdown converter, for blocks (descriptions) or titles."""
    if inline:
        md = markdown.Markdown()
        for name in _INLINE_REMOVED_BLOCKS:
            md.parser.blockprocessors.deregister(name)
    else:
        md = markdown.Markdown(extensions=["fenced_code", "sane_lists", "nl2br"])
    md.preprocessors.deregister("html_block")
    for name in ("html", "autolink", "automail"):
        md.inlinePatterns.deregister(name)
    md.inlinePatterns.register(
        BareUrlProcessor(r"(https?://[^\s<>\x02\x03]+)", md), "bare_url", 115)
    md.treeprocessors.register(LinkCheckProcessor(md), "link_check", 15)
    return md


def _converter(inline: bool) -> markdown.Markdown:
    """One converter pair per request when Flask runs, else a fresh one."""
    if not has_app_context():
        return build_converter(inline)
    name = "md_inline" if inline else "md_block"
    md = g.get(name)
    if md is None:
        md = build_converter(inline)
        setattr(g, name, md)
    return md.reset()


def render_block(text: str) -> Markup:
    """Description and text fields."""
    return Markup(_converter(False).convert(text))


def render_inline(text: str) -> Markup:
    """Titles: one line, inline Markdown only, no outer <p>."""
    html = _converter(True).convert(text.replace("\r", " ").replace("\n", " "))
    if html.startswith("<p>") and html.endswith("</p>"):
        html = html[3:-4]
    return Markup(html)


def self_check() -> None:
    assert "&lt;script&gt;" in render_block("<script>alert(1)</script>")
    assert "href" not in render_block("[x](javascript:alert(1))")
    assert render_block("see https://example.com.") == (
        '<p>see <a href="https://example.com" rel="noopener noreferrer" '
        'target="_blank">https://example.com</a>.</p>')
    assert render_inline("# **x**") == "# <strong>x</strong>"
    print("render.py self-check passed")


if __name__ == "__main__":
    self_check()
