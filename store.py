#!/usr/bin/python3.14
"""The MeKan data model and every change to it.

All data lives in memory and is guarded by one lock. Every change is one
public method of `Store`, so this file lists everything that can change the
data. A change computes new objects first, performs its file steps in the
fixed order of the design's write order table, and only then replaces the
objects in memory. If a file step fails, memory stays unchanged and the store
refuses further changes until MeKan is restarted.

This module knows nothing about HTTP; web.py maps its exceptions to status codes.
"""

import copy
import logging
import re
import secrets
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import yaml

import files

log = logging.getLogger("mekan")

AREAS = files.AREA_DIRS  # ("archive", "attic", "backlog"), fixed

TITLE_LIMIT = 1_000      # title, checklist names, checklist items
TEXT_LIMIT = 100_000     # description and text fields
NAME_LIMIT = 100         # names of columns, categories, text fields

_COLOR_RE = re.compile(r"#[0-9a-fA-F]{6}")
_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")

DEFAULT_COLUMN_COLOR = "#dfe3e6"


# --------------------------------------------------------------------------
# Exceptions
# --------------------------------------------------------------------------

class StartupError(Exception):
    """The working directory cannot be opened; mekan.py prints it and exits."""


class StaleError(Exception):
    """The request carried an old version (another tab changed the board)."""

    def __init__(self, current_version: str):
        super().__init__("stale version")
        self.current_version = current_version


class RuleError(Exception):
    """Bad input or a rule violation (HTTP 400). The message is shown to the user."""


class NotFound(Exception):
    """A well-formed ID that does not exist (HTTP 404)."""


class StoreFailed(Exception):
    """A file step failed earlier in this run; changes are refused (HTTP 500)."""


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------

def new_id(taken: Callable[[str], bool]) -> str:
    """A random 8-character hex ID that `taken` does not report as in use."""
    candidate = secrets.token_hex(4)
    while taken(candidate):
        candidate = secrets.token_hex(4)
    return candidate


def format_date(iso: str | None, fmt: str) -> str:
    """A stored ISO date in the display format. The only date formatter."""
    if not iso:
        return ""
    year, month, day = iso.split("-")
    if fmt == "DD.MM.YYYY":
        return f"{day}.{month}.{year}"
    if fmt == "MM/DD/YYYY":
        return f"{month}/{day}/{year}"
    return iso


def category_of(card: dict, config: dict) -> dict:
    """The card's category; an unknown ID counts as "default"."""
    by_id = {c["id"]: c for c in config["categories"]}
    return by_id.get(card.get("category"), by_id["default"])


def search_text(card: dict, config: dict) -> str:
    """All searchable text of a card, lowercased. Defines what search covers."""
    parts = [card["title"], card["description"]]
    for f in card["fields"]:
        parts.append(f["name"])
        if f["type"] == "text":
            parts.append(f["text"])
        else:
            parts.extend(item["text"] for item in f["items"])
    parts.append(category_of(card, config)["name"])
    for key in ("due", "end"):
        parts.append(format_date(card[key], config["date_format"]))
    return "\n".join(parts).lower()


def _sorted_parked(cards: list[dict]) -> list[dict]:
    """Newest `moved_on` first, ID ascending as tiebreaker."""
    cards = sorted(cards, key=lambda c: c["id"])
    return sorted(cards, key=lambda c: c["moved_on"], reverse=True)


def _file_mtime(path: Path) -> str:
    return files.utc_stamp(datetime.fromtimestamp(path.stat().st_mtime, UTC))


def _check_index(index: Any) -> int:
    # bool is a subclass of int, but True is not a position.
    if not isinstance(index, int) or isinstance(index, bool) or index < 0:
        raise RuleError("The position must be a whole number of 0 or more.")
    return index


def _check_name(name: Any, what: str, limit: int = NAME_LIMIT) -> str:
    if not isinstance(name, str) or not name.strip():
        raise RuleError(f"The {what} must not be empty.")
    name = name.strip()
    if len(name) > limit:
        raise RuleError(f"The {what} is longer than {limit} characters.")
    return name


