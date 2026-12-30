"""Tests for wekan_import.py with a small hand-made export (tests/data/wekan_sample.json)."""

import contextlib
import io
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

import files
import store
import wekan_import

SAMPLE = Path(__file__).resolve().parent / "data" / "wekan_sample.json"


def local(stamp):
    return datetime.fromisoformat(stamp).astimezone().date().isoformat()


class ImportTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.target = Path(cls.tmp.name) / "board"
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cls.exit_code = wekan_import.main([str(SAMPLE), str(cls.target)])
        cls.output = out.getvalue()
        cls.store = store.Store.open(cls.target)
        cls.store.load_areas()
        cls.by_title = {c["title"]: c for c in cls.store.cards.values()}
        for area in cls.store.areas.values():
            cls.by_title.update({c["title"]: c for c in area.cards.values()})

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def place(self, title):
        card_id = self.by_title[title]["id"]
        return self.store._place(card_id)

    def test_clean_result(self):
        self.assertEqual(self.exit_code, 0, self.output)
        self.assertEqual(self.store.repairs, [])
        self.assertEqual(self.store.broken_count, 0)
        self.assertIn("Check passed", self.output)

    def test_columns(self):
        columns = self.store.columns
        self.assertEqual([c["name"] for c in columns], ["To Do"])  # archived list skipped
        self.assertEqual(columns[0]["color"], "#dfe3e6")  # list without a colour
        titles = [self.store.cards[i]["title"] for i in columns[0]["cards"]]
        # WeKan's sort decides, also for the cards moved here from other lists.
        self.assertEqual(titles, ["Active card in an archived list", "Plain card",
                                  "Blue card with **bold**", "Card with a missing list"])
        self.assertIn("its list is missing or archived", self.output)

    def test_config_and_categories(self):
        config = self.store.config
        self.assertEqual(config["title"], "WeKan import")
        colors = {c["name"]: c["color"] for c in config["categories"]}
        self.assertEqual(colors, {"default": "#ffffff", "blue": "#0079bf", "green": "#61bd4f",
                                  "teal": "#cccccc"})
        self.assertIn("unknown colour 'teal'", self.output)
        blue = self.by_title["Blue card with **bold**"]
        self.assertEqual(store.category_of(blue, config)["name"], "blue")
        self.assertEqual(self.by_title["Plain card"]["category"], "default")

    def test_dates_and_text(self):
        blue = self.by_title["Blue card with **bold**"]
        self.assertEqual(blue["due"], local("2027-01-15T11:00:00.000Z"))
        self.assertEqual(blue["description"], "Due card\nsecond line")
        self.assertEqual(blue["created"], "2026-03-01T09:30:00.123000Z")
        self.assertIsNone(blue["moved_on"])  # board cards have none
        self.assertEqual(self.by_title["Plain card"]["end"], local("2027-02-01T00:00:00.000Z"))
        self.assertEqual(self.by_title["In the Archive list"]["description"], "")

    def test_checklist_order(self):
        (tasks,) = self.by_title["Blue card with **bold**"]["fields"]
        self.assertEqual(tasks["name"], "Tasks")
        self.assertEqual(tasks["items"], [{"text": "First", "done": True},
                                          {"text": "Second", "done": False},
                                          {"text": "Third", "done": False}])

    def test_areas_and_moved_on(self):
        self.assertEqual(self.place("Archived by WeKan"), "archive")
        self.assertEqual(self.place("In the Archive list"), "archive")
        self.assertEqual(self.place("In the Attic list"), "attic")
        self.assertEqual(self.place("In the Backlog list"), "backlog")
        self.assertEqual(self.by_title["Archived by WeKan"]["moved_on"], "2026-10-05T08:00:00.000000Z")
        self.assertEqual(self.by_title["In the Archive list"]["moved_on"],
                         "2026-09-01T12:00:00.000000Z")
        self.assertEqual(self.by_title["In the Attic list"]["moved_on"], "2026-07-01T12:00:00.000000Z")
        backlog = self.by_title["In the Backlog list"]
        self.assertGreater(backlog["moved_on"], "2026-12-01")  # the import time
        self.assertEqual(backlog["moved_on"], backlog["created"])

    def test_custom_fields(self):
        fields = self.by_title["Plain card"]["fields"]
        self.assertEqual(fields, [
            {"type": "text", "name": "Jira Issue", "text": "https://jira.example/X-1"},
            {"type": "text", "name": "Bugzilla", "text": "bug 42\nsee notes"}])
        self.assertEqual(self.by_title["Card with a missing list"]["fields"], [])
        self.assertIn("custom field values imported: 2", self.output)

    def test_skip_report(self):
        self.assertIn("1 labels, 1 members, 1 comments, 1 attachments, 2 swimlanes", self.output)

    def test_files_are_valid(self):
        for path in self.target.rglob("*.yaml"):
            self.assertIsInstance(files.read_yaml(path), dict, path)

    def test_second_run_fails(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as ctx:
            wekan_import.main([str(SAMPLE), str(self.target)])
        self.assertEqual(ctx.exception.code, 1)


if __name__ == "__main__":
    unittest.main()
