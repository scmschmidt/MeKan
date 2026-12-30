"""Tests for store.py on a temporary working directory."""

import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import files
import store
from store import NotFound, RuleError, StaleError, StartupError, Store, StoreFailed

PROJECT_ROOT = Path(__file__).resolve().parent.parent
STAMP_RE = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}Z")


class StoreTestCase(unittest.TestCase):
    """A fresh working directory opened as a first start (three columns)."""

    def setUp(self):
        old_umask = os.umask(0o077)
        self.addCleanup(os.umask, old_umask)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name) / "board"
        self.dir.mkdir()
        self.store = Store.open(self.dir)

    @property
    def v(self):
        return self.store.version

    def col(self, n):
        return self.store.columns[n]["id"]

    def new_card(self, n=0, title="card"):
        """Create a card in column n and give it a title; returns its ID."""
        _, result = self.store.create_card(self.v, self.col(n))
        card = result["card"]
        card["title"] = title
        self.store.update_card(self.v, card)
        return card["id"]

    def parked_card(self, area="archive", title="card"):
        card_id = self.new_card(title=title)
        self.store.park_card(self.v, card_id, area)
        return card_id

    def body(self, card_id, **changes):
        card = dict(self.store.cards[card_id], **changes)
        return card

    def reopen(self):
        self.store = Store.open(self.dir)
        return self.store

    def disk_files(self):
        return sorted(str(p.relative_to(self.dir)) for p in self.dir.rglob("*.yaml"))


def place_of(s, card_id):
    """("board", column index) or (area, None) or None; checks it is there once."""
    places = []
    for i, col in enumerate(s.columns):
        places += [("board", i)] * col["cards"].count(card_id)
    for name, area in s.areas.items():
        if card_id in area.ids:
            places.append((name, None))
    assert len(places) <= 1, places
    if places and places[0][0] == "board":
        assert card_id in s.cards
    else:
        assert card_id not in s.cards
    return places[0] if places else None


class FirstStartTest(StoreTestCase):
    def test_defaults(self):
        self.assertEqual([c["name"] for c in self.store.columns], ["To Do", "Doing", "Done"])
        self.assertEqual(self.store.config["title"], "board")
        self.assertTrue(re.fullmatch(r"[0-9a-f]{8}-0", self.v))
        for name in ("cards", "archive", "attic", "backlog", "broken"):
            self.assertTrue((self.dir / name).is_dir())
        self.assertEqual(self.store.repairs, [])
        self.assertEqual(self.reopen().repairs, [])