def _check_color(color: Any) -> str:
    if not isinstance(color, str) or not _COLOR_RE.fullmatch(color):
        raise RuleError("The colour must have the form #rrggbb.")
    return color


def _check_date(value: Any, what: str) -> str | None:
    if value is None:
        return None
    if isinstance(value, str) and _DATE_RE.fullmatch(value):
        try:
            date.fromisoformat(value)
            return value
        except ValueError:
            pass
    raise RuleError(f"The {what} date is not a valid date.")


@dataclass
class Area:
    """One storage area: the IDs from the file names, and the cards once loaded."""
    ids: set[str] = field(default_factory=set)
    cards: dict[str, dict] = field(default_factory=dict)
    loaded: bool = False


# --------------------------------------------------------------------------
# The store
# --------------------------------------------------------------------------

class Store:
    AREAS = AREAS

    def __init__(self, workdir: Path):
        self.workdir = Path(workdir)
        self.config: dict = {}
        self.columns: list[dict] = []
        self.cards: dict[str, dict] = {}
        self.areas: dict[str, Area] = {a: Area() for a in AREAS}
        self._token = secrets.token_hex(4)
        self._counter = 0
        self.failed = False
        self.broken_count = 0
        self.repairs: list[str] = []
        self.lock = threading.Lock()

    @property
    def version(self) -> str:
        return f"{self._token}-{self._counter}"

    # ---------------------------------------------------------------- paths

    def _card_path(self, card_id: str, place: str = "board") -> Path:
        directory = "cards" if place == "board" else place
        return self.workdir / directory / f"{card_id}.yaml"

    def _write_columns(self, columns: list[dict]) -> None:
        files.write_yaml(self.workdir / "columns.yaml", {"schema": 1, "columns": columns})

    def _repair(self, message: str) -> None:
        log.warning("repair: %s", message)
        self.repairs.append(message)

    def _set_aside(self, path: Path, reason: Exception | str) -> None:
        """Move an unreadable file to broken/ and count it for the banner."""
        target = files.move_to_broken(path, self.workdir)
        self.broken_count += 1
        log.warning("unreadable file %s moved to %s: %s", path, target, reason)

    def _read_card(self, path: Path, card_id: str, in_area: bool) -> dict | None:
        """Read and normalise one card file; an unreadable file goes to broken/."""
        try:
            raw = files.read_yaml(path)
            mtime = _file_mtime(path)
        except (yaml.YAMLError, OSError) as e:
            self._set_aside(path, e)
            return None
        if not isinstance(raw, dict):
            self._set_aside(path, "not a mapping")
            return None
        card, fixes = files.normalize_card(raw, card_id, mtime, in_area)
        for fix in fixes:
            self._repair(f"{path}: {fix}")
        return card

    # -------------------------------------------------------------- startup

    @classmethod
    def open(cls, workdir: Path) -> "Store":
        """Load and repair a working directory (startup steps 4-7)."""
        store = cls(workdir)
        try:
            store._open()
        except OSError as e:
            raise StartupError(f"Cannot open {workdir}: {e}") from e
        return store

    def _load_main_file(self, name: str, normalize, default: Callable[[], dict],
                        first_start: bool) -> dict:
        path = self.workdir / name
        if not path.exists():
            if not first_start:
                raise StartupError(
                    f"{path} is missing, but card files exist. Restore it from a "
                    f"backup; MeKan does not reset it on its own.")
            data = default()
            files.write_yaml(path, data)
            log.info("created %s with defaults", path)
            return data
        try:
            data, fixes = normalize(files.read_yaml(path))
        except (yaml.YAMLError, ValueError, OSError) as e:
            mark = getattr(e, "problem_mark", None)
            where = f" line {mark.line + 1}" if mark is not None else ""
            raise StartupError(f"{path}{where}: {e}") from e
        if fixes:
            for fix in fixes:
                self._repair(f"{name}: {fix}")
            files.write_yaml(path, data)  # so a regenerated ID stays the same
        return data

    def _open(self) -> None:
        wd = self.workdir
        for name in ("cards", *AREAS, "broken"):
            (wd / name).mkdir(exist_ok=True)

        for tmp in files.remove_temp_files(wd):  # R1
            self._repair(f"R1: deleted temporary file {tmp}")

        card_ids = files.list_ids(wd / "cards")
        for area in AREAS:
            self.areas[area].ids = files.list_ids(wd / area)
        first_start = not card_ids and not any(a.ids for a in self.areas.values())

        self.config = self._load_main_file(
            "config.yaml", files.normalize_config, self._default_config, first_start)
        columns_file = self._load_main_file(
            "columns.yaml", files.normalize_columns, self._default_columns, first_start)
        self.columns = columns_file["columns"]

        for card_id in sorted(card_ids):
            card = self._read_card(self._card_path(card_id), card_id, in_area=False)
            if card is not None:
                self.cards[card_id] = card

        if self._apply_repairs():
            self._write_columns(self.columns)

    def _default_config(self) -> dict:
        return {"schema": 1, "title": self.workdir.name or "MeKan",
                "date_format": "YYYY-MM-DD",
                "categories": [{"id": "default", "name": "default", "color": "#ffffff"}],
                "template": []}

    def _default_columns(self) -> dict:
        taken: set[str] = set()
        columns = []
        for name in ("To Do", "Doing", "Done"):
            col_id = new_id(lambda i: i in taken)
            taken.add(col_id)
            columns.append({"id": col_id, "name": name, "color": DEFAULT_COLUMN_COLOR,
                            "cards": []})
        return {"schema": 1, "columns": columns}

    def _apply_repairs(self) -> bool:
        """Repair rules R2-R7. Returns True if columns.yaml must be written."""
        columns_changed = False

        # R2: there must be a column.
        if not self.columns:
            self.columns.append({"id": new_id(self._id_taken), "name": "Recovered",
                                 "color": DEFAULT_COLUMN_COLOR, "cards": []})
            self._repair("R2: no columns, created 'Recovered'")
            columns_changed = True

        # R3: an ID in cards/ and in an area. Referenced by a column: active.
        referenced = {cid for col in self.columns for cid in col["cards"]}
        for area_name, area in self.areas.items():
            for card_id in sorted(area.ids & self.cards.keys()):
                if card_id in referenced:
                    files.delete(self._card_path(card_id, area_name))
                    area.ids.discard(card_id)
                    self._repair(f"R3: {card_id} is active, deleted the {area_name} copy")
                else:
                    files.delete(self._card_path(card_id))
                    del self.cards[card_id]
                    self._repair(f"R3: {card_id} is parked, deleted the cards/ copy")

        # R4: an ID in two areas. The newer moved_on stays; on a tie the
        # order Archive, Attic, Backlog decides.
        for i, first in enumerate(AREAS):
            for second in AREAS[i + 1:]:
                for card_id in sorted(self.areas[first].ids & self.areas[second].ids):
                    self._repair_duplicate(card_id, first, second)

        # R5: a column reference to a card file that does not exist.
        for col in self.columns:
            kept = [cid for cid in col["cards"] if cid in self.cards]
            for cid in col["cards"]:
                if cid not in self.cards:
                    self._repair(f"R5: removed reference to missing card {cid}")
            if kept != col["cards"]:
                col["cards"] = kept
                columns_changed = True

        # R6: an ID listed twice keeps only its first entry.
        seen: set[str] = set()
        for col in self.columns:
            kept = []
            for cid in col["cards"]:
                if cid in seen:
                    self._repair(f"R6: removed second entry of {cid}")
                    columns_changed = True
                else:
                    seen.add(cid)
                    kept.append(cid)
            col["cards"] = kept

        # R7: an active card that no column references goes to the first column.
        for card_id in sorted(self.cards.keys() - seen):
            self.columns[0]["cards"].append(card_id)
            self._repair(f"R7: {card_id} was in no column, added to the first column")
            columns_changed = True

        return columns_changed

    def _repair_duplicate(self, card_id: str, first: str, second: str) -> None:
        """R4 for one ID: read only the two copies and keep the newer one."""
        copies = {}
        for area in (first, second):
            card = self._read_card(self._card_path(card_id, area), card_id, in_area=True)
            if card is not None:
                copies[area] = card
            else:
                self.areas[area].ids.discard(card_id)
        if len(copies) < 2:
            return  # one copy was unreadable and is in broken/ now
        # Tie: `first` comes earlier in AREAS and wins.
        loser = second if copies[first]["moved_on"] >= copies[second]["moved_on"] else first
        files.delete(self._card_path(card_id, loser))
        self.areas[loser].ids.discard(card_id)
        self._repair(f"R4: {card_id} was in {first} and {second}, deleted the {loser} copy")

    # --------------------------------------------------------- lazy loading

    def load_areas(self) -> None:
        """Read every parked card file once. The caller holds the lock."""
        if all(a.loaded for a in self.areas.values()):
            return
        for area_name, area in self.areas.items():
            for card_id in sorted(area.ids):
                path = self._card_path(card_id, area_name)
                try:
                    card = self._read_card(path, card_id, in_area=True)
                except OSError:
                    # move_to_broken failed: a write problem like any other.
                    self.failed = True
                    log.exception("cannot move %s to broken/", path)
                    card = None
                if card is None:
                    area.ids.discard(card_id)
                else:
                    area.cards[card_id] = card
            area.loaded = True

    def _place(self, card_id: str) -> str | None:
        """"board", an area name, or None for an unknown ID."""
        if card_id in self.cards:
            return "board"
        for area_name, area in self.areas.items():
            if card_id in area.ids:
                return area_name
        return None

    def _parked_card(self, card_id: str, area_name: str) -> dict:
        """One parked card; reads only its file while the areas are not loaded."""
        area = self.areas[area_name]
        if area.loaded:
            return copy.deepcopy(area.cards[card_id])
        path = self._card_path(card_id, area_name)
        card = self._read_card(path, card_id, in_area=True)
        if card is None:
            area.ids.discard(card_id)
            raise RuleError("This card's file is damaged and was set aside.")
        return card

    def _id_taken(self, card_id: str) -> bool:
        return (card_id in self.cards
                or any(card_id in a.ids for a in self.areas.values())
                or any(card_id == c["id"] for c in self.columns)
                or any(card_id == c["id"] for c in self.config["categories"])
                or (self.workdir / "broken" / f"{card_id}.yaml").exists())

    # -------------------------------------------------------------- changes

    @contextmanager
    def _change(self, expected_version: Any) -> Iterator[None]:
        """Lock, refuse after a write failure, check the version, count."""
        with self.lock:
            if self.failed:
                raise StoreFailed()
            if expected_version != self.version:
                log.info("stale request rejected: got %.60r, current %s",
                         expected_version, self.version)
                raise StaleError(self.version)
            try:
                yield
            except OSError:
                self.failed = True
                log.exception("write failed; changes are refused until restart")
                raise
            self._counter += 1

    def _find_column(self, columns: list[dict], column_id: Any) -> dict:
        if not files.valid_id(column_id):
            raise RuleError("Malformed column ID.")
        for col in columns:
            if col["id"] == column_id:
                return col
        raise NotFound(f"column {column_id}")

    def _check_card_id(self, card_id: Any) -> str:
        if not files.valid_id(card_id):
            raise RuleError("Malformed card ID.")
        place = self._place(card_id)
        if place is None:
            raise NotFound(f"card {card_id}")
        return place

    def _result(self, **parts: Any) -> tuple[str, dict]:
        # Called inside _change, before the counter moves on: report the next version.
        return f"{self._token}-{self._counter + 1}", copy.deepcopy(parts)

    def create_card(self, version: Any, column_id: Any) -> tuple[str, dict]:
        with self._change(version):
            columns = copy.deepcopy(self.columns)
            column = self._find_column(columns, column_id)
            card_id = new_id(self._id_taken)
            fields = []
            for entry in self.config["template"]:
                if entry["type"] == "text":
                    fields.append({"type": "text", "name": entry["name"], "text": ""})
                else:
                    fields.append({"type": "checklist", "name": entry["name"], "items": []})
            card = {"id": card_id, "title": "", "category": "default", "due": None,
                    "end": None, "description": "", "fields": fields,
                    "created": files.now_stamp(), "moved_on": None}
            column["cards"].append(card_id)
            files.write_yaml(self._card_path(card_id), card)
            self._write_columns(columns)
            self.cards[card_id] = card
            self.columns = columns
            log.info("card %s created in column %s", card_id, column_id)
            return self._result(card=card, config=self.config)

    def update_card(self, version: Any, body: Any) -> tuple[str, dict]:
        with self._change(version):
            if not isinstance(body, dict):
                raise RuleError("The card must be an object.")
            place = self._check_card_id(body.get("id"))
            if place != "board":
                raise RuleError("Restore the card to a column to edit it.")
            old = self.cards[body["id"]]
            card = self._validated_card(body, old)
            files.write_yaml(self._card_path(card["id"]), card)
            self.cards[card["id"]] = card
            changed = [k for k in card if card[k] != old.get(k)]
            log.info("card %s updated: %s", card["id"], ", ".join(changed) or "nothing")
            return self._result(card=card, config=self.config)

    def _validated_card(self, body: dict, old: dict) -> dict:
        """Check an update body against the rules; returns the card to write."""
        for key in ("id", "title", "description", "category", "due", "end", "fields"):
            if key not in body:
                raise RuleError(f"The card has no '{key}'.")
        for key in ("title", "description", "category"):
            if not isinstance(body[key], str):
                raise RuleError(f"The {key} must be text.")
        if not isinstance(body["fields"], list):
            raise RuleError("The fields must be a list.")
        if not files.valid_id(body["category"], allow_default=True):
            raise RuleError("Malformed category ID.")

        def limit(value: str, old_value: Any, max_len: int, what: str) -> None:
            # Limits apply to new input only, so an old long text stays editable.
            if value != old_value and len(value) > max_len:
                raise RuleError(f"The {what} is longer than {max_len:,} characters.")

        limit(body["title"], old["title"], TITLE_LIMIT, "title")
        limit(body["description"], old["description"], TEXT_LIMIT, "description")

        old_fields = {f["name"]: f for f in old["fields"]}
        fields = []
        names: set[str] = set()
        for raw in body["fields"]:
            if not isinstance(raw, dict) or raw.get("type") not in files.FIELD_TYPES:
                raise RuleError("A field has an unknown type.")
            name = raw.get("name")
            if not isinstance(name, str) or not name.strip():
                raise RuleError("A field name must not be empty.")
            name = name.strip()
            old_field = old_fields.get(name, {})
            is_list = raw["type"] == "checklist"
            name_limit = TITLE_LIMIT if is_list else NAME_LIMIT
            if name not in old_fields:
                limit(name, None, name_limit, "field name")
            if name in names:
                raise RuleError(f"There is already a field named '{name}'.")
            names.add(name)
            if is_list:
                items = raw.get("items")
                if not isinstance(items, list):
                    raise RuleError(f"The checklist '{name}' has no item list.")
                old_texts = {i["text"] for i in old_field.get("items", [])}
                clean = []
                for item in items:
                    if (not isinstance(item, dict) or not isinstance(item.get("text"), str)
                            or not isinstance(item.get("done"), bool)):
                        raise RuleError(f"An item of '{name}' is malformed.")
                    if item["text"] not in old_texts:
                        limit(item["text"], None, TITLE_LIMIT, "checklist item")
                    clean.append({"text": item["text"], "done": item["done"]})
                fields.append({"type": "checklist", "name": name, "items": clean})
            else:
                text = raw.get("text")
                if not isinstance(text, str):
                    raise RuleError(f"The field '{name}' has no text.")
                limit(text, old_field.get("text"), TEXT_LIMIT, f"field '{name}'")
                fields.append({"type": "text", "name": name, "text": text})

        card = {"id": old["id"], "title": body["title"], "category": body["category"],
                "due": _check_date(body["due"], "due"), "end": _check_date(body["end"], "end"),
                "description": body["description"], "fields": fields,
                "created": old["created"], "moved_on": None}
        for key, value in old.items():  # unknown keys are kept, and come last
            if key not in card:
                card[key] = value
        return card

    def move_card(self, version: Any, card_id: Any, column_id: Any,
                  index: Any) -> tuple[str, dict]:
        with self._change(version):
            if self._check_card_id(card_id) != "board":
                raise RuleError("A parked card cannot be moved on the board.")
            index = _check_index(index)
            columns = copy.deepcopy(self.columns)
            target = self._find_column(columns, column_id)
            for col in columns:
                if card_id in col["cards"]:
                    col["cards"].remove(card_id)
            # `index` is the position after the card was taken out.
            index = min(index, len(target["cards"]))
            target["cards"].insert(index, card_id)
            self._write_columns(columns)
            self.columns = columns
            log.info("card %s moved to column %s index %d", card_id, column_id, index)
            return self._result()

    def park_card(self, version: Any, card_id: Any, area: Any) -> tuple[str, dict]:
        with self._change(version):
            if area not in AREAS:
                raise RuleError("Unknown storage area.")
            place = self._check_card_id(card_id)
            if place == area:
                raise RuleError(f"The card is already in {area.capitalize()}.")
            if place == "board":
                card = copy.deepcopy(self.cards[card_id])
            else:
                card = self._parked_card(card_id, place)
            card["moved_on"] = files.now_stamp()
            files.write_yaml(self._card_path(card_id, area), card)
            if place == "board":
                columns = copy.deepcopy(self.columns)
                for col in columns:
                    if card_id in col["cards"]:
                        col["cards"].remove(card_id)
                self._write_columns(columns)
                files.delete(self._card_path(card_id))
                self.columns = columns
                del self.cards[card_id]
            else:
                files.delete(self._card_path(card_id, place))
                self.areas[place].ids.discard(card_id)
                self.areas[place].cards.pop(card_id, None)
            target = self.areas[area]
            target.ids.add(card_id)
            if target.loaded:
                target.cards[card_id] = card
            log.info("card %s moved from %s to %s", card_id, place, area)
            return self._result()

    def restore_card(self, version: Any, card_id: Any, column_id: Any) -> tuple[str, dict]:
        with self._change(version):
            place = self._check_card_id(card_id)
            if place == "board":
                raise RuleError("The card is already on the board.")
            self.load_areas()
            if card_id not in self.areas[place].cards:  # set aside by the load
                raise RuleError("This card's file is damaged and was set aside.")
            columns = copy.deepcopy(self.columns)
            column = self._find_column(columns, column_id)
            card = copy.deepcopy(self.areas[place].cards[card_id])
            card["moved_on"] = None
            column["cards"].append(card_id)
            files.write_yaml(self._card_path(card_id), card)
            self._write_columns(columns)
            files.delete(self._card_path(card_id, place))
            self.cards[card_id] = card
            self.columns = columns
            self.areas[place].ids.discard(card_id)
            del self.areas[place].cards[card_id]
            log.info("card %s restored from %s to column %s", card_id, place, column_id)
            return self._result(card=card, config=self.config, column_id=column_id)

    def delete_card(self, version: Any, card_id: Any) -> tuple[str, dict]:
        with self._change(version):
            place = self._check_card_id(card_id)
            files.delete(self._card_path(card_id, place))
            if place == "board":
                columns = copy.deepcopy(self.columns)
                for col in columns:
                    if card_id in col["cards"]:
                        col["cards"].remove(card_id)
                self._write_columns(columns)
                self.columns = columns
                del self.cards[card_id]
            else:
                self.areas[place].ids.discard(card_id)
                self.areas[place].cards.pop(card_id, None)
            log.info("card %s deleted from %s", card_id, place)
            return self._result()

    def create_column(self, version: Any, name: Any, color: Any) -> tuple[str, dict]:
        with self._change(version):
            column = {"id": new_id(self._id_taken), "name": _check_name(name, "column name"),
                      "color": _check_color(color), "cards": []}
            columns = copy.deepcopy(self.columns) + [column]
            self._write_columns(columns)
            self.columns = columns
            log.info("column %s created: %.60r", column["id"], column["name"])
            return self._result(column=column, cards=[], config=self.config)

    def update_column(self, version: Any, column_id: Any, name: Any,
                      color: Any) -> tuple[str, dict]:
        with self._change(version):
            columns = copy.deepcopy(self.columns)
            column = self._find_column(columns, column_id)
            column["name"] = _check_name(name, "column name")
            column["color"] = _check_color(color)
            self._write_columns(columns)
            self.columns = columns
            log.info("column %s updated: %.60r %s", column_id, column["name"], column["color"])
            cards = [self.cards[cid] for cid in column["cards"]]
            return self._result(column=column, cards=cards, config=self.config)

    def move_column(self, version: Any, column_id: Any, index: Any) -> tuple[str, dict]:
        with self._change(version):
            columns = copy.deepcopy(self.columns)
            column = self._find_column(columns, column_id)
            index = _check_index(index)
            columns.remove(column)
            index = min(index, len(columns))
            columns.insert(index, column)
            self._write_columns(columns)
            self.columns = columns
            log.info("column %s moved to index %d", column_id, index)
            return self._result()

    def delete_column(self, version: Any, column_id: Any) -> tuple[str, dict]:
        with self._change(version):
            columns = copy.deepcopy(self.columns)
            column = self._find_column(columns, column_id)
            if column["cards"]:
                raise RuleError(f"Column '{column['name']}' still has {len(column['cards'])} "
                                f"cards; move or park them first.")
            if len(columns) == 1:
                raise RuleError("The last column cannot be deleted.")
            columns.remove(column)
            self._write_columns(columns)
            self.columns = columns
            log.info("column %s deleted", column_id)
            return self._result()

    def update_config(self, version: Any, body: Any) -> tuple[str, dict]:
        with self._change(version):
            config = self._validated_config(body)
            files.write_yaml(self.workdir / "config.yaml", config)
            self.config = config
            log.info("config updated: title %.60r, %d categories, %d template fields",
                     config["title"], len(config["categories"]), len(config["template"]))
            return self._result(config=config)

    def _validated_config(self, body: Any) -> dict:
        if not isinstance(body, dict):
            raise RuleError("The config must be an object.")
        title = _check_name(body.get("title"), "board title")
        if body.get("date_format") not in files.DATE_FORMATS:
            raise RuleError("Unknown date format.")
        raw_categories = body.get("categories")
        raw_template = body.get("template")
        if not isinstance(raw_categories, list) or not isinstance(raw_template, list):
            raise RuleError("Categories and template must be lists.")

        categories = []
        ids: set[str] = set()
        names: set[str] = set()
        for raw in raw_categories:
            if not isinstance(raw, dict):
                raise RuleError("A category is malformed.")
            cat_id = raw.get("id")
            if cat_id in (None, ""):
                cat_id = new_id(lambda i: self._id_taken(i) or i in ids)
            elif not files.valid_id(cat_id, allow_default=True) or cat_id in ids:
                raise RuleError("A category has a malformed or duplicate ID.")
            name = _check_name(raw.get("name"), "category name")
            if cat_id == "default" and name != "default":
                raise RuleError("The category 'default' cannot be renamed.")
            if name.lower() in names:
                raise RuleError(f"There is already a category named '{name}'.")
            ids.add(cat_id)
            names.add(name.lower())
            categories.append({"id": cat_id, "name": name, "color": _check_color(raw.get("color"))})
        if "default" not in ids:
            raise RuleError("The category 'default' cannot be deleted.")

        template = []
        names = set()
        for raw in raw_template:
            if not isinstance(raw, dict) or raw.get("type") not in files.FIELD_TYPES:
                raise RuleError("A template field has an unknown type.")
            name = _check_name(raw.get("name"), "template field name")
            if name.lower() in names:
                raise RuleError(f"There is already a template field named '{name}'.")
            names.add(name.lower())
            template.append({"type": raw["type"], "name": name})

        config = {"schema": 1, "title": title, "date_format": body["date_format"],
                  "categories": categories, "template": template}
        for key, value in self.config.items():  # unknown keys are kept
            if key not in config:
                config[key] = value
        return config

    # ---------------------------------------------------------------- reads

    def board_page(self) -> tuple[dict, list[dict], dict[str, dict], str]:
        with self.lock:
            return (copy.deepcopy(self.config), copy.deepcopy(self.columns),
                    copy.deepcopy(self.cards), self.version)

    def archive_page(self, area: Any, offset: int) -> tuple:
        with self.lock:
            config, cards, has_more = self._area_page(area, offset)
            return (config, copy.deepcopy(self.columns), cards, has_more,
                    self._area_counts(), self.version)

    def config_page(self) -> tuple[dict, dict[str, int], str]:
        with self.lock:
            usage = {c["id"]: self._category_usage(c["id"]) for c in self.config["categories"]}
            return copy.deepcopy(self.config), usage, self.version

    def card(self, card_id: Any) -> tuple[dict, str]:
        with self.lock:
            place = self._check_card_id(card_id)
            if place == "board":
                return copy.deepcopy(self.cards[card_id]), place
            self.load_areas()
            if card_id not in self.areas[place].cards:  # set aside by the load
                raise NotFound(f"card {card_id}")
            return copy.deepcopy(self.areas[place].cards[card_id]), place

    def area_page(self, area: Any, offset: int, limit: int = 100) -> tuple:
        with self.lock:
            return self._area_page(area, offset, limit)

    def _area_page(self, area: Any, offset: int, limit: int = 100) -> tuple:
        if area not in AREAS:
            raise RuleError("Unknown storage area.")
        self.load_areas()
        cards = _sorted_parked(list(self.areas[area].cards.values()))
        page = cards[offset:offset + limit]
        return copy.deepcopy(self.config), copy.deepcopy(page), offset + limit < len(cards)

    def search_areas(self, query: str, offset: int, limit: int = 100) -> tuple:
        """Cards of all areas whose search text contains `query`, with their area."""
        with self.lock:
            query = query.strip().lower()
            if not query:
                return copy.deepcopy(self.config), [], False
            self.load_areas()
            area_of = {}
            hits = []
            for area_name, area in self.areas.items():
                for card in area.cards.values():
                    if query in search_text(card, self.config):
                        hits.append(card)
                        area_of[card["id"]] = area_name
            hits = _sorted_parked(hits)
            rows = [(card, area_of[card["id"]]) for card in hits[offset:offset + limit]]
            return copy.deepcopy(self.config), copy.deepcopy(rows), offset + limit < len(hits)

    def area_counts(self) -> dict[str, int]:
        with self.lock:
            return self._area_counts()

    def _area_counts(self) -> dict[str, int]:
        return {name: len(area.ids) for name, area in self.areas.items()}

    def category_usage(self, cat_id: str) -> int:
        with self.lock:
            return self._category_usage(cat_id)

    def _category_usage(self, cat_id: str) -> int:
        self.load_areas()
        count = sum(1 for c in self.cards.values() if c["category"] == cat_id)
        for area in self.areas.values():
            count += sum(1 for c in area.cards.values() if c["category"] == cat_id)
        return count
