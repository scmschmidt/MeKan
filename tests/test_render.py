"""Tests for render.py. They run without a Flask app context."""

import unittest

from render import render_block, render_inline

LINK = 'rel="noopener noreferrer" target="_blank"'


def a(url, text=None):
    return f'<a href="{url}" {LINK}>{text or url}</a>'


class BlockTest(unittest.TestCase):
    def test_raw_html_is_text(self):
        html = render_block("<script>alert(1)</script> and <b>bold</b>")
        self.assertNotIn("<script", html)
        self.assertNotIn("<b>", html)
        self.assertIn("&lt;script&gt;", html)

    def test_autolinks_appear_as_typed(self):
        self.assertEqual(render_block("<javascript:alert(1)>"),
                         "<p>&lt;javascript:alert(1)&gt;</p>")
        self.assertEqual(render_block("<a@b.c>"), "<p>&lt;a@b.c&gt;</p>")
        self.assertEqual(render_block("<https://x.org>"),
                         f"<p>&lt;{a('https://x.org')}&gt;</p>")

    def test_entities(self):
        self.assertEqual(render_block("a &amp; b"), "<p>a &amp; b</p>")
        html = render_block("&lt;b&gt;")
        self.assertEqual(html, "<p>&lt;b&gt;</p>")

    def test_rejected_targets(self):
        for text in ("[x](javascript:alert(1))",
                     "[x](JavaScript:alert(1))",
                     "[x](&#106;avascript:alert(1))",
                     "[x](java\tscript:alert(1))",
                     "[x](data:text/html,hi)",
                     "[x](//evil.example)",
                     "[x](/path)",
                     "[x][1]\n\n[1]: javascript:alert(1)",
                     "![x](javascript:alert(1))"):
            html = render_block(text)
            self.assertNotIn("href", html, text)
            self.assertIn("x", html, text)

    def test_allowed_links(self):
        self.assertEqual(render_block("[mail](mailto:me@example.com)"),
                         f"<p>{a('mailto:me@example.com', 'mail')}</p>")
        self.assertEqual(render_block("![pic](https://x.org/p.png)"),
                         f"<p>{a('https://x.org/p.png', 'pic')}</p>")
        self.assertEqual(render_block("[t](https://x.org)"),
                         f"<p>{a('https://x.org', 't')}</p>")
        self.assertEqual(render_block("[https://a.org](https://b.org)"),
                         f"<p>{a('https://b.org', 'https://a.org')}</p>")
        self.assertEqual(render_block("[ref][1]\n\n[1]: https://x.org"),
                         f"<p>{a('https://x.org', 'ref')}</p>")

    def test_bare_urls(self):
        self.assertEqual(render_block("see https://example.com."),
                         f"<p>see {a('https://example.com')}.</p>")
        self.assertEqual(render_block("(https://example.com/x), next"),
                         f"<p>({a('https://example.com/x')}), next</p>")
        self.assertEqual(render_block("`https://c.org`"),
                         "<p><code>https://c.org</code></p>")
        self.assertEqual(render_block("https://d.org/a_b_c"),
                         f"<p>{a('https://d.org/a_b_c')}</p>")
        self.assertEqual(render_block(r"[x](https://a.org/a\_b)"),
                         f"<p>{a('https://a.org/a_b', 'x')}</p>")

    def test_markdown_basics(self):
        self.assertEqual(render_block("**b**"), "<p><strong>b</strong></p>")
        self.assertIn("<em>a <strong>b</strong></em>", render_block("*a **b***"))
        html = render_block("```\n<x> & y\n```")
        self.assertIn("<pre><code>&lt;x&gt; &amp; y\n</code></pre>", html)
        self.assertEqual(render_block("a\nb"), "<p>a<br />\nb</p>")
        self.assertIn("<ul>", render_block("- a\n- b"))


class InlineTest(unittest.TestCase):
    def test_block_syntax_stays_text(self):
        for text in ("# x", "___", "[id]: http://x.org", "    indented", "- a", "1. a",
                     "> q", "```"):
            html = render_inline(text)
            self.assertNotIn("<p>", html, text)
            self.assertNotIn("<h1>", html, text)
            self.assertNotIn("<hr", html, text)
            self.assertNotIn("<li>", html, text)
            self.assertNotIn("<pre>", html, text)
            self.assertIn(text.strip()[0] if text.strip()[0] != ">" else "&gt;", html)

    def test_inline_markup(self):
        self.assertEqual(render_inline("Fix **printer** config"),
                         "Fix <strong>printer</strong> config")
        self.assertEqual(render_inline("a\nb"), "a b")
        self.assertEqual(render_inline("see https://x.org"), f"see {a('https://x.org')}")
        self.assertEqual(render_inline(""), "")
        self.assertNotIn("href", render_inline("[x](javascript:alert(1))"))


if __name__ == "__main__":
    unittest.main()
