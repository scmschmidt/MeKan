#!/usr/bin/python3.14
"""Disk access for MeKan.

This is the only module that reads and writes the YAML data files. Every write
is atomic: a temporary file is written and flushed, renamed over the real name,
and then the directory is flushed, so a file is never half written.

It also turns loaded YAML into the exact types MeKan expects ("normalising"),
because PyYAML guesses types: `yes` becomes True, `012` becomes 10, an unquoted
date becomes a date object.
"""

import logging
import os
import re
import secrets
import tempfile
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import yaml

log = logging.getLogger("mekan")
log.addHandler(logging.NullHandler())  # silent unless mekan.py sets up logging

# Only the safe C loader and dumper. No fallback: without libyaml this fails at
# import time, and mekan.py checks for it first to print a readable message.
Loader = yaml.CSafeLoader


class Dumper(yaml.CSafeDumper):
    """CSafeDumper that writes multi-line text in `|` block style."""


def _represent_str(dumper: yaml.BaseDumper, text: str) -> yaml.Node:
    # Block style only for text with a line break. Other strings keep the
    # default style, so date-like strings such as "2027-01-15" stay quoted.
    style = "|" if "\n" in text else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", text, style=style)


# Registered on our subclass only, so yaml.CSafeDumper itself is unchanged.
Dumper.add_representer(str, _represent_str)

AREA_DIRS = ("archive", "attic", "backlog")
DATE_FORMATS = ("YYYY-MM-DD", "DD.MM.YYYY", "MM/DD/YYYY")
FIELD_TYPES = ("text", "checklist")
CARD_KEYS = ("id", "title", "category", "due", "end", "description", "fields",
             "created", "moved_on")

_ID_RE = re.compile(r"[0-9a-f]{8}")
_ID_FILE_RE = re.compile(r"([0-9a-f]{8})\.yaml")
_COLOR_RE = re.compile(r"#[0-9a-fA-F]{6}")
_DATE_RE = re.compile(r"(\d{4}-\d{2}-\d{2})([ T]\d{2}:\d{2}(:\d{2})?)?")
# A time stamp must have a time part: fromisoformat("2026-12-29") would
# silently return midnight.
_STAMP_RE = re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}")


# --------------------------------------------------------------------------
# IDs and directories
# --------------------------------------------------------------------------

def valid_id(text: Any, allow_default: bool = False) -> bool:
    """True for eight lowercase hex characters (or "default" if allowed).

    The only ID validator; the store and the routes call it before any path
    is built from an ID.
    """
    if not isinstance(text, str):
        return False
    if allow_default and text == "default":
        return True
    return _ID_RE.fullmatch(text) is not None


def list_ids(directory: Path) -> set[str]:
    """The card IDs from the file names in `directory`. Other names are logged."""
    ids = set()
    if not directory.is_dir():
        return ids
    for entry in directory.iterdir():
        match = _ID_FILE_RE.fullmatch(entry.name)
        if match and entry.is_file():
            ids.add(match.group(1))
        elif not entry.name.startswith("."):
            log.warning("ignored file with an unexpected name: %s", entry)
    return ids


def _flush_dir(directory: Path) -> None:
    """fsync a directory, so a rename or unlink in it survives a power cut."""
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


# --------------------------------------------------------------------------
# Reading and writing
# --------------------------------------------------------------------------

def read_yaml(path: Path) -> Any:
    """Load one YAML file. Raises yaml.YAMLError or OSError to the caller.

    Binary mode on purpose: invalid UTF-8 then raises yaml.ReaderError (a
    YAMLError) instead of UnicodeDecodeError. An empty file returns None.
    """
    with open(path, "rb") as f:
        return yaml.load(f, Loader)


def write_yaml(path: Path, data: Any) -> None:
    """Atomic write: temp file, fsync, rename, directory fsync."""
    path = Path(path)
    # mkstemp creates the file with mode 0600 whatever the umask.
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp",
                                    dir=path.parent)
    try:
        with open(fd, "w", encoding="utf-8") as f:
            yaml.dump(data, f, Dumper=Dumper, default_flow_style=False,
                      sort_keys=False, allow_unicode=True, width=10000)
            f.flush()
            os.fsync(f.fileno())
        os.rename(tmp_name, path)
    except BaseException:
        # Also on SystemExit and KeyboardInterrupt: never leave a temp file.
        try:
            os.unlink(tmp_name)
        except FileNotFoundError:
            pass
        raise
    _flush_dir(path.parent)