class ChangeTest(StoreTestCase):
    def test_create_and_update(self):
        self.store.update_config(self.v, dict(
            self.store.config, template=[{"type": "text", "name": "Notes"},
                                         {"type": "checklist", "name": "Tasks"}]))
        version, result = self.store.create_card(self.v, self.col(1))
        self.assertEqual(version, self.v)
        card = result["card"]
        self.assertEqual([f["name"] for f in card["fields"]], ["Notes", "Tasks"])
        self.assertTrue(STAMP_RE.fullmatch(card["created"]))
        card.update(title="T", due="2027-01-15", category="7c21e0aa",
                    fields=[{"type": "checklist", "name": "Tasks",
                             "items": [{"text": "a", "done": True}]}])
        _, result = self.store.update_card(self.v, card)
        self.assertEqual(result["card"]["title"], "T")
        on_disk = files.read_yaml(self.dir / "cards" / f"{card['id']}.yaml")
        self.assertEqual(list(on_disk), list(files.CARD_KEYS))
        self.assertEqual(on_disk["fields"][0]["items"], [{"text": "a", "done": True}])
        self.assertEqual(self.reopen().cards[card["id"]], result["card"])

    def test_update_rules(self):
        card_id = self.new_card()
        bad = [
            {k: v for k, v in self.body(card_id).items() if k != "due"},
            self.body(card_id, due="2027-02-30"),
            self.body(card_id, due="15.01.2027"),
            self.body(card_id, category="../x"),
            self.body(card_id, title=5),
            self.body(card_id, title="x" * 1001),
            self.body(card_id, fields=[{"type": "date", "name": "x"}]),
            self.body(card_id, fields=[{"type": "checklist", "name": "L",
                                        "items": [{"text": "a", "done": "yes"}]}]),
            self.body(card_id, fields=[{"type": "text", "name": "A", "text": ""},
                                       {"type": "text", "name": "A", "text": ""}]),
            self.body(card_id, fields=[{"type": "text", "name": "x" * 101, "text": ""}]),
        ]
        for body in bad:
            version = self.v
            with self.assertRaises(RuleError, msg=body):
                self.store.update_card(self.v, body)
            self.assertEqual(self.v, version)
        with self.assertRaises(NotFound):
            self.store.update_card(self.v, self.body(card_id, id="00000000"))
        with self.assertRaises(RuleError):
            self.store.update_card(self.v, self.body(card_id, id="../x"))

    def test_unchanged_over_limit_value_is_accepted(self):
        card_id = self.new_card()
        path = self.dir / "cards" / f"{card_id}.yaml"
        raw = files.read_yaml(path)
        raw["title"] = "x" * 2000
        files.write_yaml(path, raw)
        self.reopen()
        self.store.update_card(self.v, self.body(card_id, description="new"))
        with self.assertRaises(RuleError):
            self.store.update_card(self.v, self.body(card_id, title="y" * 2000))

    def test_unknown_keys_kept_and_parked_card_not_editable(self):
        card_id = self.new_card()
        path = self.dir / "cards" / f"{card_id}.yaml"
        files.write_yaml(path, dict(files.read_yaml(path), extra="kept"))
        self.reopen()
        self.store.update_card(self.v, self.body(card_id, title="new"))
        self.assertEqual(list(files.read_yaml(path))[-1], "extra")
        body = self.body(card_id)
        self.store.park_card(self.v, card_id, "attic")
        with self.assertRaises(RuleError):
            self.store.update_card(self.v, body)

    def test_move_card(self):
        a, b, c = (self.new_card(title=t) for t in "abc")
        # Index is the position after the card was taken out: a to the end.
        self.store.move_card(self.v, a, self.col(0), 2)
        self.assertEqual(self.store.columns[0]["cards"], [b, c, a])
        self.store.move_card(self.v, a, self.col(1), 99)
        self.assertEqual(self.store.columns[1]["cards"], [a])
        for index in (-1, True, "1"):
            with self.assertRaises(RuleError):
                self.store.move_card(self.v, a, self.col(0), index)
        self.store.park_card(self.v, b, "archive")
        with self.assertRaises(RuleError):
            self.store.move_card(self.v, b, self.col(0), 0)
        with self.assertRaises(NotFound):
            self.store.move_card(self.v, a, "00000000", 0)

    def test_park_move_restore_delete(self):
        card_id = self.new_card()
        self.store.park_card(self.v, card_id, "backlog")
        self.assertEqual(place_of(self.store, card_id), ("backlog", None))
        self.assertEqual(self.disk_files(), [f"backlog/{card_id}.yaml",
                                             "columns.yaml", "config.yaml"])
        with self.assertRaises(RuleError):
            self.store.park_card(self.v, card_id, "backlog")
        with self.assertRaises(RuleError):
            self.store.park_card(self.v, card_id, "trash")
        self.store.park_card(self.v, card_id, "attic")
        self.assertEqual(place_of(self.store, card_id), ("attic", None))
        card, place = self.store.card(card_id)
        self.assertEqual(place, "attic")
        self.assertTrue(STAMP_RE.fullmatch(card["moved_on"]))
        _, result = self.store.restore_card(self.v, card_id, self.col(2))
        self.assertEqual(result["column_id"], self.col(2))
        self.assertIsNone(result["card"]["moved_on"])
        self.assertEqual(place_of(self.store, card_id), ("board", 2))
        with self.assertRaises(RuleError):
            self.store.restore_card(self.v, card_id, self.col(0))
        self.store.delete_card(self.v, card_id)
        self.assertIsNone(place_of(self.store, card_id))
        parked = self.parked_card()
        self.store.delete_card(self.v, parked)
        self.assertEqual(self.disk_files(), ["columns.yaml", "config.yaml"])

    def test_columns(self):
        _, result = self.store.create_column(self.v, "  New  ", "#123456")
        new = result["column"]["id"]
        self.assertEqual(self.store.columns[-1]["name"], "New")
        for name, color in (("", "#123456"), ("x" * 101, "#123456"), ("a", "red")):
            with self.assertRaises(RuleError):
                self.store.create_column(self.v, name, color)
        self.store.update_column(self.v, new, "Renamed", "#abcdef")
        self.store.move_column(self.v, new, 0)
        self.assertEqual(self.store.columns[0]["name"], "Renamed")
        self.new_card(0)
        with self.assertRaisesRegex(RuleError, "still has 1 cards"):
            self.store.delete_column(self.v, new)
        for col in self.store.columns[1:]:
            self.store.delete_column(self.v, col["id"])
        self.store.delete_card(self.v, self.store.columns[0]["cards"][0])
        with self.assertRaisesRegex(RuleError, "last column"):
            self.store.delete_column(self.v, self.store.columns[0]["id"])

    def test_config(self):
        config = dict(self.store.config, title="Mine", date_format="DD.MM.YYYY")
        config["categories"] = config["categories"] + [{"name": "Urgent", "color": "#f4a3a3"}]
        _, result = self.store.update_config(self.v, config)
        new_id = result["config"]["categories"][1]["id"]
        self.assertTrue(files.valid_id(new_id))
        bad = [
            dict(config, title=""),
            dict(config, date_format="YYYY"),
            dict(config, categories=[{"id": "default", "name": "x", "color": "#ffffff"}]),
            dict(config, categories=[{"name": "A", "color": "#ffffff"}]),
            dict(config, categories=config["categories"] + [{"name": "URGENT",
                                                             "color": "#000000"}]),
            dict(config, categories=config["categories"][:1] + [{"name": "A",
                                                                 "color": "red"}]),
            dict(config, template=[{"type": "date", "name": "x"}]),
            dict(config, template=[{"type": "text", "name": "a"},
                                   {"type": "text", "name": "A"}]),
        ]
        for body in bad:
            with self.assertRaises(RuleError, msg=body):
                self.store.update_config(self.v, body)

    def test_stale_version(self):
        card_id = self.new_card()
        before = self.disk_files(), self.v
        for version in ("old-1", None, 5, self.v + "x"):
            with self.assertRaises(StaleError) as ctx:
                self.store.move_card(version, card_id, self.col(1), 0)
            self.assertEqual(ctx.exception.current_version, self.v)
        self.assertEqual((self.disk_files(), self.v), before)


