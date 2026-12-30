#!/usr/bin/python3.14
"""One-time conversion of a WeKan board JSON export into a MeKan working directory.

Usage: wekan_import.py EXPORT_JSON TARGET_DIR

Lists become columns, except the lists named below, whose cards go to the
storage areas. Card colours become categories, checklists become checklist
fields, and text custom fields become text fields. Everything that is not
imported is counted in the summary. The script reuses files.py for writing and
the ID generator of store.py, so the result is in exactly MeKan's format.
"""

import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

import yaml

# WeKan list names whose cards go to the storage areas (change for another board).
AREA_LISTS = {"Archive": "archive", "Attic": "attic", "Backlog": "backlog"}

DEFAULT_COLUMN_COLOR = "#dfe3e6"
UNKNOWN_COLOR = "#cccccc"
WEKAN_COLORS: dict[str, str] = {
    "white": "#ffffff", "green": "#61bd4f", "yellow": "#f2d600", "orange": "#ff9f1a",
    "red": "#eb5a46", "purple": "#c377e0", "blue": "#0079bf", "sky": "#00c2e0",
    "lime": "#51e898", "pink": "#ff78cb", "black": "#344563", "silver": "#c4c9cc",
    "peachpuff": "#ffdab9", "crimson": "#dc143c", "plum": "#dda0dd",
    "darkgreen": "#006400", "slateblue": "#6a5acd", "magenta": "#ff00ff",
    "gold": "#ffd700", "navy": "#000080", "gray": "#808080",
    "saddlebrown": "#8b4513", "paleturquoise": "#afeeee", "mistyrose": "#ffe4e1",
    "indigo": "#4b0082",
}
SKIPPED_KINDS = ("labels", "members", "comments", "attachments", "swimlanes")


def fail(message: str) -> None:
    print(f"wekan_import: {message}", file=sys.stderr)
    sys.exit(1)


def color_of(name: str | None, what: str, warnings: list[str]) -> str:
    if name in WEKAN_COLORS:
        return WEKAN_COLORS[name]
    warnings.append(f"unknown colour {name!r} for {what}, using {UNKNOWN_COLOR}")
    return UNKNOWN_COLOR


def by_sort(items: list[dict]) -> list[dict]:
    """WeKan order: `sort` as a number (a missing value sorts last)."""
    return sorted(items, key=lambda item: (item.get("sort") is None, item.get("sort") or 0))


def local_date(stamp: str | None) -> str | None:
    """A WeKan UTC time stamp as the local date (`YYYY-MM-DD`)."""
    if not stamp:
        return None
    return datetime.fromisoformat(stamp).astimezone().date().isoformat()


def unique(name: str, taken: set[str]) -> str:
    result, n = name, 2
    while result in taken:
        result = f"{name} ({n})"
        n += 1
    taken.add(result)
    return result


def text(value) -> str:
    return "" if value is None else str(value)


