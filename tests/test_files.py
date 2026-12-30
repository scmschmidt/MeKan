"""Tests for files.py: atomic writes, normalising, IDs."""

import os
import stat
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import files

MTIME = "2026-12-01T08:00:00.000000Z"


def norm(raw, in_area=False):
    return files.normalize_card(raw, "0123abcd", MTIME, in_area)


class TempDirTest(unittest.TestCase):
    def setUp(self):
        self.old_umask = os.umask(0o077)  # like main()
        self.addCleanup(os.umask, self.old_umask)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)


class WriteTest(TempDirTest):
    def test_atomic_write_leaves_no_temp_file(self):
        path = self.dir / "a.yaml"
        files.write_yaml(path, {"x": 1})
        self.assertEqual([p.name for p in self.dir.iterdir()], ["a.yaml"])
        self.assertEqual(files.read_yaml(path), {"x": 1})

    def test_failing_dump_keeps_old_file(self):
        path = self.dir / "a.yaml"
        files.write_yaml(path, {"x": 1})
        with (mock.patch("yaml.dump", side_effect=RuntimeError("boom")),
              self.assertRaises(RuntimeError)):
            files.write_yaml(path, {"x": 2})
        self.assertEqual(files.read_yaml(path), {"x": 1})
        self.assertEqual([p.name for p in self.dir.iterdir()], ["a.yaml"])

    def test_modes(self):
        sub = self.dir / "cards"
        sub.mkdir()
        files.write_yaml(sub / "a.yaml", {"x": 1})
        self.assertEqual(stat.S_IMODE((sub / "a.yaml").stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(sub.stat().st_mode), 0o700)

    def test_round_trip_quotes_dates_and_keeps_long_title(self):
        card, _ = norm({"title": "x" * 500, "due": "2027-01-15",
                        "created": "2026-12-29T14:03:11.250000Z"}, in_area=True)
        path = self.dir / "0123abcd.yaml"
        files.write_yaml(path, card)
        text = path.read_text()
        self.assertIn("due: '2027-01-15'", text)
        self.assertIn("created: '2026-12-29T14:03:11.250000Z'", text)
        self.assertIn("moved_on: '2026-12-01T08:00:00.000000Z'", text)
        self.assertIn("title: " + "x" * 500 + "\n", text)
        again, fixes = files.normalize_card(files.read_yaml(path), "0123abcd",
                                            MTIME, True)
        self.assertEqual(again, card)
        self.assertEqual(fixes, [])

    def test_multi_line_block_style(self):
        path = self.dir / "a.yaml"
        files.write_yaml(path, {"description": "line one\nline two"})
        self.assertIn("description: |-\n  line one\n  line two", path.read_text())

    def test_read_errors(self):
        path = self.dir / "a.yaml"
        path.write_bytes(b"title: \xff\xfe\n")
        with self.assertRaises(files.yaml.YAMLError):
            files.read_yaml(path)
        path.write_bytes(b"")
        self.assertIsNone(files.read_yaml(path))

    def test_delete_and_broken(self):
        path = self.dir / "a.yaml"
        files.write_yaml(path, {})
        files.delete(path)
        files.delete(path)  # a missing file is not an error
        for _ in range(2):
            path.write_text("x")
            moved = files.move_to_broken(path, self.dir)
        self.assertEqual(moved.name, "a.yaml.1")
        self.assertTrue((self.dir / "broken" / "a.yaml").exists())

    def test_remove_temp_files(self):
        (self.dir / "cards").mkdir()
        tmp = self.dir / "cards" / ".x.yaml.abc.tmp"
        tmp.write_text("x")
        self.assertEqual(files.remove_temp_files(self.dir), [tmp])
        self.assertFalse(tmp.exists())


class IdTest(TempDirTest):
    def test_valid_id(self):
        self.assertTrue(files.valid_id("0123abcd"))
        for bad in ("../x", "0123ABCD", "0123abc", "default", 12345678, None):
            self.assertFalse(files.valid_id(bad), bad)
        self.assertTrue(files.valid_id("default", allow_default=True))

    def test_list_ids(self):
        for name in ("0123abcd.yaml", "notes.txt", "0123ABCD.yaml", ".x.tmp"):
            (self.dir / name).write_text("x")
        self.assertEqual(files.list_ids(self.dir), {"0123abcd"})


class NormalizeCardTest(unittest.TestCase):
    def test_lossy_texts(self):
        card, fixes = norm({"title": True, "description": 10, "created": MTIME})
        self.assertEqual(card["title"], "True")
        self.assertEqual(card["description"], "10")
        self.assertEqual(len(fixes), 2)

    def test_yaml_guesses(self):
        raw = files.yaml.load("title: yes\ndescription: 012\n", files.Loader)
        card, _ = norm(raw)
        self.assertEqual((card["title"], card["description"]), ("True", "10"))

    def test_none_texts(self):
        card, fixes = norm({"title": None, "description": None, "created": MTIME})
        self.assertEqual((card["title"], card["description"]), ("", ""))
        self.assertEqual(fixes, [])

    def test_dates(self):
        tz = timezone(timedelta(hours=2))
        cases = [
            (date(2027, 1, 15), "2027-01-15"),
            (datetime(2027, 1, 15, 10, 0), "2027-01-15"),
            (datetime(2027, 1, 15, 23, 0, tzinfo=tz), "2027-01-15"),
            ("2027-01-15 10:00", "2027-01-15"),
            ("2027-01-15", "2027-01-15"),
            ("2027-02-30", None),
            ("tomorrow", None),
            (5, None),
        ]
        for value, expected in cases:
            card, _ = norm({"due": value, "end": value})
            self.assertEqual(card["due"], expected, value)
            self.assertEqual(card["end"], expected, value)

    def test_time_stamps(self):
        card, fixes = norm({"created": datetime(2026, 12, 29, 14, 3, 11, 250000)})
        self.assertEqual(card["created"], "2026-12-29T14:03:11.250000Z")
        self.assertEqual(fixes, [])
        tz = timezone(timedelta(hours=1))
        card, _ = norm({"created": datetime(2026, 12, 29, 15, 0, tzinfo=tz)})
        self.assertEqual(card["created"], "2026-12-29T14:00:00.000000Z")
        card, fixes = norm({"created": "2026-12-29"})
        self.assertEqual(card["created"], MTIME)
        self.assertEqual(len(fixes), 1)
        card, _ = norm({})
        self.assertEqual(card["created"], MTIME)

    def test_moved_on(self):
        for value in (None, "2026-12-29", "garbage"):
            card, fixes = norm({"created": MTIME, "moved_on": value}, in_area=True)
            self.assertEqual(card["moved_on"], MTIME, value)
            self.assertEqual(len(fixes), 1)
        card, _ = norm({"created": MTIME}, in_area=True)
        self.assertEqual(card["moved_on"], MTIME)
        card, fixes = norm({"created": MTIME, "moved_on": "2026-12-29T10:00:00Z"})
        self.assertIsNone(card["moved_on"])
        self.assertEqual(len(fixes), 1)

    def test_fields(self):
        raw = {"fields": [
            {"type": "text", "name": None, "text": 5},
            {"type": "text", "name": "Notes"},
            {"type": "text", "name": "Notes"},
            {"name": "No type"},
            {"type": "checklist", "name": "Tasks", "items": "x"},
            {"type": "checklist", "name": "List", "items": [
                {"text": "a", "done": "yes"}, {"text": None, "done": True}]},
        ]}
        card, fixes = norm(raw)
        fields = card["fields"]
        self.assertEqual([f["name"] for f in fields],
                         ["Field", "Notes", "Notes (2)", "Tasks", "List"])
        self.assertEqual(fields[0]["text"], "5")
        self.assertEqual(fields[1]["text"], "")
        self.assertEqual(fields[3]["items"], [])
        self.assertEqual(fields[4]["items"], [{"text": "a", "done": False},
                                              {"text": "", "done": True}])
        self.assertGreaterEqual(len(fixes), 6)

    def test_key_order_and_unknown_keys(self):
        card, _ = norm({"zzz": 1, "title": "t", "id": "ffffffff"})
        self.assertEqual(list(card), list(files.CARD_KEYS) + ["zzz"])
        self.assertEqual(card["id"], "0123abcd")  # the file name decides

    def test_category(self):
        self.assertEqual(norm({"category": "7c21e0aa"})[0]["category"], "7c21e0aa")
        self.assertEqual(norm({})[0]["category"], "default")
        self.assertEqual(norm({"category": "../x"})[0]["category"], "default")


class NormalizeConfigTest(unittest.TestCase):
    def test_defaults_and_fixes(self):
        config, fixes = files.normalize_config({
            "title": None, "date_format": "x",
            "categories": [{"id": "7c21e0aa", "name": "A", "color": "red"},
                           {"id": "7c21e0aa", "name": "B", "color": "#000000"}],
            "template": [{"type": "text", "name": "Notes"}, {"type": "x"}]})
        self.assertEqual(config["title"], "MeKan")
        self.assertEqual(config["date_format"], "YYYY-MM-DD")
        ids = [c["id"] for c in config["categories"]]
        self.assertEqual(ids[:2], ["default", "7c21e0aa"])
        self.assertTrue(files.valid_id(ids[2]))
        self.assertEqual(config["categories"][1]["color"], "#ffffff")
        self.assertEqual(config["template"], [{"type": "text", "name": "Notes"}])
        self.assertGreaterEqual(len(fixes), 5)

    def test_structure_errors(self):
        for raw in (None, [], {"schema": 2}, {"categories": "x"}):
            with self.assertRaises(ValueError):
                files.normalize_config(raw)


class NormalizeColumnsTest(unittest.TestCase):
    def test_fixes(self):
        columns, fixes = files.normalize_columns({"columns": [
            {"id": "1b3f9e20", "name": "To Do", "color": "#dfe3e6",
             "cards": ["3f9a0c1e", 12345678, "bad"]},
            {"id": "x", "name": None, "color": None}]})
        first, second = columns["columns"]
        self.assertEqual(first["cards"], ["3f9a0c1e", "12345678"])
        self.assertTrue(files.valid_id(second["id"]))
        self.assertEqual((second["name"], second["color"]), ("Column", "#dfe3e6"))
        self.assertEqual(second["cards"], [])
        self.assertEqual(len(fixes), 4)

    def test_structure_errors(self):
        for raw in ({}, {"columns": "x"}, {"columns": [1]}, {"schema": 3, "columns": []}):
            with self.assertRaises(ValueError):
                files.normalize_columns(raw)


if __name__ == "__main__":
    unittest.main()