class WriteFailureTest(StoreTestCase):
    def test_failure_locks_store(self):
        card_id = self.new_card()
        columns, version = self.store.columns, self.v
        with (mock.patch("files.write_yaml", side_effect=OSError("disk full")),
              self.assertRaises(OSError)):
            self.store.move_card(self.v, card_id, self.col(1), 0)
        self.assertTrue(self.store.failed)
        self.assertEqual((self.store.columns, self.v), (columns, version))
        with mock.patch("files.write_yaml") as write, mock.patch("files.delete") as delete:
            with self.assertRaises(StoreFailed):
                self.store.delete_card(self.v, card_id)
            write.assert_not_called()
            delete.assert_not_called()
        self.assertIn(card_id, self.store.board_page()[2])


class CrashTest(StoreTestCase):
    """Stop after file step n of every operation, then restart (R3-R7 repair)."""

    def run_crash(self, operation, step):
        calls = {"n": 0}
        real_write, real_delete = files.write_yaml, files.delete

        def counted(real):
            def wrapper(*args):
                real(*args)
                calls["n"] += 1
                if calls["n"] == step:
                    raise SystemExit("simulated stop")
            return wrapper

        with (mock.patch("files.write_yaml", counted(real_write)),
              mock.patch("files.delete", counted(real_delete))):
            try:
                operation()
            except SystemExit:
                pass
            else:
                self.fail(f"operation finished before step {step}")
        return self.reopen()

    def test_every_step(self):
        # (name, setup returning (card_id, operation), expected place per step)
        def create():
            return None, lambda: self.store.create_card(self.v, self.col(0))

        def edit():
            card_id = self.new_card(title="old")
            return card_id, lambda: self.store.update_card(
                self.v, self.body(card_id, title="new"))

        def move():
            card_id = self.new_card()
            return card_id, lambda: self.store.move_card(self.v, card_id, self.col(1), 0)

        def delete():
            card_id = self.new_card()
            return card_id, lambda: self.store.delete_card(self.v, card_id)

        def park():
            card_id = self.new_card()
            return card_id, lambda: self.store.park_card(self.v, card_id, "attic")

        def area_move():
            card_id = self.parked_card("backlog")
            self.reopen()
            return card_id, lambda: self.store.park_card(self.v, card_id, "attic")

        def restore():
            card_id = self.parked_card("archive")
            return card_id, lambda: self.store.restore_card(self.v, card_id, self.col(2))

        board0, board1, board2 = ("board", 0), ("board", 1), ("board", 2)
        attic, archive = ("attic", None), ("archive", None)
        cases = [
            ("create", create, [board0, board0]),
            ("edit", edit, [board0]),
            ("move", move, [board1]),
            ("delete", delete, [None]),
            ("park", park, [board0, attic, attic]),
            ("area move", area_move, [attic, attic]),
            ("restore", restore, [archive, board2, board2]),
        ]
        for name, setup, expected in cases:
            for step, place in enumerate(expected, 1):
                with self.subTest(operation=name, step=step):
                    self.setUp()
                    card_id, operation = setup()
                    known = set(self.store.cards)
                    s = self.run_crash(operation, step)
                    if card_id is None:  # create: the one new card
                        (card_id,) = set(s.cards) - known
                    self.assertEqual(place_of(s, card_id), place)
                    if name == "edit":
                        self.assertEqual(s.cards[card_id]["title"], "new")
                    self.assertEqual(self.reopen().repairs, [])  # repaired for good

    def test_hard_kill_in_subprocess(self):
        card_id = self.new_card()
        version = self.v
        script = f"""
import os, sys
sys.path.insert(0, {str(PROJECT_ROOT)!r})
import files, store
s = store.Store.open({str(self.dir)!r})
s._token, s._counter = {version.split('-')[0]!r}, {int(version.split('-')[1])}
calls = []
real = files.write_yaml
def write(*args):
    real(*args)
    calls.append(1)
    if len(calls) == 2:
        os._exit(9)
files.write_yaml = write
s.park_card({version!r}, {card_id!r}, "archive")
"""
        proc = subprocess.run([sys.executable, "-c", script], check=False)
        self.assertEqual(proc.returncode, 9)
        s = self.reopen()
        self.assertEqual(place_of(s, card_id), ("archive", None))
        self.assertFalse((self.dir / "cards" / f"{card_id}.yaml").exists())


