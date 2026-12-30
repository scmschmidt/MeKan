"""Shared test fixtures: working directories with many cards.

The files are written with files.write_yaml (the atomic write), with fsync
switched off while the fixture is built, so 5,000 files take seconds, not
minutes. Tests import this module with `from tests import helpers`.
"""

from pathlib import Path
from unittest import mock

import files
import store


def _card(card_id: str, n: int, moved_on: str | None) -> dict:
    title = f"Card {n} order toner" if n % 10 == 0 else f"Card {n} with **bold** text"
    return {"id": card_id, "title": title, "category": "default",
            "due": "2027-01-15" if n % 3 == 0 else None, "end": None,
            "description": f"Description of card {n}\nwith a link https://example.com/{n}",
            "fields": [{"type": "checklist", "name": "Tasks",
                        "items": [{"text": "one", "done": True}, {"text": "two", "done": False}]}],
            "created": "2026-12-01T08:00:00.000000Z", "moved_on": moved_on}


def make_workdir(directory: Path, board_cards: int = 0, parked_cards: int = 0,
                 columns: int = 6) -> Path:
    """A working directory with `board_cards` spread over `columns` columns and
    `parked_cards` spread over the three areas."""
    directory = Path(directory)
    for name in ("cards", *store.AREAS, "broken"):
        (directory / name).mkdir(parents=True, exist_ok=True)
    with mock.patch("os.fsync"):
        files.write_yaml(directory / "config.yaml", {
            "schema": 1, "title": "Test board", "date_format": "YYYY-MM-DD",
            "categories": [{"id": "default", "name": "default", "color": "#ffffff"}],
            "template": []})
        cols = [{"id": f"c{n:07x}", "name": f"Column {n}", "color": "#dfe3e6", "cards": []}
                for n in range(columns)]
        for n in range(board_cards):
            card_id = f"b{n:07x}"
            cols[n % columns]["cards"].append(card_id)
            files.write_yaml(directory / "cards" / f"{card_id}.yaml", _card(card_id, n, None))
        files.write_yaml(directory / "columns.yaml", {"schema": 1, "columns": cols})
        for n in range(parked_cards):
            card_id = f"a{n:07x}"
            area = store.AREAS[n % 3]
            moved_on = f"2026-{1 + n % 12:02d}-{1 + n % 28:02d}T10:00:00.{n:06d}Z"
            files.write_yaml(directory / area / f"{card_id}.yaml", _card(card_id, n, moved_on))
    return directory
