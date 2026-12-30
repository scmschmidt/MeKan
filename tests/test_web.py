"""Tests for web.py with the Flask test client."""

import logging
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import store
import web
from tests import helpers

HEADERS = {"X-MeKan": "1"}


class WebTestCase(unittest.TestCase):
    bind = "127.0.0.1"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name) / "board"
        self.dir.mkdir()
        self.open_store()

    def open_store(self):
        self.store = store.Store.open(self.dir)
        self.app = web.create_app(self.store, self.bind)
        self.client = self.app.test_client()

    def post(self, path, data=None, host="localhost", headers=HEADERS, **kwargs):
        body = {"version": self.store.version}
        body.update(data or {})
        return self.client.post(path, json=body, headers=dict(headers, Host=host), **kwargs)

    def col(self, n=0):
        return self.store.columns[n]["id"]

    def new_card(self, title="card"):
        reply = self.post("/api/card/create", {"column_id": self.col()}).get_json()
        card = dict(reply["card"], title=title)
        self.post("/api/card/update", card)
        return card["id"]


class RequestCheckTest(WebTestCase):
    def test_post_needs_header_and_json_object(self):
        self.assertEqual(self.post("/api/card/create", headers={}).status_code, 403)
        reply = self.client.post("/api/card/create", data="x",
                                 headers=dict(HEADERS, Host="localhost"),
                                 content_type="text/plain")
        self.assertEqual(reply.status_code, 403)
        reply = self.client.post("/api/card/create", json=[1], headers=HEADERS)
        self.assertEqual(reply.status_code, 400)

    def test_wrong_host(self):
        for headers in (HEADERS, {}):
            reply = self.post("/api/card/create", host="evil.example", headers=headers)
            self.assertEqual(reply.status_code, 400)
        self.assertEqual(self.client.get("/", headers={"Host": "evil.example"}).status_code, 400)

    def test_error_mapping_without_tracebacks(self):
        with self.assertNoLogs("mekan", level=logging.ERROR):
            self.assertEqual(self.client.get("/nothing").status_code, 404)
            self.assertEqual(self.client.get("/api/column/move").status_code, 405)
            reply = self.client.post("/api/card/create", data="{bad",
                                     content_type="application/json", headers=HEADERS)
            self.assertEqual(reply.status_code, 400)
            reply = self.client.post("/api/card/update", data="x" * 1_100_000,
                                     content_type="application/json", headers=HEADERS)
            self.assertEqual(reply.status_code, 413)
        self.assertIn("error", self.client.get("/api/card/0000000g").get_json())

    def test_csp_everywhere(self):
        for reply in (self.client.get("/"), self.client.get("/api/area/archive"),
                      self.client.get("/nothing"), self.client.get("/static/style.css")):
            self.assertIn("frame-ancestors 'none'", reply.headers["Content-Security-Policy"])
            reply.close()