class RepairTest(StoreTestCase):
    def write_card(self, directory, card_id, **values):
        card = {"id": card_id, "title": "t", "created": "2026-12-01T00:00:00.000000Z"}
        card.update(values)
        files.write_yaml(self.dir / directory / f"{card_id}.yaml", card)

    def set_columns(self, *card_lists):
        columns = files.read_yaml(self.dir / "columns.yaml")
        for col, cards in zip(columns["columns"], card_lists, strict=False):
            col["cards"] = list(cards)
        files.write_yaml(self.dir / "columns.yaml", columns)

    def test_r1_temp_files(self):
        (self.dir / "cards" / ".x.yaml.1.tmp").write_text("x")
        self.assertIn("R1", self.reopen().repairs[0])
        self.assertFalse((self.dir / "cards" / ".x.yaml.1.tmp").exists())

    def test_r2_no_columns(self):
        files.write_yaml(self.dir / "columns.yaml", {"schema": 1, "columns": []})
        s = self.reopen()
        self.assertEqual([c["name"] for c in s.columns], ["Recovered"])

    def test_r3_active_and_parked(self):
        self.write_card("cards", "aaaaaaaa")
        self.write_card("archive", "aaaaaaaa", moved_on="2026-12-02T00:00:00Z")
        self.write_card("cards", "bbbbbbbb")
        self.write_card("attic", "bbbbbbbb", moved_on="2026-12-02T00:00:00Z")
        self.set_columns(["aaaaaaaa"])
        s = self.reopen()
        self.assertEqual(place_of(s, "aaaaaaaa"), ("board", 0))
        self.assertEqual(place_of(s, "bbbbbbbb"), ("attic", None))
        self.assertEqual(self.disk_files(), ["attic/bbbbbbbb.yaml", "cards/aaaaaaaa.yaml",
                                             "columns.yaml", "config.yaml"])

    def test_r4_two_areas(self):
        self.write_card("archive", "aaaaaaaa", moved_on="2026-12-02T00:00:00Z")
        self.write_card("backlog", "aaaaaaaa", moved_on="2026-12-03T00:00:00Z")
        self.write_card("archive", "bbbbbbbb", moved_on="2026-12-02T00:00:00Z")
        self.write_card("attic", "bbbbbbbb", moved_on="2026-12-02T00:00:00Z")
        s = self.reopen()
        self.assertEqual(place_of(s, "aaaaaaaa"), ("backlog", None))
        self.assertEqual(place_of(s, "bbbbbbbb"), ("archive", None))  # tie: Archive first

    def test_r5_r6_r7(self):
        self.write_card("cards", "aaaaaaaa")
        self.write_card("cards", "cccccccc")
        self.set_columns(["aaaaaaaa", "dddddddd"], ["aaaaaaaa"])
        s = self.reopen()
        self.assertEqual(s.columns[0]["cards"], ["aaaaaaaa", "cccccccc"])
        self.assertEqual(s.columns[1]["cards"], [])
        rules = [r.split(":")[0] for r in s.repairs]
        self.assertEqual(rules, ["R5", "R6", "R7"])
        self.assertEqual(self.reopen().repairs, [])

    def test_corrupt_card_goes_to_broken(self):
        (self.dir / "cards" / "aaaaaaaa.yaml").write_text("title: [unclosed\n")
        (self.dir / "cards" / "bbbbbbbb.yaml").write_text("- a list\n")
        s = self.reopen()
        self.assertEqual(s.broken_count, 2)
        self.assertEqual(sorted(p.name for p in (self.dir / "broken").iterdir()),
                         ["aaaaaaaa.yaml", "bbbbbbbb.yaml"])

    def test_startup_errors(self):
        (self.dir / "columns.yaml").write_text("schema: 1\ncolumns: [\n  - {id: x\n")
        with self.assertRaisesRegex(StartupError, r"columns\.yaml line \d+"):
            self.reopen()
        (self.dir / "columns.yaml").write_text("schema: 2\ncolumns: []\n")
        with self.assertRaisesRegex(StartupError, "schema"):
            self.reopen()
        (self.dir / "columns.yaml").unlink()
        self.write_card("archive", "aaaaaaaa")
        with self.assertRaisesRegex(StartupError, "columns.yaml is missing"):
            self.reopen()

    def test_config_fix_is_written_back(self):
        files.write_yaml(self.dir / "config.yaml", {"schema": 1, "title": "x",
                                                     "date_format": "YYYY-MM-DD"})
        s = self.reopen()
        self.assertEqual([c["id"] for c in s.config["categories"]], ["default"])
        self.assertEqual(self.reopen().repairs, [])