def delete(path: Path) -> None:
    """Delete a file and flush its directory. A missing file is not an error."""
    path = Path(path)
    try:
        path.unlink()
    except FileNotFoundError:
        return
    _flush_dir(path.parent)


def move_to_broken(path: Path, workdir: Path) -> Path:
    """Move an unreadable file to broken/, with a .<n> suffix if the name is taken."""
    path = Path(path)
    broken = Path(workdir) / "broken"
    broken.mkdir(exist_ok=True)
    target = broken / path.name
    n = 1
    while target.exists():
        target = broken / f"{path.name}.{n}"
        n += 1
    os.rename(path, target)
    _flush_dir(path.parent)
    _flush_dir(broken)
    return target


def remove_temp_files(workdir: Path) -> list[Path]:
    """Repair rule R1: delete left-over .*.tmp files. Returns what was deleted."""
    workdir = Path(workdir)
    removed = []
    for directory in [workdir, workdir / "cards"] + [workdir / a for a in AREA_DIRS]:
        if not directory.is_dir():
            continue
        for tmp in directory.glob(".*.tmp"):
            delete(tmp)
            removed.append(tmp)
    return removed


# --------------------------------------------------------------------------
# Normalising
# --------------------------------------------------------------------------

def utc_stamp(moment: datetime) -> str:
    """A datetime as `YYYY-MM-DDTHH:MM:SS.ffffffZ`. A naive value counts as UTC."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def now_stamp() -> str:
    """The current time as a UTC time stamp with microseconds."""
    return utc_stamp(datetime.now(UTC))


def _text(value: Any, what: str, fixes: list[str]) -> str:
    """The rule for texts: None becomes "", other non-strings use str() (logged)."""
    if isinstance(value, str):
        return value
    if value is None:
        return ""
    fixes.append(f"{what}: {value!r} converted to text {str(value)!r}")
    return str(value)


def _date(value: Any, what: str, fixes: list[str]) -> str | None:
    """A due or end date as `YYYY-MM-DD`, or None."""
    if value is None:
        return None
    # datetime first: datetime is a subclass of date.
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, str):
        match = _DATE_RE.fullmatch(value.strip())
        if match:
            try:
                return date.fromisoformat(match.group(1)).isoformat()
            except ValueError:
                pass  # for example 2027-02-30
    fixes.append(f"{what}: invalid date {value!r} removed")
    return None


def parse_stamp(value: Any) -> str | None:
    """A time stamp (datetime or string with a time part) as UTC string, else None."""
    if isinstance(value, datetime):
        return utc_stamp(value)
    if isinstance(value, str) and _STAMP_RE.match(value.strip()):
        try:
            return utc_stamp(datetime.fromisoformat(value.strip()))
        except ValueError:
            return None
    return None


def _fields(value: Any, fixes: list[str]) -> list[dict]:
    """The optional fields of a card, with unique names."""
    if value is None:
        return []
    if not isinstance(value, list):
        fixes.append("fields: not a list, removed")
        return []
    result = []
    names = set()
    for n, raw in enumerate(value, 1):
        if not isinstance(raw, dict) or raw.get("type") not in FIELD_TYPES:
            fixes.append(f"field {n}: no known type, dropped")
            continue
        field = dict(raw)  # unknown keys of a field are kept as well
        name = field.get("name")
        name = "" if name is None else _text(name, f"field {n} name", fixes).strip()
        if not name:
            name = "Field"
            fixes.append(f"field {n}: empty name, set to 'Field'")
        if name in names:
            base, i = name, 2
            while f"{base} ({i})" in names:
                i += 1
            name = f"{base} ({i})"
            fixes.append(f"field {n}: duplicate name, renamed to {name!r}")
        names.add(name)
        field["name"] = name
        if field["type"] == "text":
            field["text"] = _text(field.get("text"), f"field {name!r} text", fixes)
        else:
            field["items"] = _items(field.get("items"), name, fixes)
        result.append(field)
    return result


def _items(value: Any, field_name: str, fixes: list[str]) -> list[dict]:
    """Checklist items: `{text, done}` with a string text and a boolean done."""
    if value is None:
        return []
    if not isinstance(value, list):
        fixes.append(f"field {field_name!r}: items not a list, removed")
        return []
    items = []
    for raw in value:
        if not isinstance(raw, dict):
            fixes.append(f"field {field_name!r}: item {raw!r} is not a mapping, dropped")
            continue
        item = dict(raw)
        item["text"] = _text(item.get("text"), f"field {field_name!r} item", fixes)
        if not isinstance(item.get("done"), bool):
            if "done" in item:
                fixes.append(f"field {field_name!r}: done {item['done']!r} set to false")
            item["done"] = False
        items.append(item)
    return items


def normalize_card(raw: Any, card_id: str, mtime: str,
                   in_area: bool) -> tuple[dict, list[str]]:
    """Convert a loaded card to the expected types.

    `mtime` is the file's modification time as a UTC string; `in_area` is
    true for a file in an area directory. Returns the card (keys in the fixed
    order, unknown keys last) and the list of fixes for the log.
    """
    fixes: list[str] = []
    category = raw.get("category")
    if category is None:
        category = "default"
    elif not isinstance(category, str):
        category = str(category)
    if not valid_id(category, allow_default=True):
        fixes.append(f"category: invalid ID {raw.get('category')!r}, set to default")
        category = "default"

    created = parse_stamp(raw.get("created"))
    if created is None:
        fixes.append(f"created: {raw.get('created')!r} replaced by the file time")
        created = mtime

    moved_on = parse_stamp(raw.get("moved_on"))
    if in_area and moved_on is None:
        fixes.append(f"moved_on: {raw.get('moved_on')!r} replaced by the file time")
        moved_on = mtime
    elif not in_area and raw.get("moved_on") is not None:
        fixes.append("moved_on: set to null for a card on the board")
        moved_on = None

    card = {
        "id": card_id,  # the file name decides
        "title": _text(raw.get("title"), "title", fixes),
        "category": category,
        "due": _date(raw.get("due"), "due", fixes),
        "end": _date(raw.get("end"), "end", fixes),
        "description": _text(raw.get("description"), "description", fixes),
        "fields": _fields(raw.get("fields"), fixes),
        "created": created,
        "moved_on": moved_on,
    }
    for key, value in raw.items():
        if key not in CARD_KEYS:
            card[key] = value
    return card, fixes


def _schema(raw: Any, name: str) -> None:
    """Structural check shared by config and columns: a mapping, schema <= 1."""
    if not isinstance(raw, dict):
        raise ValueError(f"{name} is not a mapping")
    schema = raw.get("schema", 1)
    if not isinstance(schema, int) or isinstance(schema, bool) or schema > 1:
        raise ValueError(f"{name} has schema {schema!r}; this MeKan knows schema 1")


def _fresh_id(used: set[str]) -> str:
    new = secrets.token_hex(4)
    while new in used:
        new = secrets.token_hex(4)
    return new


def _name(value: Any, default: str, what: str, fixes: list[str]) -> str:
    name = "" if value is None else _text(value, what, fixes).strip()
    if not name:
        fixes.append(f"{what}: empty, set to {default!r}")
        return default
    return name


def _color(value: Any, default: str, what: str, fixes: list[str]) -> str:
    if isinstance(value, str) and _COLOR_RE.fullmatch(value):
        return value
    fixes.append(f"{what}: invalid colour {value!r}, set to {default}")
    return default


def normalize_config(raw: Any) -> tuple[dict, list[str]]:
    """Normalise config.yaml. Raises ValueError for structural problems."""
    _schema(raw, "config.yaml")
    fixes: list[str] = []
    title = raw.get("title")
    if not isinstance(title, str) or not title.strip():
        fixes.append(f"title: invalid {title!r}, set to 'MeKan'")
        title = "MeKan"
    date_format = raw.get("date_format")
    if date_format not in DATE_FORMATS:
        fixes.append(f"date_format: invalid {date_format!r}, set to YYYY-MM-DD")
        date_format = "YYYY-MM-DD"

    raw_categories = raw.get("categories") or []
    if not isinstance(raw_categories, list):
        raise ValueError("config.yaml: categories is not a list")
    categories = []
    used: set[str] = set()
    for n, cat in enumerate(raw_categories, 1):
        if not isinstance(cat, dict):
            raise ValueError(f"config.yaml: category {n} is not a mapping")
        cat = dict(cat)
        cat_id = cat.get("id")
        if not valid_id(cat_id, allow_default=True) or cat_id in used:
            cat_id = _fresh_id(used)
            fixes.append(f"category {n}: invalid or duplicate ID, new ID {cat_id}")
        used.add(cat_id)
        cat["id"] = cat_id
        if cat_id == "default":
            cat["name"] = "default"
        else:
            cat["name"] = _name(cat.get("name"), "Category", f"category {n} name", fixes)
        cat["color"] = _color(cat.get("color"), "#ffffff", f"category {n}", fixes)
        categories.append(cat)
    if "default" not in used:
        fixes.append("category 'default' was missing, added")
        categories.insert(0, {"id": "default", "name": "default", "color": "#ffffff"})

    raw_template = raw.get("template") or []
    if not isinstance(raw_template, list):
        raise ValueError("config.yaml: template is not a list")
    template = []
    for n, entry in enumerate(raw_template, 1):
        if not isinstance(entry, dict) or entry.get("type") not in FIELD_TYPES:
            fixes.append(f"template entry {n}: unknown type, dropped")
            continue
        template.append({"type": entry["type"],
                         "name": _name(entry.get("name"), "Field",
                                       f"template entry {n} name", fixes)})

    config = {"schema": 1, "title": title, "date_format": date_format,
              "categories": categories, "template": template}
    for key, value in raw.items():
        if key not in config:
            config[key] = value
    return config, fixes


def normalize_columns(raw: Any) -> tuple[dict, list[str]]:
    """Normalise columns.yaml. Raises ValueError for structural problems."""
    _schema(raw, "columns.yaml")
    raw_columns = raw.get("columns")
    if not isinstance(raw_columns, list):
        raise ValueError("columns.yaml: columns is not a list")
    fixes: list[str] = []
    columns = []
    used: set[str] = set()
    for n, col in enumerate(raw_columns, 1):
        if not isinstance(col, dict):
            raise ValueError(f"columns.yaml: column {n} is not a mapping")
        col = dict(col)
        col_id = col.get("id")
        if not valid_id(col_id) or col_id in used:
            col_id = _fresh_id(used)
            fixes.append(f"column {n}: invalid or duplicate ID, new ID {col_id}")
        used.add(col_id)
        col["id"] = col_id
        col["name"] = _name(col.get("name"), "Column", f"column {n} name", fixes)
        col["color"] = _color(col.get("color"), "#dfe3e6", f"column {n}", fixes)
        raw_cards = col.get("cards") or []
        if not isinstance(raw_cards, list):
            raise ValueError(f"columns.yaml: cards of column {n} is not a list")
        cards = []
        for card_id in raw_cards:
            text = card_id if isinstance(card_id, str) else str(card_id)
            if valid_id(text):
                cards.append(text)
            else:
                fixes.append(f"column {n}: invalid card ID {card_id!r} dropped")
        col["cards"] = cards
        columns.append(col)
    result = {"schema": 1, "columns": columns}
    for key, value in raw.items():
        if key not in result:
            result[key] = value
    return result, fixes


def self_check() -> None:
    """Write, read back and normalise a card in a temporary directory."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "0123abcd.yaml"
        path.write_text("title: yes\ndescription: 012\ndue: 2027-01-15\n"
                        "fields:\n- {type: text, name: Notes, text: \"a\\nb\"}\n")
        card, fixes = normalize_card(read_yaml(path), "0123abcd", now_stamp(), False)
        assert card["title"] == "True" and card["description"] == "10", card
        assert card["due"] == "2027-01-15", card
        assert len(fixes) >= 2, fixes
        write_yaml(path, card)
        text = path.read_text()
        assert "due: '2027-01-15'" in text and "text: |-" in text, text
        again, fixes = normalize_card(read_yaml(path), "0123abcd", now_stamp(), False)
        assert again == card and fixes == [], (again, fixes)
    print("files.py self-check passed")


if __name__ == "__main__":
    self_check()