class HostCheckTest(unittest.TestCase):
    def hosts(self, bind):
        return web.allowed_hosts(bind)

    def accepted(self, bind, header):
        allowed = self.hosts(bind)
        return allowed is None or web.host_of(header) in allowed

    def test_loopback(self):
        for bind in ("127.0.0.1", "::1", "localhost"):
            for header in ("127.0.0.1", "127.0.0.1:8085", "localhost", "localhost:1",
                           "[::1]", "[::1]:8085", "LOCALHOST.", "LocalHost.:8085"):
                self.assertTrue(self.accepted(bind, header), (bind, header))
            self.assertFalse(self.accepted(bind, "evil.example"))
            self.assertFalse(self.accepted(bind, "192.168.56.129:8085"))

    def test_single_address_and_wildcard(self):
        self.assertTrue(self.accepted("192.168.56.129", "192.168.56.129:8085"))
        self.assertTrue(self.accepted("192.168.56.129", "localhost"))
        self.assertFalse(self.accepted("192.168.56.129", "evil.example"))
        for bind in ("0.0.0.0", "::"):
            self.assertTrue(self.accepted(bind, "anything.example"))

    def test_app_with_ipv6_bind(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = web.create_app(store.Store.open(Path(tmp)), "::1").test_client()
            self.assertEqual(client.get("/", headers={"Host": "[::1]:8085"}).status_code, 200)


class ReplyTest(WebTestCase):
    def test_reply_keys(self):
        reply = self.post("/api/card/create", {"column_id": self.col()})
        self.assertEqual(set(reply.get_json()), {"version", "card", "card_html", "parts"})
        card = reply.get_json()["card"]
        card.update(title="**T**", description="see https://x.org",
                    fields=[{"type": "text", "name": "Notes", "text": "*n*"}])
        reply = self.post("/api/card/update", card).get_json()
        self.assertEqual(set(reply), {"version", "card", "card_html", "parts"})
        self.assertEqual(reply["parts"]["title"], "<strong>T</strong>")
        self.assertIn("<em>n</em>", reply["parts"]["fields"]["Notes"])
        self.assertIn('class="card"', reply["card_html"])
        card_id = card["id"]

        reply = self.client.get(f"/api/card/{card_id}").get_json()
        self.assertEqual(set(reply), {"card", "parts", "place"})
        self.assertEqual(reply["place"], "board")

        moves = [("/api/card/move", {"card_id": card_id, "column_id": self.col(1), "index": 0}),
                 ("/api/card/park", {"card_id": card_id, "area": "attic"})]
        for path, data in moves:
            self.assertEqual(set(self.post(path, data).get_json()), {"version"})
        reply = self.post("/api/card/restore", {"card_id": card_id, "column_id": self.col(2)})
        self.assertEqual(set(reply.get_json()), {"version", "card_html", "column_id"})
        self.assertEqual(set(self.post("/api/card/delete", {"card_id": card_id}).get_json()),
                         {"version"})

        reply = self.post("/api/column/create", {"name": "New", "color": "#123456"}).get_json()
        self.assertEqual(set(reply), {"version", "column_html"})
        new = self.store.columns[-1]["id"]
        reply = self.post("/api/column/update",
                          {"column_id": new, "name": "N", "color": "#654321"}).get_json()
        self.assertIn("N</span>", reply["column_html"])
        for path, data in (("/api/column/move", {"column_id": new, "index": 0}),
                           ("/api/column/delete", {"column_id": new})):
            self.assertEqual(set(self.post(path, data).get_json()), {"version"})

        config = dict(self.store.config)
        config["categories"] = config["categories"] + [{"name": "Urgent", "color": "#ff0000"}]
        reply = self.post("/api/config/update", config).get_json()
        self.assertEqual(set(reply), {"version", "config"})
        self.assertEqual(len(reply["config"]["categories"]), 2)

        for path in ("/api/area/attic", "/api/search?q=x"):
            self.assertEqual(set(self.client.get(path).get_json()), {"rows_html", "has_more"})

    def test_stale_rule_and_not_found(self):
        reply = self.post("/api/card/create", {"column_id": self.col(), "version": "old-0"})
        self.assertEqual(reply.status_code, 409)
        self.assertEqual(reply.get_json()["version"], self.store.version)
        self.assertIn("another tab", reply.get_json()["error"])
        # A malformed ID is checked before the version.
        reply = self.post("/api/card/create", {"column_id": "../x", "version": "old-0"})
        self.assertEqual(reply.status_code, 400)
        reply = self.post("/api/column/delete", {"column_id": "00000000"})
        self.assertEqual(reply.status_code, 404)
        reply = self.post("/api/card/move", {"card_id": "00000000", "column_id": self.col(),
                                             "index": True})
        self.assertEqual(reply.status_code, 400)
        for query in ("offset=-1", "offset=x"):
            self.assertEqual(self.client.get(f"/api/area/archive?{query}").status_code, 400)
        self.assertEqual(self.client.get("/api/area/trash").status_code, 400)
        self.assertEqual(self.client.get("/archive?area=trash").status_code, 400)
        self.assertEqual(self.client.get("/api/search?q=%20%20").get_json()["rows_html"], "")

    def test_write_failure(self):
        card_id = self.new_card()
        with (mock.patch("files.write_yaml", side_effect=OSError("disk full")),
              self.assertLogs("mekan", level=logging.ERROR)):
            reply = self.post("/api/card/move", {"card_id": card_id, "column_id": self.col(1),
                                                 "index": 0})
        self.assertEqual(reply.status_code, 500)
        self.assertIn("write problem", reply.get_json()["error"])
        reply = self.post("/api/card/delete", {"card_id": card_id})
        self.assertEqual(reply.status_code, 500)
        self.assertIn("MeKan has a write problem", self.client.get("/").get_data(as_text=True))


class PageTest(WebTestCase):
    def test_pages_render(self):
        card_id = self.new_card(title="Fix **printer**")
        page = self.client.get("/").get_data(as_text=True)
        self.assertIn(f'name="mekan-version" content="{self.store.version}"', page)
        self.assertIn("Fix <strong>printer</strong>", page)
        self.assertIn('id="dialog-data"', page)
        self.post("/api/card/park", {"card_id": card_id, "area": "backlog"})
        page = self.client.get("/archive?area=backlog").get_data(as_text=True)
        self.assertIn(f'data-id="{card_id}"', page)
        self.assertIn('data-read-only="true"', page)
        page = self.client.get("/config").get_data(as_text=True)
        self.assertIn('data-usage="1"', page)

    def test_broken_banner_after_lazy_load(self):
        (self.dir / "archive" / "eeeeeeee.yaml").write_text("title: [bad\n")
        self.open_store()
        self.assertNotIn("set aside", self.client.get("/").get_data(as_text=True))
        self.client.get("/api/area/archive")
        page = self.client.get("/").get_data(as_text=True)
        self.assertIn("1 files were set aside in broken/ since the start", page)


class TimingTest(unittest.TestCase):
    """A hint, not a limit: prints the times and fails only on a hang (> 10 s)."""

    def timed(self, client, path):
        client.get(path)  # warm-up (includes the lazy load)
        start = time.perf_counter()
        reply = client.get(path)
        elapsed = time.perf_counter() - start
        self.assertEqual(reply.status_code, 200)
        print(f"\n  timing hint: GET {path} took {elapsed * 1000:.0f} ms (target: under 100 ms)")
        self.assertLess(elapsed, 10, "hang check")

    def test_timing(self):
        with tempfile.TemporaryDirectory() as tmp:
            board = helpers.make_workdir(Path(tmp) / "board", board_cards=300)
            client = web.create_app(store.Store.open(board), "127.0.0.1").test_client()
            self.timed(client, "/")
            parked = helpers.make_workdir(Path(tmp) / "parked", parked_cards=5000)
            client = web.create_app(store.Store.open(parked), "127.0.0.1").test_client()
            self.timed(client, "/api/area/archive")
            self.timed(client, "/api/search?q=toner")


if __name__ == "__main__":
    unittest.main()