class LazyLoadTest(StoreTestCase):
    def test_lazy_load(self):
        parked = [self.parked_card(area, title=f"toner {area}") for area in store.AREAS]
        (self.dir / "archive" / "eeeeeeee.yaml").write_text("title: [bad\n")
        s = self.reopen()
        self.assertEqual(s.area_counts(), {"archive": 2, "attic": 1, "backlog": 1})
        self.assertFalse(any(a.loaded for a in s.areas.values()))

        # These changes need no load.
        board_card = self.new_card()
        s.park_card(self.v, board_card, "attic")
        s.park_card(self.v, parked[1], "backlog")
        s.delete_card(self.v, parked[2])
        self.assertFalse(any(a.loaded for a in s.areas.values()))
        self.assertEqual(s.broken_count, 0)

        _, cards, _ = s.area_page("archive", 0)
        self.assertTrue(all(a.loaded for a in s.areas.values()))
        self.assertEqual([c["id"] for c in cards], [parked[0]])
        self.assertEqual(s.broken_count, 1)
        self.assertEqual(s.area_counts(), {"archive": 1, "attic": 1, "backlog": 1})

    def test_area_move_of_corrupt_file(self):
        (self.dir / "archive" / "eeeeeeee.yaml").write_text("title: [bad\n")
        s = self.reopen()
        with self.assertRaisesRegex(RuleError, "damaged"):
            s.park_card(self.v, "eeeeeeee", "attic")
        self.assertEqual(s.broken_count, 1)
        self.assertTrue((self.dir / "broken" / "eeeeeeee.yaml").exists())
        self.assertEqual(s.area_counts()["archive"], 0)