def convert(export: dict, files, store, now: str) -> tuple[dict, dict, dict, list[str], dict]:
    """The MeKan data for an export: config, columns, cards by place, warnings, counts."""
    warnings: list[str] = []
    used: set[str] = set()

    def new_id() -> str:
        card_id = store.new_id(lambda i: i in used)
        used.add(card_id)
        return card_id

    # Lists: active lists that are not storage areas become columns, in WeKan order.
    lists = {lst["_id"]: lst for lst in export.get("lists", [])}
    columns = []
    column_of_list: dict[str, dict] = {}
    area_of_list: dict[str, str] = {}
    for lst in by_sort(list(lists.values())):
        if lst.get("archived"):
            continue  # archived lists do not become columns
        if lst.get("title") in AREA_LISTS:
            area_of_list[lst["_id"]] = AREA_LISTS[lst["title"]]
            continue
        color = (color_of(lst["color"], f"list {lst.get('title')!r}", warnings)
                 if lst.get("color") else DEFAULT_COLUMN_COLOR)
        column = {"id": new_id(), "name": text(lst.get("title")).strip() or "Column",
                  "color": color, "cards": []}
        columns.append(column)
        column_of_list[lst["_id"]] = column
    if not columns:
        fail("the export has no active list that can become a column")

    # Categories: one per card colour name.
    categories = [{"id": "default", "name": "default", "color": "#ffffff"}]
    category_of_color: dict[str, str] = {}
    for card in export.get("cards", []):
        name = card.get("color")
        if name and name not in category_of_color:
            category_of_color[name] = new_id()
            categories.append({"id": category_of_color[name], "name": name,
                               "color": color_of(name, "card colours", warnings)})

    # Checklists and their items, per card.
    items_of: dict[str, list[dict]] = {}
    for item in export.get("checklistItems", []):
        items_of.setdefault(item.get("checklistId"), []).append(item)
    checklists_of: dict[str, list[dict]] = {}
    for checklist in export.get("checklists", []):
        checklists_of.setdefault(checklist.get("cardId"), []).append(checklist)

    # Custom fields: only text definitions are imported.
    definitions = []
    skipped_definitions = 0
    for definition in export.get("customFields", []):
        if definition.get("type") == "text":
            definitions.append(definition)
        else:
            skipped_definitions += 1
            warnings.append(f"custom field {definition.get('name')!r} of type "
                            f"{definition.get('type')!r} skipped")
    custom_values = 0

    cards = {"board": {}, **{area: {} for area in AREA_LISTS.values()}}
    for wekan in by_sort(export.get("cards", [])):
        fields = []
        names: set[str] = set()
        for checklist in by_sort(checklists_of.get(wekan["_id"], [])):
            items = [{"text": text(i.get("title")), "done": bool(i.get("isFinished"))}
                     for i in by_sort(items_of.get(checklist["_id"], []))]
            fields.append({"type": "checklist",
                           "name": unique(text(checklist.get("title")).strip() or "Checklist", names),
                           "items": items})
        values = {v.get("_id"): v.get("value") for v in wekan.get("customFields") or []}
        for definition in definitions:
            value = values.get(definition["_id"])
            if value is None or not str(value).strip():
                continue
            fields.append({"type": "text",
                           "name": unique(text(definition.get("name")).strip() or "Field", names),
                           "text": str(value)})
            custom_values += 1

        if wekan.get("archived"):
            place = "archive"
        elif wekan.get("listId") in area_of_list:
            place = area_of_list[wekan["listId"]]
        else:
            place = "board"

        created = wekan.get("createdAt")
        card = {
            "id": new_id(),
            "title": text(wekan.get("title")),
            "category": category_of_color.get(wekan.get("color"), "default"),
            "due": local_date(wekan.get("dueAt")),
            "end": local_date(wekan.get("endAt")),
            "description": text(wekan.get("description")),
            "fields": fields,
            "created": files.utc_stamp(datetime.fromisoformat(created)) if created else now,
            "moved_on": None,
        }
        if place == "board":
            column = column_of_list.get(wekan.get("listId"))
            if column is None:
                column = columns[0]
                warnings.append(f"card {text(wekan.get('title'))[:60]!r}: its list is missing "
                                f"or archived, put into the first column")
            column["cards"].append(card["id"])
        else:
            stamp = (wekan.get("archivedAt") or wekan.get("dateLastActivity")
                     or wekan.get("modifiedAt"))
            card["moved_on"] = files.utc_stamp(datetime.fromisoformat(stamp)) if stamp else now
        cards[place][card["id"]] = card

    config = {"schema": 1, "title": "WeKan import", "date_format": "YYYY-MM-DD",
              "categories": categories, "template": []}
    counts = {kind: len(export.get(kind) or []) for kind in SKIPPED_KINDS}
    counts["custom field values"] = custom_values
    counts["skipped custom field definitions"] = skipped_definitions
    return config, {"schema": 1, "columns": columns}, cards, warnings, counts


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__.strip().splitlines()[2], file=sys.stderr)
        return 1
    os.umask(0o077)
    if not hasattr(yaml, "CSafeLoader") or not hasattr(yaml, "CSafeDumper"):
        fail("PyYAML without libyaml bindings: install python314-PyYAML from Tumbleweed")
    import files  # needs libyaml, so only after the check above
    import store

    export_path, target = Path(argv[0]), Path(argv[1])
    existing = [name for name in ("config.yaml", "columns.yaml", "cards", *store.AREAS)
                if (target / name).exists()]
    if existing:
        fail(f"{target} already holds MeKan data ({', '.join(existing)}); use an empty directory")
    try:
        export = json.loads(export_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        fail(f"cannot read {export_path}: {e}")
    if not isinstance(export, dict):
        fail(f"{export_path} is not a WeKan board export")

    config, columns, cards, warnings, counts = convert(
        export, files, store, files.utc_stamp(datetime.now(UTC)))

    target.mkdir(parents=True, exist_ok=True)
    for place, by_id in cards.items():
        directory = target / ("cards" if place == "board" else place)
        directory.mkdir(exist_ok=True)
        for card_id, card in by_id.items():
            files.write_yaml(directory / f"{card_id}.yaml", card)
    files.write_yaml(target / "columns.yaml", columns)
    files.write_yaml(target / "config.yaml", config)

    for warning in warnings:
        print(f"warning: {warning}")
    print(f"Imported into {target}:")
    for column in columns["columns"]:
        print(f"  column {column['name']!r}: {len(column['cards'])} cards")
    for area in store.AREAS:
        print(f"  area {area}: {len(cards[area])} cards")
    print(f"  categories: {', '.join(c['name'] for c in config['categories'])}")
    print(f"  custom field values imported: {counts.pop('custom field values')}")
    print("  not imported: " + ", ".join(f"{n} {kind}" for kind, n in counts.items()))

    # Check the result the way MeKan will read it.
    result = store.Store.open(target)
    result.load_areas()
    if result.repairs or result.broken_count:
        print("Import bug: MeKan had to repair the result:", file=sys.stderr)
        for repair in result.repairs:
            print(f"  {repair}", file=sys.stderr)
        print(f"  files set aside: {result.broken_count}", file=sys.stderr)
        return 1
    print("Check passed: MeKan opens the result without repairs.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