class ReadTest(StoreTestCase):
    def test_paging_sorting_and_search(self):
        ids = [self.parked_card(area, title=f"toner {i}")
               for i, area in enumerate(["archive"] * 3 + ["attic", "backlog"])]
        self.new_card(title="toner on the board")
        _, cards, has_more = self.store.area_page("archive", 0, limit=2)
        self.assertEqual([c["id"] for c in cards], [ids[2], ids[1]])  # newest first
        self.assertTrue(has_more)
        _, cards, has_more = self.store.area_page("archive", 2, limit=2)
        self.assertEqual([c["id"] for c in cards], [ids[0]])
        self.assertFalse(has_more)
        with self.assertRaises(RuleError):
            self.store.area_page("trash", 0)
        _, rows, _ = self.store.search_areas("  TONER ", 0)
        self.assertEqual([(c["id"], a) for c, a in rows],
                         [(ids[4], "backlog"), (ids[3], "attic"),
                          (ids[2], "archive"), (ids[1], "archive"), (ids[0], "archive")])
        self.assertEqual(self.store.search_areas("   ", 0)[1], [])
        _, _, _, _, counts, version = self.store.archive_page("attic", 0)
        self.assertEqual(counts, {"archive": 3, "attic": 1, "backlog": 1})
        self.assertEqual(version, self.v)

    def test_search_text_and_usage(self):
        config = dict(self.store.config, date_format="DD.MM.YYYY")
        config["categories"] = config["categories"] + [{"name": "Urgent", "color": "#f4a3a3"}]
        _, result = self.store.update_config(self.v, config)
        config = result["config"]
        urgent = config["categories"][1]["id"]
        card_id = self.new_card(title="Title")
        card = self.body(card_id, description="Desc", category=urgent, due="2027-01-15",
                         fields=[{"type": "text", "name": "Notes", "text": "Note text"},
                                 {"type": "checklist", "name": "Tasks",
                                  "items": [{"text": "Order toner", "done": False}]}])
        _, result = self.store.update_card(self.v, card)
        text = store.search_text(result["card"], config)
        for part in ("title", "desc", "notes", "note text", "tasks", "order toner",
                     "urgent", "15.01.2027"):
            self.assertIn(part, text)
        self.assertIn("default", store.search_text(dict(result["card"],
                                                        category="00000000"), config))
        self.parked_card()
        _, usage, _ = self.store.config_page()
        self.assertEqual(usage, {"default": 1, urgent: 1})

    def test_format_date(self):
        self.assertEqual(store.format_date("2027-01-15", "MM/DD/YYYY"), "01/15/2027")
        self.assertEqual(store.format_date("2027-01-15", "YYYY-MM-DD"), "2027-01-15")
        self.assertEqual(store.format_date(None, "DD.MM.YYYY"), "")


if __name__ == "__main__":
    unittest.main()
