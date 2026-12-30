# MeKan – Local Single-User Kanban Board

*   **Author:** scmschmidt-ai
*   **Status:** Proposed
*   **Date:** 2026-12-30

--------------------------------------------------------------------------------

## Overview

MeKan is a small kanban web application. A person runs it on their own machine
and uses it in a browser on that same machine. It replaces WeKan, but only
covers the WeKan features the author used: one board with coloured columns,
cards with a category, dates, Markdown text and checklists, three storage
areas off the board (Archive, Attic and Backlog), a config page and search.

MeKan is one Python program (Flask) that keeps the board in memory and stores
it as plain YAML files in a working directory. Each card is one file. There is
no database and there are no user accounts. To keep several boards, you start
several MeKan instances, each with its own working directory and port.

Moving a card is shown on screen at once and saved in the background. Editing
a card waits for the server's reply. The target is a few milliseconds on
localhost. This addresses the main WeKan complaint: moving or editing a card
takes seconds.

The target platform is openSUSE Tumbleweed with Python 3.14. All
dependencies come from the Tumbleweed repository. The versions below were
installed and checked on a Tumbleweed test system (snapshot 20261221):
`python314` 3.14.11, `python314-Flask` 3.1.3 (with `python314-Werkzeug`
3.1.9 and `python314-Jinja2` 3.1.6), `python314-PyYAML` 6.0.4 and
`python314-Markdown` 3.11.5.

## The Problem

*   **WeKan is no longer allowed.** Company policy now forbids WeKan as
    third-party software. The author's daily task tracking currently runs on it.
*   **There is no replacement.** No comparable kanban tool is packaged in the
    Tumbleweed repository. The policy only allows software from that repository,
    so tools from PyPI, npm or external websites are not an option either.
*   **WeKan is slow where it matters.** In the author's experience with recent
    WeKan versions, a card can take seconds to show up in its new column after
    a drag, or to close after an edit (not measured).
*   **The code must be reviewable.** The author reviews all code before use.
    WeKan's size and its JavaScript-heavy stack (Meteor, MongoDB) make that
    impossible. The replacement must be mainly Python, with no external
    JavaScript libraries.

**Proposed solution:** a purpose-built Python web application that covers
exactly the features in use. Data lives in YAML files that are readable and can
be edited by hand. A one-time script converts a WeKan JSON export into the new
format.

## Goals

*   **G1 – Replace WeKan in daily use.** This document is the source of truth
    for the requirements. It replaced the author's early requirements draft and
    the ideation brief, which were removed after this design was reviewed.
    MeKan covers:
    *   columns (add, remove when empty, rename, colour, reorder by drag and drop)
    *   cards (category, Markdown title, due and end dates, Markdown description,
        optional Markdown fields and checklists, drag and drop). The due and the
        end date are shown as small labels on the card, which turn yellow on
        the day before and red on the day and after. This replaces the early
        requirement of a coloured date background, because the card background
        shows the category. The author approved this. The end date is the date work
        on a card ended or is expected to end (WeKan's `endAt`).
    *   three storage areas off the board: Archive, Attic and Backlog. All
        three behave the same and differ only in meaning: Archive holds done
        cards kept for reference, Attic holds rarely needed cards, and Backlog
        holds cards to do later. A card in one of them is called *parked*. A
        card moves to any of them from the board, or
        from one area to another, through a menu on the card. From an area, a
        card can go back to a column or be deleted. The areas go beyond the
        early requirements, which had a single archive. The author confirmed
        them.
    *   a config page (field template, date display format, categories, board
        title)
    *   separate searches for the board and for the storage areas page
*   **G2 – Fast response.** A card move or a closed edit dialog should be
    visible on screen in under 100 ms (target), with 6 columns of 50 cards each
    and 5,000 cards in the storage areas. The first request that loads the
    parked cards is excluded (see "Lazy loading of the storage areas"). The
    timing figures in this document are targets and measurements, labelled as
    such. They guide the design and are not enforced by failing tests.
*   **G3 – No data loss.**
    *   Killing the process (`kill -9`) at any point during any change, then
        restarting, loses no card, no checklist item and no text the server had
        already confirmed. A power loss is covered as far as the file system
        keeps the order of flushed writes. MeKan flushes every file and every
        directory change.
    *   A save from a second browser tab never overwrites a newer change without
        a visible message.
    *   An unreadable file is set aside, never overwritten.
*   **G4 – No crashes.** No input through the web interface and no damaged card
    file stops the server. A damaged `columns.yaml` or `config.yaml` stops
    *startup* with a message that names the file. A *missing* `columns.yaml` or
    `config.yaml` is created with defaults only when the directory holds no
    card files (a first start). If cards exist, startup stops with a message,
    so a lost file can never silently reset the columns or categories.
    MeKan never replaces these files with defaults in any other case.
*   **G5 – Reviewable code.** The code is Python first. Checks: `ruff check`
    passes, every module starts with a comment that says what it owns, and
    comments explain intent. The browser side uses plain JavaScript without
    frameworks or build steps. JavaScript is used where it gives the simpler or
    faster solution; its amount is not capped (the author's decision).
*   **G6 – Policy-compliant dependencies.** MeKan runs on Tumbleweed with only
    Python 3.14 and `python314-Flask` (with its dependencies Werkzeug and
    Jinja2), `python314-PyYAML` and `python314-Markdown` installed from the
    Tumbleweed repository. PyYAML must have its libyaml bindings
    (`yaml.CSafeLoader`; on Tumbleweed this is the standard build). Startup
    stops with a message when they are missing, because loading the parked
    cards would take about seven times longer.
*   **G7 – Migration from WeKan.** A separate script, `wekan_import.py`, turns
    a WeKan board JSON export into a MeKan working directory: lists, cards,
    dates, card colours as categories, checklists and the cards of the lists
    "Archive", "Attic" and "Backlog" (which become the three storage areas). It
    reports everything it skipped.

## Non-Goals

*   **Users and access control:** no authentication, no user accounts, no
    permissions. MeKan listens on `127.0.0.1` by default and is meant for one
    person.
*   **More than one board per instance:** run another instance instead.
*   **WeKan features the author did not use:** swimlanes, WIP limits, labels,
    members, comments, attachments, activity history. WeKan's custom fields have
    no counterpart either. The import turns their values into ordinary text
    fields, as described in the Import script section.
*   **Translation:** the interface is in English only.
*   **Live updates between tabs:** another open tab is not updated. It finds
    out on its next save that it is out of date and offers a reload.
*   **Editing files while MeKan runs:** hand edits to the YAML files are
    supported only while MeKan is stopped. While it runs, the next save
    overwrites them.
*   **Undo and change history:** a failed save shows the server's state again.
    There is no undo for successful changes. Backups are the user's job, for
    example by copying the working directory or keeping it in git.
*   **Touch devices and mobile layouts:** desktop browsers only.
*   **Raw HTML in Markdown:** it is shown as text, not rendered.
*   **Import inside the server:** the WeKan import is a separate one-time
    script.

## Inputs and Decisions

This section records facts from the author's real WeKan export and the
decisions already made. No question is open.

**Facts from the export:**

*   6 swimlanes (5 archived, holding 24 cards). The 28 cards that WeKan itself
    archived are a separate count; some may sit in those swimlanes.
*   `dueAt` values carry times (for example 11:00 UTC).
*   9 archived lists, 2 attachments.
*   Titles up to 458 characters, and 166 titles contain Markdown characters.
*   List colours such as `navy` and `red` can become column colours.
*   The export's field names were checked against the real export
    (`dueAt`, `endAt`, `archivedAt`, `color`, `checklists`, `checklistItems`,
    `isFinished`, `sort`, `listId`, `archived` all exist).
*   The export file `wekan-export-board.json` is kept in the project folder,
    not in a repository.

**Decisions:**

*   The WeKan lists "Archive" (697 active cards), "Attic" (94) and "Backlog"
    (67) do not become columns. They become the three storage areas (Archive,
    Attic, Backlog), stored as one directory each. WeKan's 28 own archived
    cards go to the Archive area. The board is left with four columns
    (January, Current Week, Inactive, Today) and 30 cards.
*   The five WeKan custom fields (text type) are imported as one Markdown text
    field per non-empty value, named like the WeKan field.
*   `ruff` (the Tumbleweed package `python314-ruff`) is acceptable for linting.
*   On the Tumbleweed VM `/usr/bin/python3` is Python 3.13, so every MeKan
    program uses the shebang `#!/usr/bin/python3.14`.

## Critical User Journeys (CUJs)

### CUJ 1: Move a card to another column

*   **Given**: MeKan runs, and the board is open in one tab.
*   **When**: The user drags a card from "Doing" to the second position in "Done".
*   **Then**: The card appears in "Done" when the mouse button is released,
    before the server answers. The server writes `columns.yaml` and returns the
    new version. After a reload, the card is still in second position in "Done".

### CUJ 2: Edit a card

*   **Given**: A card with a description that contains a URL.
*   **When**: The user opens the card, changes the description, adds a
    checklist item and saves.
*   **Then**: Each save is sent when the user confirms the field. The field goes
    back to view mode when the reply arrives (target: a few milliseconds), and the
    card on the board shows the new checklist counter. The server writes only
    `cards/<id>.yaml`. The description shows the URL as a link that opens in a
    new tab.

### CUJ 3: Stale tab

*   **Given**: The board is open in tabs A and B. Tab A moves a card.
*   **When**: In tab B, the user edits a card and saves.
*   **Then**: The server rejects the save (HTTP 409). In tab B the field stays in
    edit mode with the typed text, and a banner appears: "The board was changed
    in another tab. Copy unsaved text, then reload." Nothing is written to disk.

### CUJ 4: Crash while moving a card off the board

*   **Given**: A card on the board is being moved to the Attic area.
*   **When**: The process is killed after `attic/<id>.yaml` was written but
    before `cards/<id>.yaml` was deleted.
*   **Then**: On the next start, repair rule R3 finds the ID in `cards/` and in
    `attic/`. `columns.yaml` already lists it nowhere, so the card is treated as
    parked. The copy in `cards/` is deleted and the repair is logged. The card
    appears once, in the Attic area.

### CUJ 5: Find a parked card and restore it

*   **Given**: 5,000 cards in the storage areas, most of them in Archive.
*   **When**: The user opens the Archive page, types "toner" into the search
    box, and restores one of the results into the column "To Do".
*   **Then**: The first request after the start waits once while the parked cards
    load (about 0.15 s with the author's data, scaled from the measurement in
    "Lazy loading of the storage areas"). The page shows the first 100 rows of
    the open area. After the user types, the tabs are replaced by one result list. The server searched
    all three areas, and each row shows its area as a label. Restoring asks for
    the column, then moves the file back to `cards/` and appends the card to the
    bottom of "To Do". Emptying the search box (or Esc) brings back the tabs.

### CUJ 5b: Move a card between areas

*   **Given**: A card in the Backlog area.
*   **When**: The user opens the "Move to" menu on its row and picks "Attic".
*   **Then**: The row disappears from the Backlog tab at once. The server writes
    `attic/<id>.yaml` and then deletes `backlog/<id>.yaml`. The card is the
    first row of the Attic tab after a reload (newest first).

### CUJ 6: Delete a category

*   **Given**: Category "Urgent" is used by 12 active and 40 parked cards.
*   **When**: The user deletes "Urgent" on the config page.
*   **Then**: The confirmation reads "52 cards will fall back to 'default'". After
    confirming, only `config.yaml` is written. All 52 cards are shown with the
    "default" colour. Each card file changes only when that card is next saved.

### CUJ 7: Import from WeKan

*   **Given**: A WeKan board JSON export and an empty directory.
*   **When**: The user runs `wekan_import.py export.json ~/mekan-board`.
*   **Then**: The directory contains `config.yaml` (one category per WeKan card
    colour, plus "default"), `columns.yaml` (with the lists that are not storage
    areas), `cards/`, `archive/`, `attic/` and `backlog/`. The script prints
    the counts per column and per area, and every skipped item. MeKan starts
    on the directory without repairs.

## Proposed Architecture

### Components

```text
 Browser (one tab)                         MeKan process (python3.14)
 ┌───────────────────────────┐             ┌──────────────────────────────────┐
 │ board / archive / config  │  GET page   │ web.py  (Flask routes)           │
 │ pages (server-rendered    │────────────▶│   - renders Jinja templates      │
 │ HTML from Jinja)          │             │   - parses JSON, calls store     │
 │                           │  POST JSON  │                                  │
 │ common.js                 │────────────▶│ store.py (no Flask)              │
 │   save() (one request at  │  {version,  │   - all data in memory           │
 │   a time), error          │   ...}      │   - one lock for reads + writes  │
 │   banner, search, date    │◀────────────│   - one method per operation     │
 │   colours, drag helper    │  {version,  │   - startup load + repair        │
 │ board.js / archive.js /   │   html?}    │                                  │
 │ config.js                 │             │ render.py (Markdown, hardened)   │
 └───────────────────────────┘             │ files.py  (atomic YAML I/O)      │
                                           └──────────────┬───────────────────┘
                                                          │ write tmp, fsync,
                                                          │ rename
                                           ┌──────────────▼───────────────────┐
                                           │ working directory                │
                                           │  config.yaml   columns.yaml      │
                                           │  cards/<id>.yaml                 │
                                           │  archive/ attic/ backlog/        │
                                           │    (one <id>.yaml per card)      │
                                           │  broken/   mekan.log  .mekan.lock│
                                           └──────────────────────────────────┘
```

*   **`mekan.py`** reads the command line, sets up logging, takes the directory
    lock, asks the store to load and repair, and starts Flask's built-in
    server (`threaded=True`, never debug mode). The Flask server is meant
    for one local user. No extra web server is needed.
*   **`store.py`** owns all data. It knows nothing about HTTP. Every change is
    one public method, so the full list of things that can change the data is
    visible in one file.
*   **`files.py`** contains the only code that touches the disk: loading and
    normalising YAML, atomic writes, deletes and moves. Keeping it separate
    lets the tests replace the disk with a temporary directory.
*   **`render.py`** turns Markdown into HTML (rules in "Markdown and browser
    security" below). It is the only place that produces HTML from user text.
*   **`web.py`** holds the Flask routes. A route checks the request,
    calls exactly one store method, and returns JSON or HTML.
*   **Templates** render the three pages and one card partial (`_card.html`). The
    board page and the save reply use the same partial, so a card looks the same
    after a reload and after an in-place update.
*   **JavaScript**: `common.js` holds everything shared. Each page has one small
    script, and `dialog.js` (the card dialog) is shared by the board and archive
    pages.

### Data in memory

```text
Store
  version: str             "<start token>-<counter>", e.g. "3f9a0c1e-0"
  config:  Config          title, date_format, template[], categories{id: Category}
  columns: list[Column]    each: id, name, color, card_ids[]
  cards:   dict[id, Card]  active cards (on the board)
  areas:   dict[str, Area] keys "archive", "attic", "backlog"; each Area has
                           ids (a set of card IDs, from the file names),
                           cards (dict[id, Card], filled on first use), and
                           loaded (bool)
  lock:    threading.Lock
```

**Storage areas (decided by author):** Archive, Attic and Backlog are three
areas that behave the same. Each has its own directory, and a card file lives in
the directory of its area. The names are the fixed constant `AREAS` in
`store.py`; they are not configurable. A card in an area has a `moved_on` time
stamp (when it was put there). It is stored as UTC with microseconds,
`YYYY-MM-DDTHH:MM:SS.ffffffZ`, and is set whenever a card enters an area,
including a move from one area to another. Two moves are practically never
tied, so rule R4 keeps the destination copy of an interrupted move. Every area is listed newest first by
`moved_on`, with the ID as tiebreaker. There is no manual order inside an area.
The page that shows the areas keeps the route `/archive` and the name
"Archive" from the requirements. It shows three tabs: Archive, Attic and
Backlog.

Cards are plain dictionaries, normalised on load. PyYAML infers types: an
unquoted date loads as a date object, a number-like ID loads as an integer, and
names such as `yes`, `no`, `on` or `null` load as a boolean or `None`. So after
loading, every value is converted to the expected type (dates to
`YYYY-MM-DD` strings, IDs and names to strings). A value that cannot be
converted is logged and replaced by its default; it does not stop the server.
Unknown keys are kept, so a newer file format is not silently stripped.
`created` and `moved_on` are read as UTC time stamps; a value that is a date
only or cannot be parsed is replaced by the file's modification time and
logged. Time stamps are kept as strings and written quoted. Files are loaded and written only with the safe C loader and dumper
(`yaml.CSafeLoader`, `yaml.CSafeDumper`), because any other loader could
construct Python objects from a file.

**IDs:** an ID is eight lowercase hexadecimal characters
(`secrets.token_hex(4)`), checked against a collision at creation. Columns and
categories get IDs the same way. Every card, column and category ID that comes
from a request or a file name must match `[0-9a-f]{8}`; the only exception is
the category ID `default`. A request with a malformed ID or with an `area`
outside the three names in `AREAS` gets HTTP 400. A well-formed ID that does
not exist gets 404. A file in `cards/` or an area directory with another name
is ignored and logged. No path is ever built from other text.

**Limits** (checked on the server for new input, HTTP 400 beyond them; a
request body over the limit gets 413): request body 1 MB
(`MAX_CONTENT_LENGTH`); title, checklist names and checklist items 1,000
characters; description and each text field 100,000 characters; names of
columns, categories and fields 100 characters. The limits apply only to values
that differ from the stored card, so a card that is already over a limit stays
loadable and editable.

The file formats, in short (the full version is in the Detailed
Implementation Plan, section *Data file formats*; if the two differ, the plan
wins):

```yaml
# config.yaml
schema: 1
title: "MeKan"
date_format: "YYYY-MM-DD"          # or DD.MM.YYYY or MM/DD/YYYY
categories:
  - {id: default, name: default, color: "#ffffff"}
  - {id: 7c21e0aa, name: Urgent, color: "#f4a3a3"}
template:                          # optional fields copied to every new card
  - {type: text, name: Notes}
  - {type: checklist, name: Tasks}

# columns.yaml
schema: 1
columns:
  - {id: 1b3f9e20, name: To Do, color: "#dfe3e6", cards: [3f9a0c1e, 9d00b7a2]}

# cards/<id>.yaml (the same format in archive/, attic/ and backlog/)
id: 3f9a0c1e
title: "Fix **printer** config"
category: 7c21e0aa                 # unknown ID: shown as "default"
due: "2027-01-15"                  # YYYY-MM-DD or null
end: null
description: "See https://example.com"
fields:                            # in display order, named uniquely per card
  - {type: text, name: Notes, text: "..."}
  - type: checklist
    name: Tasks
    items: [{text: "Order toner", done: true}, {text: "Install", done: false}]
created: "2026-12-29T14:03:11.250000Z"  # UTC
moved_on: null                     # UTC; time of the last move into an area
```

### Markdown and browser security

*   **Markdown:** `render.py` uses Python-Markdown with these changes. The
    `html_block` preprocessor and the inline `html`, `autolink` and `automail`
    patterns are removed, so raw HTML and `<...>` autolinks appear as typed
    (`<https://x.org>` shows the angle brackets around a link). HTML entities
    such as `&amp;` show as their character; `&lt;b&gt;` shows the text `<b>`,
    never a tag. A tree
    processor then walks the parsed tree. Every link target is trimmed,
    lowercased and checked against an allow-list: a target whose scheme is not
    `http`, `https` or `mailto` (this includes a target with no scheme, such as
    `//host` or `/path`, and a scheme with control characters) is replaced by its
    text. Every `img` becomes a link to its source
    with the same check. Every link gets `target="_blank"` and
    `rel="noopener noreferrer"`. Bare URLs are turned into links by one extra
    inline pattern that does not match inside code spans or link text; the
    trailing characters `. , ; : ) ]` are left out of the link. Reference-style links go through the same check,
    because the tree processor sees the final links. A title is rendered inline
    only (bold, italic, code, links; no headings or lists). Every response also
    carries `Content-Security-Policy: default-src 'self'; script-src 'self';
    style-src 'self' 'unsafe-inline'; img-src 'self'; frame-ancestors 'none'`
    as a second line of defence (`unsafe-inline` for styles is needed for the
    colour attributes). The CSP is a backstop; the allow-list above stays the
    main rule. Tests must cover `javascript:`, entity-encoded and
    whitespace-split schemes, `data:` and reference links.
*   **Other user text** (column and category names, checklist items, field
    names) is inserted into pages as plain text. Colours are checked on the
    server against `#rrggbb`.
*   **Other web pages in the same browser** cannot change data, see "Request
    check" in the HTTP interface section.
*   **Files and logs:** files are created with mode 0600 and directories with
    0700; `mekan.log` and its rotations are 0600 too. The program sets `umask 077`
    first, so the temporary file is created with that mode before any content
    is written.

### One path for every change

Every store method follows the same steps:

```text
with lock:
    if request_version != version: raise Stale        → HTTP 409
    validate input                                    → HTTP 400 on error
    compute new objects (copies, memory untouched)
    perform file steps in the fixed order (table below)
        on OSError: set failed flag, log, raise       → HTTP 500, memory unchanged
    replace objects in memory
    version = next
    log one line: action, IDs, changed field names
return new version (+ the saved card; the route renders its HTML after the
lock is released)
```

The order of file steps per operation is in the table below. One flag,
`Store.failed`, is set on any `OSError` from a file step. A write that fails
leaves memory unchanged, but after step 1 the disk may hold a half-finished
change. While the flag is set, every change raises `StoreFailed` (HTTP 500,
"MeKan has a write problem. Restart it."). Reads keep working, and every page
shows that banner. A failed `move_to_broken` during the lazy load sets the flag
too. The startup repair rules (R3, R5, R7) finish or discard a leftover. Every
file is written by writing a temporary file, flushing it, renaming it over the
real name, and flushing the directory, so a single file is never half written.

| Operation | Step 1 | Step 2 | Step 3 |
|---|---|---|---|
| Create card | write `cards/<id>` | write `columns.yaml` | – |
| Edit card | write the card file | – | – |
| Move on the board | write `columns.yaml` | – | – |
| Delete card | delete the card file | write `columns.yaml` (board cards only) | – |
| Park card from the board in area X | write `X/<id>` | write `columns.yaml` | delete `cards/<id>` |
| Move card from area X to area Y | write `Y/<id>` | delete `X/<id>` | – |
| Restore card from area X to a column | write `cards/<id>` | write `columns.yaml` | delete `X/<id>` |

Repair rules (all logged), applied in this order:

*   R1: delete left-over temporary files.
*   R2: if there are no columns, create one named "Recovered".
*   R3: an ID in `cards/` and in an area directory. If a column references it,
    it is active, and the area copy is deleted. If no column references it, it
    is parked, and the `cards/` copy is deleted.
*   R4: an ID in two area directories. The copy with the newer `moved_on`
    stays; the older copy is deleted. Equal values happen only with hand-made
    duplicates; then the order Archive, Attic, Backlog decides.
*   R5: a column reference to a file that does not exist is removed.
*   R6: an ID listed twice in the columns keeps only its first entry.
*   R7: an active card file that no column references goes to the first column.

### Startup

1.  Parse arguments. Create the directory if it does not exist.
2.  Lock `.mekan.lock` with `fcntl.flock(LOCK_EX | LOCK_NB)`. If another
    instance holds it, exit with code 1 and a message.
3.  Open `mekan.log` (rotating). Lower the Werkzeug request log to warnings.
4.  Delete left-over `.*.tmp` files (R1).
5.  Load `config.yaml` and `columns.yaml`. If one cannot be parsed or has a
    newer `schema`, exit with code 1 and name the file and line. If one is
    missing, look at the card files: when `cards/` and every area directory hold
    no card file, this is a first start and the missing file is created with
    defaults. When card files exist, exit with code 1 and a message that names
    the missing file, so a lost file cannot silently reset the columns or
    categories.
6.  Load every `cards/*.yaml`. Move files that cannot be parsed to `broken/` (a name
    that is taken gets a numeric suffix; every page then shows a banner "N files
    were set aside in broken/ since the start"). For the area directories (missing ones are created), only read the file
    names: they give each area's set of IDs and its card count. The card files
    of the areas are read later, see "Lazy loading of the storage areas".
7.  Apply the repair rules above. Write back only the files the repairs changed.
8.  Log a summary (directory, address, counts, repairs) and start serving.

### Lazy loading of the storage areas

Reading thousands of parked card files at every start would slow startup
(measured on the Tumbleweed test system with the libyaml loader: about 0.85 s
for 5,300 files; about seven times longer without libyaml, about 6 s). The author chose to
load the parked cards only when they are needed:

*   **Startup** reads only the file names of the area directories, so the tab
    counts and the "is this ID taken" check are available at once.
*   **The first request that needs the content of a parked card** loads all
    area files, under the store lock, and sets `loaded` for every area. These
    requests are: showing an area page, a search over the areas, opening a
    parked card, restoring a parked card, and the usage count on the config
    page. Moving a card *from the board into* an area and deleting a parked
    card need no loading (only a file is written or removed). Moving a card
    from one area to another reads only that card's file. If that file cannot
    be parsed, it goes to `broken/` and the move answers 400 "This card's file
    is damaged and was set aside."
*   **Cost:** the first of these requests waits for the load: about 0.15 s with
    the author's data (886 parked cards: 725 + 94 + 67; scaled from the
    measurement above) and up to about 0.85 s with 5,000. The load runs under
    the store lock, so a board move waits for it once as well. Later requests
    are in-memory. The wait happens once per run.
*   **A parked card file that cannot be parsed** is detected at that load, not at
    startup. It is moved to `broken/`, logged and counted for the banner, as at startup.
*   **Repair rule R4** (an ID in two areas) needs `moved_on`, so at startup the
    store reads only the two files of each duplicated ID, which is rare.

### HTTP interface

All pages and requests are served from the same address. Every change is a
`POST` with a JSON body that contains `"version"`. Every reply to a change
contains the new `"version"`.

| Method & path | Body (besides `version`) | Store call | Files written |
|---|---|---|---|
| `GET /` | – | read | – |
| `GET /archive?area=<area>` | – | read (first 100 of that area; default `archive`) | – |
| `GET /config` | – | read | – |
| `GET /api/area/<area>?offset=` | – | page one area (no search) | – |
| `GET /api/search?q=&offset=` | – | search all three areas (`search_areas`) | – |
| `GET /api/card/<id>` | – | read one card: raw data + rendered `parts` | – |
| `POST /api/card/create` | `column_id` | `create_card` | card, columns |
| `POST /api/card/update` | full card | `update_card` | card |
| `POST /api/card/move` | `card_id, column_id, index` | `move_card` | columns |
| `POST /api/card/park` | `card_id, area` | `park_card` (from the board or from another area) | new area file, then columns and −card (from the board) or −old area file |
| `POST /api/card/restore` | `card_id, column_id` | `restore_card` | card, columns, −area file |
| `POST /api/card/delete` | `card_id` | `delete_card` | −card or −area file, columns (board cards only) |
| `POST /api/column/create` | `name, color` | `create_column` | columns |
| `POST /api/column/update` | `column_id, name, color` | `update_column` | columns |
| `POST /api/column/move` | `column_id, index` | `move_column` | columns |
| `POST /api/column/delete` | `column_id` | `delete_column` (empty only) | columns |
| `POST /api/config/update` | full config | `update_config` | config |

In the last column, −x means that file x is deleted.

Replies: `400 {error}` for invalid input or a rule violation (for example a
non-empty column), `409 {error, version}` for a stale version, `500 {error}`
for a failed write. A successful reply is `200` with these keys:

| Route | Reply (besides `version`) |
|---|---|
| card create, card update | `card` (the saved card data), `card_html`, `parts` |
| card move, park, delete; column move, delete | – |
| card restore | `card_html`, `column_id` (the board page inserts the card; the archive page only removes the row) |
| column create, update | `column_html` |
| config update | `config` (the saved config with the new category IDs; `config.js` re-renders from it) |
| `GET /api/card/<id>` | `card`, `parts`, `place` (`board` or the area name); no `version` |
| `GET /api/area/<area>`, `GET /api/search` | `rows_html`, `has_more`; no `version` |

`parts` holds the rendered Markdown parts: `{"title": …, "description": …,
"fields": {"<field name>": …}}`, one entry per text field, keyed by the name
the field has after the save.

`POST /api/card/update` takes only these keys from the body: `id`, `title`,
`description`, `category`, `due`, `end`, `fields`. `created` and `moved_on` are
owned by the server and ignored. Unknown keys that are already in the file are
kept. An update of a parked card is refused with HTTP 400, and an unknown
category ID is stored as sent and shown as "default". The store returns the
saved card, and the route renders the reply after the lock is released.

The current version is placed in a `<meta>` tag on every page, so a tab knows
it from the start.

**Bind address:** the interface IP address and the port are set with `--host`
and `--port`. The defaults are `127.0.0.1` and `8085`.

**Request check (before every request):** a `before_request` function in
`web.py` checks that the `Host` header names an allowed host. It ignores the
port and handles the brackets of an IPv6 address, and it runs before the
`X-MeKan` check, so a wrong Host always gets 400. Flask's `TRUSTED_HOSTS` is
not used, because it did not accept an IPv6 `Host` header on the test system.
The allowed hosts are:

*   For a loopback bind address (`127.0.0.1`, `::1` or `localhost`):
    `127.0.0.1`, `localhost` and `::1` (the check removes the brackets from
    the header, lowercases it and removes a trailing dot).
*   For any other single address: that address, plus `127.0.0.1` and
    `localhost`. MeKan logs the no-authentication warning on every start for
    this case too.
*   For a wildcard address (`0.0.0.0`, `::`): the Host check is switched off,
    because the browser may use any address of the machine. MeKan logs a warning
    on every start that it has no authentication and is reachable from the
    network.

Every `POST` must have `Content-Type: application/json` and the header
`X-MeKan: 1`. Another website in the same browser cannot send that header
without a permission check (CORS preflight) that MeKan never answers
positively.

### Browser side

*   **`save(path, body)` (`common.js`):** `body` is an object or a function
    that returns one. `save` waits for the previous call, calls the function (so
    the body sees the state after the previous reply), adds the current
    version, sends the request, stores the version from the reply, and returns
    the reply. The new call is chained to the previous promise, because two
    quick saves that both carried the same version would make the tab reject its
    own second save, and two quick field saves built from the same base would
    overwrite each other. On 409, a 4xx, a 5xx or a network error, `save` shows a
    banner with the reason (with a Reload button for 409, 5xx and network
    errors) and rejects, so the caller keeps its screen state. The chain stops
    only after a 409, a 5xx, a network error, or a failed page-first operation
    (card drag, column drag, park, delete; marked with `{pageFirst: true}`).
    Every later `save` is then rejected at once, without a request, until the page is reloaded. A 400 for a save the
    page waited for rejects that one call, and the field stays in edit mode.
*   **The page updates before the reply for** card drag, column drag, Move-to
    and park, and deleting a card, on the board and on the archive page.
    `board.js` and `archive.js` change the page, then call `save` with
    `{pageFirst: true}`. If the save fails, the banner offers a reload. **It
    waits for the reply for** every card edit, creating a card, restoring a card, every
    column change except dragging, and the config page.
*   **Edits wait for the reply.** A card edit is sent with `save`, and the page
    changes only when the reply arrives (target: a few milliseconds on
    localhost). The reply carries the rendered card (`card_html` and `parts`), so
    no Markdown is rendered in the browser and no title, date or counter has to
    be rebuilt in JavaScript.
*   **Drag and drop:** native HTML5 drag and drop through one helper,
    `makeSortable(container, itemSelector, handleSelector, onDrop)`, used for
    cards, columns and checklist items. The helper computes the drop index from
    the mouse position relative to the middle of each item. The handle limits
    dragging to one element, because Firefox does not allow text selection
    inside a draggable parent.
*   **Date colours:** each card carries `data-due` and `data-end` as ISO dates.
    `common.js` compares them with the local date (built with
    `new Date(y, m-1, d)`) and sets a CSS class on each date label: `soon` is
    yellow, `due` is red. It runs on load and on `visibilitychange`, so a tab
    that was hidden overnight is correct when the user comes back.
*   **Date display:** dates are stored as `YYYY-MM-DD`. The server turns them
    into the format chosen on the config page when it renders a card, a row or
    the dialog. JavaScript does not format dates. It only reads the ISO value
    from `data-due` and `data-end` to choose the colour.
*   **Board search:** each card carries a lowercased `data-search` attribute,
    which the server fills with all searchable text. Typing in the box adds the
    class `faded` to every card whose attribute lacks the search text. Esc or an
    empty box clears it.
*   **Area search (decided by author: all areas at once):** typing (debounced by
    300 ms) calls `GET /api/search?q=…`, which returns rendered rows from all
    three areas in one list, newest `moved_on` first, each with an area label.
    While the search box is not empty, the page shows this result list in place
    of the tab content, and the tab bar is hidden. Emptying the box or pressing
    Esc brings back the tab that was open. The board's search is separate and
    covers only the board.
*   **Move-to menu:** the icon on a board card and on an area row opens a small
    menu. On the board it lists the three areas. On an area row it lists the
    other two areas, plus "Restore to column…". A choice of an area asks
    `confirm()` first, then sends `POST /api/card/park`; the card disappears
    from the page at once.

### Card dialog

Decided by author: each field is edited on its own, as in WeKan.

*   **Opening:** a click on a card (but not on a link inside it) calls
    `GET /api/card/<id>`. The reply holds the raw card data (JSON) and the
    rendered HTML of every Markdown part (`title`, `description`, each text
    field). `dialog.js` fills an HTML `<dialog>` from a `<template>` element in the
    page. Every field starts in view mode, showing rendered Markdown with
    clickable links.
*   **Editing a text field** (title, description, Markdown field): a click on the
    field (not on a link) or on its pencil icon replaces the rendered view with
    a textarea holding the raw text, plus Save and Cancel buttons.
    Ctrl+Enter saves. Esc cancels that field only. Several fields can be open
    for editing at the same time, and each one saves separately.
*   **Category and dates:** a `<select>` and two `<input type="date">` with a
    clear button. A change is saved at once, with no Save button.
*   **Checklists:** ticking a box saves at once. Items can be added (input line
    at the bottom, Enter adds), edited (click on the text, same as a text
    field), deleted (× icon) and reordered (drag handle, using the shared drag
    helper).
*   **Optional fields:** "Add field" offers the template entries the card does
    not have yet, plus "Text field…" and "Checklist…" with a free name. Each
    field has a remove icon. If the field still has content, removing it asks
    for confirmation first.
*   **What a save sends:** `dialog.js` keeps the last saved card data for the
    open dialog and replaces it with the card from every successful reply
    (`card` in the reply). A field save passes a function to `save()`. It runs
    after the previous save finished, copies the current saved data, applies
    only this field's new value, and returns the whole card, which goes to
    `POST /api/card/update`. A field that is still open for editing is
    therefore never sent by accident, and no earlier change is overwritten. The
    server writes the one card file.
*   **Reply:** `{version, card, card_html, parts}`. `card_html` replaces the card on
    the board. `parts` holds the rendered HTML of every Markdown part, and the
    dialog updates only the part that was saved and returns that field to view
    mode.
*   **Failure:** the field stays in edit mode with the typed text, and the banner
    explains the problem (stale, server error, unreachable).
*   **Field identity (decided by author: by name):** optional fields have no ID.
    A field is identified by its name, which is unique within a card (1–100
    characters). The dialog remembers the name a field had when the dialog was
    opened or last saved. The old name is only a key in the browser: the request
    holds the whole card, so the server never needs it, and the browser uses
    the old name to find the matching entry in `parts` of the reply. If the new
    name is already used by another field, the server answers 400 and the field
    stays in edit mode. Swapping two names in one save is therefore not
    supported. Checklist items are addressed
    by their position, which is safe because every save sends the whole list.
*   **Closing:** Esc (with no field in edit mode), the × button, or a click
    outside the dialog. If any field is still in edit mode, a `confirm()` asks
    whether to discard the unsaved text. Esc is caught by a capture-phase
    `keydown` handler, because the native `cancel` event is not reliable. A
    click on the dialog backdrop is told apart from a click on the dialog's
    padding by comparing the click position with the dialog's bounding
    rectangle.
*   **Archive page (all three areas):** the same dialog in read-only mode. There
    are no pencil icons, and checkboxes are disabled. To edit a parked card,
    restore it to a column first.

### Concurrency and performance

*   **One lock for everything.** A change is a few milliseconds of computing
    plus an `fsync` of one or two files. Measured on the Tumbleweed test system
    (btrfs, 300 writes of a card file with `fsync` and a directory flush):
    1.6 ms on average, 2.1 ms at the 95th percentile, 3.6 ms at most.
*   **Markdown render:** measured with plain Python-Markdown on the same
    system: a typical 2 KB part with lists about 4 ms (including creating the
    converter), a 100,000-character part about 90 ms. A card reply renders every
    part, so a card with five typical parts takes about 20 ms. The route renders
    after the lock is released, so only the saving tab waits. The 1 MB request
    limit caps one reply at roughly 1 s of rendering.
*   **Board page:** about 300 cards. Only titles are rendered as Markdown on the
    board (inline). A title render is expected to take well under a
    millisecond (not measured), so the page render should stay well under
    100 ms.
*   **Search:** measured: a substring search over 5,000 cards takes about 2 ms,
    and building the lowercase search text of all of them about 4 ms.
*   **Storage areas:** at most 100 rows are rendered per request, for one area
    or for a search result. A search loops over all parked cards in memory, once
    they are loaded (see "Lazy loading of the storage areas"). With
    the author's current data, the areas hold 725 (Archive), 94 (Attic) and 67
    (Backlog) cards.
*   **Static files** are served by Flask's static route, which answers
    conditional requests, so the browser does not download unchanged files.

### Logging

`mekan.log` in the working directory is a rotating file (1 MB, three old files
kept). It records the startup summary (version, directory, address, card
counts), every repair, one line per change (action, IDs and changed field
names), stale rejections with both versions, and errors with tracebacks.
Logged user text is shortened to 60 characters and written with `repr()`, so
line breaks cannot forge log lines. Flask's per-request lines are switched
off, so they do not push the useful lines out of the rotation.

### Import script

`wekan_import.py` is a separate program. It reuses `files.py` for writing
and the ID generator from `store.py`, so its output is the same format MeKan
writes itself. It maps a WeKan board export like this:

*   **Lists to columns:** each non-archived list that is not a storage area
    becomes a column with the same name, in WeKan's `sort` order. A WeKan list
    colour becomes the column colour. Swimlanes are ignored: the cards of all
    swimlanes go into the one column of their list.
*   **Cards:** `title` and `description` are copied (both are Markdown already).
    `dueAt` and `endAt` are converted to the local date. A card colour name
    becomes a category of that name (one per colour name, created once, with a
    fixed colour name to hex table); a card without a colour gets "default".
    Card order follows `sort`. Checklists become checklist fields (name = the
    WeKan checklist title, items in WeKan order, `done` = `isFinished`).
*   **Lists to areas:** the cards of the three WeKan lists named `Archive`,
    `Attic` and `Backlog` go to the areas `archive`, `attic` and `backlog`. The
    names are constants at the top of the script; change them there for another
    board. Every other non-archived list becomes a column.
*   **Cards that WeKan itself archived** go to the Archive area, whatever list
    they were in.
*   **`moved_on`** is `archivedAt` if the card has it, else `dateLastActivity`,
    else `modifiedAt`, converted to UTC. `created` of an imported card is
    WeKan's `createdAt` as UTC, else the import time.
*   **Archived WeKan lists** are not imported. A card that WeKan did not archive
    but whose list is archived goes to the first column, with a warning (the
    same as for a missing list). In the author's export no such card exists:
    all 888 non-archived cards are in active lists and active swimlanes, and the
    28 archived cards (24 of them in archived swimlanes, 1 in an archived list)
    go to the Archive area. A swimlane's archived flag is not used.
*   **List colours** (`navy`, `red`) become column colours through the same
    `WEKAN_COLORS` table as the card colours.
*   **Custom fields (decided by author):** each non-empty custom field value of a
    card becomes a Markdown text field on that card. The field name is the
    WeKan field name (Jira Issue, Bugzilla, Service Ticket, Confluence,
    GitHub/GitLab), and the field text is the value as it is. A bare URL in it
    is shown as a link. Empty values create no field, so a card gets one to five
    extra fields (in the real export: 252 cards, 325 values, 195 cards with one
    value, 57 with more). A value of only whitespace counts as empty; the real
    export has 9, so its import creates 316 fields. The config template is not changed. The values are
    not all pure URLs (52 contain spaces or line breaks), so they are copied
    unchanged and not parsed.

## Alternatives Considered

### Alternative A: One `board.yaml` for all active cards

*   **Pros**: Every change rewrites one file, so a crash cannot leave two files
    in disagreement. Repair rules R3 and R5–R7 become unnecessary.
*   **Cons**: Every edit rewrites all active cards. Measured on the Tumbleweed
    test system (PyYAML 6.0.4 with libyaml, 300 cards of about 700 bytes each,
    207 KB): about 46 ms to write the file and about 54 ms to read it, against
    about 0.2 ms to write one card file. Real cards are smaller, so this is an
    upper bound. A damaged file affects the whole board instead of one card. A
    diff in git shows the whole board file instead of one card file.
*   **Reason for Rejection**: Rejected by author: one file per card keeps each
    save small and limits damage to a single card. A move rewrites only
    `columns.yaml`. The extra repair rules are the accepted cost.

### Alternative B: Read every card file at startup

*   **Pros**: One simple startup path. Damaged parked files are found at once,
    and the first visit to the Archive page has no wait.
*   **Cons**: Measured on the Tumbleweed test system: about 0.85 s for 5,300 card
    files with libyaml, and about six seconds without it. The cost grows with
    the archive, although parked cards are rarely used.
*   **Reason for Rejection**: Rejected by author: parked cards are loaded on the
    first request that needs their content, so startup reads only the cards on
    the board. The cost is a one-time wait of up to about 0.85 s on the first
    archive visit, and a second code path.

### Alternative C: `archive.yaml` index of archived card IDs

*   **Pros**: The archive order is stored explicitly. Listing the archive needs
    no directory scan.
*   **Cons**: The index duplicates the contents of `archive/` and can disagree
    with it after a crash, which needs one more repair rule. A scan of
    the directory names happens once at startup, and the content is read
    lazily.
*   **Reason for Rejection**: Rejected by author: the directory is the index.
    The order comes from `moved_on` stored in each card.

### Alternative D: Extra tabs become read-only

*   **Pros**: A second tab can never send a stale save.
*   **Cons**: Needs a heartbeat from every tab and detection of closed or
    crashed tabs. Otherwise a closed tab blocks editing until it times out. A
    reload of the only tab could lock the user out briefly.
*   **Reason for Rejection**: Rejected by author: the version check with
    rejection and a reload banner is simpler and prevents silent loss just as
    well.

### Alternative E: Python standard library only (`http.server`, own Markdown subset)

*   **Pros**: No third-party packages to approve.
*   **Cons**: Routing, request parsing, templating and a Markdown parser all
    become MeKan code that the author must review and maintain. YAML still
    needs PyYAML, because the standard library has no YAML parser.
*   **Reason for Rejection**: Rejected by author: everything in the Tumbleweed
    repository is allowed. Flask, PyYAML and Markdown are less code to review
    than their hand-written replacements.

### Alternative F: Markdown rendered in the browser

*   **Pros**: Edits could be shown as rendered Markdown without waiting for the
    server.
*   **Cons**: Needs a JavaScript Markdown parser: either an external library,
    which policy forbids, or a second hand-written parser. The two renderers
    would differ in edge cases, and the browser one would need its own
    protection against `<script>` and `javascript:` links.
*   **Reason for Rejection**: Rejected by author: the server renders, and the
    save reply carries the HTML. On localhost the reply is expected within a few
    milliseconds (target).

### Alternative G: Undo stack for failed saves

*   **Pros**: The page could reverse exactly the failed change and keep
    everything else on screen.
*   **Cons**: Every operation needs a matching inverse in JavaScript, which can
    itself be wrong. Several changes in a row make the order of inverses tricky.
*   **Reason for Rejection**: Rejected by author: on failure a banner offers a
    reload of the server state. A card edit that fails leaves its text in the
    open field, so nothing typed is lost.

### Alternative H: Categories referenced by name

*   **Pros**: Card files are easier to read (`category: Urgent`). No ID mapping is
    needed.
*   **Cons**: Renaming a category means rewriting every card that uses it,
    including thousands of archived cards. A crash during that rewrite leaves a
    mix of old and new names.
*   **Reason for Rejection**: Rejected by author: stable category IDs allow
    renaming with one write to `config.yaml`.

### Alternative I: Free strftime date format

*   **Pros**: Any date format is possible.
*   **Cons**: Invalid or confusing input (`%Q`, formats without a year). Python
    and JavaScript use different format codes, so the format would have to be
    translated for one of them.
*   **Reason for Rejection**: Rejected by author: a fixed list of typical formats
    to select from (`YYYY-MM-DD`, `DD.MM.YYYY` and `MM/DD/YYYY`) covers the
    need. The date is always stored the same way and formatted for display by
    Python.

### Alternative J: Due-date colour as card background

*   **Pros**: As written in the original requirements. Overdue cards stand out
    from a distance.
*   **Cons**: Conflicts with the category colour, which is also the card
    background. A card with both would hide one of the two.
*   **Reason for Rejection**: Rejected by author: the category keeps the
    background. Each date gets its own coloured label.

### Alternative K: `trash/` directory instead of permanent delete

*   **Pros**: A deleted card could be recovered by hand.
*   **Cons**: One more directory to scan and repair. Parked cards can be kept in the
    Archive area instead.
*   **Reason for Rejection**: Rejected by author: a deleted card is rarely wanted back. A
    `trash/` directory adds a fourth place that needs repair rules and a
    cleanup rule. It can be added later.

### Alternative L: Import the WeKan lists "Archive", "Attic" and "Backlog" as board columns

*   **Pros**: A one-to-one mapping with no special cases in the import script.
*   **Cons**: The board would open with 888 cards (697 + 94 + 67 + 30), including one
    column of 697.
    That is about three times the planned board size, which threatens the
    100 ms target. The area pages, built for thousands of cards, would hold
    only 28.
*   **Reason for Rejection**: Rejected by author: the lists "Archive", "Attic"
    and "Backlog" become three storage areas (see Alternatives M to O).

### Alternative M: Storage areas as an `area` field in one `archive/` directory

*   **Pros**: Moving a card between areas is one atomic rewrite of one file, so
    there is no crash window and no extra repair rule.
*   **Cons**: A directory listing no longer shows which card belongs to which
    area. No manual order inside an area.
*   **Reason for Rejection**: Rejected by author: one directory per area was
    chosen, so the areas are visible in the file system. The accepted cost is
    repair rule R4 for a crash between the two steps of an area-to-area move.

### Alternative N: Storage areas with an ordered `areas.yaml`

*   **Pros**: The Backlog can be ordered by drag and drop. A move between areas
    is one write.
*   **Cons**: It brings back an index file (the same idea as Alternative C). It
    needs repair rules for missing, duplicate and unlisted IDs, and each park
    action rewrites a list that can hold thousands of IDs.
*   **Reason for Rejection**: Rejected by author: one directory per area was
    chosen. The Backlog is therefore sorted by `moved_on`, newest first.

### Alternative O: A list-name option in the import script, default one-to-one

*   **Pros**: The import script stays generic. The choice is made at import
    time.
*   **Cons**: The default (all lists as columns) produces an unusable board
    when run by accident. The author's lists would need to be named on every
    run. A repeatable option is more code than a one-time tool needs.
*   **Reason for Rejection**: Rejected by author: the three storage areas replace
    it, and the script hard-codes the three WeKan list names as constants. For
    another board, the constants are changed in the script.

### Alternative P: Search only the open area tab, or search it with hit counts on the other tabs

*   **Pros**: Results stay inside the area being browsed. The counts variant
    shows where other hits are.
*   **Cons**: Searching only the open tab hides hits in the other two areas, so
    up to three searches are needed to find a card whose area is forgotten. The
    counts variant runs three searches per query and needs more page logic.
*   **Reason for Rejection**: Rejected by author: one search over all three
    areas, with the area shown as a label on each row. Hit counts need three
    searches per query, which costs more than one search over all areas.

### Alternative Q: A stable ID, or the list position, to identify optional card fields

*   **Pros**: An ID survives a rename and a reorder. A position needs no extra
    key in the file.
*   **Cons**: An ID adds one key per field that a hand-edited file can get
    wrong. A position can point to the wrong field if the order changed
    between opening the dialog and saving.
*   **Reason for Rejection**: Rejected by author: fields are identified by their
    name, which is unique within a card. The dialog tracks the old name while a
    rename is saved. A position breaks when the dialog is open while the field
    order changes, and an ID needs one more key per field in every card file.

### Alternative R: Combine WeKan custom fields in one "Links" field, or skip them

*   **Pros**: One combined field means one extra field per card. Skipping them
    adds nothing to the cards.
*   **Cons**: A combined field is plain text, so a single link type cannot be
    added or removed on its own. Skipping loses 325 values (mostly links to
    Jira, Bugzilla and Confluence) from MeKan.
*   **Reason for Rejection**: Rejected by author: one text field per
    non-empty value, named like the WeKan field. One field per value keeps each
    link type removable and searchable on its own.

### Alternative S: Whole storage area on one page

*   **Pros**: No paging code. The browser's own search (Ctrl+F) works on all
    cards.
*   **Cons**: Thousands of rendered cards make the page slow, which is the
    problem MeKan exists to fix.
*   **Reason for Rejection**: Rejected by author: 100 rows per request, and
    search runs on the server.

### Alternative T: Whole-card view/edit toggle in the dialog

*   **Pros**: One Edit and one Save per session. Less JavaScript, and fewer
    requests.
*   **Cons**: An extra click before every edit. Small fixes take four steps.
    Further from WeKan's behaviour.
*   **Reason for Rejection**: Rejected by author: a per-field edit saves a small change at once, as WeKan does, and a stale reply can only affect that one field.

### Alternative U: Dialog always in edit mode with a preview

*   **Pros**: Fastest path to typing. One Save.
*   **Cons**: Links are clickable only in the preview. The dialog is twice as
    tall. It is poor for reading a long card.
*   **Reason for Rejection**: Rejected by author: the dialog is twice as tall, and links
    are clickable only in the preview, which makes reading a long card worse
    than editing one field at a time.

### Alternative V: A production web server (gunicorn, uWSGI) instead of Flask's built-in server

*   **Pros**: Designed for network-facing deployments. Several worker processes.
*   **Cons**: Several processes would each hold their own copy of the data in
    memory, which breaks the single-lock design. It adds a package and
    configuration. It offers nothing for one local user.
*   **Reason for Rejection**: Rejected by author: MeKan is meant for a single
    user on localhost. Flask's built-in server, running with threads, is enough.

### Alternative W: SQLite (`sqlite3`) instead of YAML files

*   **Pros**: One atomic transaction per change, so the repair rules R1–R7, the
    write-order table and the lazy-loading wait would not exist. Search could
    use an index.
*   **Cons**: The data is no longer a set of text files that can be read, diffed
    in git and repaired by hand. The author's requirements name local YAML
    files and no database. SQLite would also need backup, restore and a YAML
    export, each callable through the API so an external backup program can
    trigger it. That is more server code and more API surface to review. With
    YAML files the working directory already is the backup and the export.
*   **Reason for Rejection**: Rejected by author: readable files, per-card git
    diffs and a copy of the directory as backup matter more than the extra
    repair code.

### Alternative X: A field-level update endpoint instead of sending the whole card

*   **Pros**: Two quick field saves cannot overwrite each other.
*   **Cons**: One operation per field type, more server code to review, and the
    server must merge into the stored card.
*   **Reason for Rejection**: Rejected by author: the whole card is small, one
    operation covers every field, and the chained save, which builds each body
    after the previous reply, prevents the overwrite.

--------------------------------------------------------------------------------

## Non-Functional Requirements

*   **Security:** MeKan has no logins. By default it listens on `127.0.0.1`
    only, so other machines cannot reach it. Another account on the same
    machine can, and MeKan does not protect against that. A wildcard bind
    (`0.0.0.0`, `::`) is an explicit choice by the user: the Host check is then
    off. Every non-loopback address logs a warning on each start. Every request on a
    non-wildcard bind goes through the Host header check. Every change request needs a
    JSON body and the `X-MeKan` header. Markdown output is checked by
    `render.py` (see "Markdown and browser security"). Files are created with
    mode `0600`: the data belongs to one user.
*   **Performance:** the 100 ms target in G2 is intended to be met by in-memory reads,
    updating the screen before the save for drag, park and delete, rendering
    only titles on the board, and loading at most 100 storage-area rows per
    request.
*   **Rollout:** run from a checkout with `python3.14 mekan.py DIR`. Rollback
    means checking out the previous version. The data files carry `schema: 1`.
    A later version that changes the format must convert files from schema 1.
    An older MeKan refuses to start on a newer schema instead of damaging the
    files.

## Risks and Mitigations

| Risk | Mitigation |
|---|---|
| Crash between two file writes | Fixed write order, repair rules R1–R7 (Proposed Architecture) |
| Write fails after step 1 (disk full, I/O error) | The store refuses further changes (HTTP 500) until a restart; the restart repairs the disk |
| Second tab overwrites newer data | Global version, HTTP 409, banner |
| Browser attack from another website | Host check, JSON plus `X-MeKan` header, hardened Markdown, CSP header |
| Other local user on the same machine | No protection. Accepted for one-user use |
| Wildcard bind (`0.0.0.0`) | Host check off, warning on every start. The user chooses this |
| First parked-card request waits up to about 0.85 s | Once per run, accepted (Lazy loading) |
| One global lock | One user; a change takes milliseconds. A second user is a non-goal |
| Over 50,000 parked cards or a board over 300 cards | Not designed for. Startup scan and the first load grow linearly |
| Damaged or hand-edited file | `broken/`, log line, banner on every page; startup stops for `columns.yaml` and `config.yaml` |
| Very large Markdown input | Rendered outside the lock; the limits cap the size |
| Import fidelity | The script prints every skipped item; MeKan starts on the result without repairs (CUJ 7) |

## Future Improvements

*   **`trash/` directory** for deleted cards (Alternative K).
*   **RPM package and a systemd user unit,** if MeKan is to be installed instead of
    run from a checkout.
*   **Per-card version** instead of one global version, if stale rejections occur in normal use.

--------------------------------------------------------------------------------

## Detailed Implementation Plan

All paths are relative to the project root `MeKan/`. The layout is flat, with
no Python package and no build step. Every Python file starts with
`#!/usr/bin/python3.14` (only the two programs are executable), a module
docstring explaining its role, and type hints on public functions. Tests use
the standard library `unittest`, so no extra package is needed.

### Build order

The files are written in seven phases. A phase ends with a check that must
pass before the next phase starts, so the tree is always working and testable.

1.  `files.py` and `tests/test_files.py`. Gate: `python3.14 -m unittest
    tests.test_files`.
2.  `store.py` and `tests/test_store.py`. Gate: `python3.14 -m unittest
    tests.test_store`.
3.  `render.py` and `tests/test_render.py`. Gate: `python3.14 -m unittest
    tests.test_render`.
4.  `mekan.py`, `web.py`, the templates, `static/style.css`,
    `static/common.js`, `tests/helpers.py` and `tests/test_web.py`. Gate:
    `python3.14 -m unittest tests.test_web`, and `mekan.py` starts on an empty
    directory and serves the board page.
5.  `static/dialog.js`, `static/board.js`, `static/archive.js` and
    `static/config.js`. Gate: the manual browser checks for the page just built
    (see the Verification Plan).
6.  `wekan_import.py`, `tests/test_import.py` and `tests/data/wekan_sample.json`.
    Gate: `python3.14 -m unittest tests.test_import`.
7.  `README.md`. Gate: the full run (`python3.14 -m unittest discover -s
    tests` and `ruff check .`), then the import of the real export on the test
    VM (see the Verification Plan).

Commands run from the project root, on the Tumbleweed test VM (the code is
copied there with `rsync --exclude wekan-export-board.json`).

### Data file formats

**`config.yaml`**

```yaml
schema: 1
title: "MeKan"                 # board title
date_format: "YYYY-MM-DD"      # one of: YYYY-MM-DD | DD.MM.YYYY | MM/DD/YYYY
categories:                    # order = order on the config page and in the drop-down
  - {id: default, name: default, color: "#ffffff"}   # id "default" is fixed
  - {id: 7c21e0aa, name: Urgent, color: "#f4a3a3"}
template:                      # optional fields copied to every new card
  - {type: text, name: Notes}
  - {type: checklist, name: Tasks}
```

**`columns.yaml`**

```yaml
schema: 1
columns:
  - id: 1b3f9e20
    name: To Do
    color: "#dfe3e6"
    cards: [3f9a0c1e, 9d00b7a2]   # top to bottom
```

**`cards/<id>.yaml`, `archive/<id>.yaml`, `attic/<id>.yaml` and
`backlog/<id>.yaml`**

```yaml
id: 3f9a0c1e                  # also the file name
title: "Fix **printer** config"
category: 7c21e0aa            # category ID; an unknown ID is shown as "default"
due: "2027-01-15"             # YYYY-MM-DD or null (the dumper writes it quoted)
end: null
description: |
  See https://example.com
fields:                       # in display order; identified by name, unique per card
  - {type: text, name: Notes, text: "..."}
  - type: checklist
    name: Tasks
    items:
      - {text: "Order toner", done: true}
      - {text: "Install", done: false}
created: "2026-12-29T14:03:11.250000Z" # UTC
moved_on: null                # UTC, microseconds; last move into an area; null on the board
```

The area of a parked card is given by its directory and is not stored in the
file.

New-start defaults: `config.yaml` as above, with `title` set to the name of the
working directory, only the "default" category and an empty template.
`columns.yaml` holds "To Do", "Doing" and "Done" in colour
`#dfe3e6`.

### Target Files to Create/Modify

#### 1. `mekan.py` (Create)

*   **Type / Scope**: program entry point (executable).
*   **Proposed Changes**:
    *   `parse_args(argv) -> Namespace`: positional `directory` (default `.`),
        `--host` (an IP address or `localhost`; default `127.0.0.1`), `--port`
        (default `8085`, range 1–65535).
    *   `check_environment()`: if `yaml.CSafeLoader` or `yaml.CSafeDumper` is
        missing, prints "PyYAML without libyaml bindings: install
        python314-PyYAML from Tumbleweed" and exits with code 1. The module
        imports only the standard library and `yaml` at the top; `main()`
        imports `files`, `store` and `web` after this check, because `files`
        needs libyaml at import time.
    *   `setup_logging(workdir)`: the rotating `mekan.log` (`maxBytes=1_000_000`,
        `backupCount=3`, see "Logging") plus a console handler. Flask's request
        log is set to warnings only.
    *   `acquire_lock(workdir)`: takes an exclusive, non-blocking `flock` on
        `.mekan.lock` and returns the open file object, which `main` keeps until
        the process ends (a garbage-collected file would release the lock). If
        another instance holds it, it prints "Another MeKan instance uses
        <dir>" and exits with code 1.
    *   `main()`:
        1.  `os.umask(0o077)`, so every file and directory MeKan creates is
            private (data files, the temporary file, directories, `mekan.log`
            with its rotations, `.mekan.lock`).
        2.  `check_environment()`, then import `files`, `store` and `web`.
        3.  Resolve the directory to an absolute path and create it if missing.
        4.  Take the lock, then set up logging (so a second instance does not
            write into the first one's log).
        5.  Call `Store.open(workdir)`. A `StartupError` prints its message and
            exits with code 1.
        6.  Log the summary line (directory, address, counts, repairs). For a
            host outside the loopback names (see the Host check in `web.py`),
            log the warning "MeKan has no authentication and is reachable from
            the network."
        7.  Install a `SIGTERM` handler that raises `KeyboardInterrupt`, like
            Ctrl-C. Werkzeug's `serve_forever` catches it and `run` returns
            normally, so the shutdown line is logged for `kill` and systemd too.
        8.  Call `web.create_app(store, host).run(host, port, threaded=True,
            debug=False, use_reloader=False, load_dotenv=False)`
            (`python-dotenv` is not installed; the flag keeps it that way if
            it ever is).
        9.  A port that is in use is reported by Werkzeug itself: it prints its
            own message and calls `sys.exit(1)` before serving. So a
            `SystemExit` from `run` means the start failed: `main` logs "start
            failed" instead of the shutdown line and exits with code 1.
        10. After `run` returns, take `store.lock` and then log the shutdown
            (in a `finally` block). The request threads are daemon threads that
            are not waited for, so taking the lock lets a running change
            finish.

#### 2. `files.py` (Create)

*   **Type / Scope**: disk access. This is the only module that writes data
    (YAML) files.
*   **Proposed Changes**:
    *   `Loader = yaml.CSafeLoader` and `class Dumper(yaml.CSafeDumper)`, with
        no fallback (a missing attribute fails at import; `mekan.py` and
        `wekan_import.py` check it before they import `files`). A string
        representer registered on `Dumper` (so `yaml.CSafeDumper` itself is
        unchanged) sets `style='|'` only for text that contains `\n`; other
        strings keep the default style, so date-like strings stay quoted. The
        emitter falls back to quoted style for text with trailing spaces, `\r` or
        special characters; that is accepted.
    *   `valid_id(text, allow_default=False) -> bool`: true if `text` matches
        `[0-9a-f]{8}` (or is `default` when `allow_default` is set). The only
        ID validator; `Store` and the routes call it.
    *   `list_ids(directory) -> set[str]`: the IDs from file names that match
        `[0-9a-f]{8}.yaml`. Other names are ignored and logged.
    *   `read_yaml(path) -> Any`: opens the file in binary mode and calls
        `yaml.load(f, Loader)`. In binary mode, invalid UTF-8 raises
        `yaml.ReaderError`, which is a `yaml.YAMLError` (text mode would raise
        `UnicodeDecodeError`). Raises `yaml.YAMLError` or `OSError` to the
        caller. An empty file returns `None`.
    *   `write_yaml(path, data)`: atomic write. It writes a hidden temporary
        file (`.<name>.*.tmp`, made by `tempfile.mkstemp`, which creates it
        with mode 0600) in the same directory, opened as a UTF-8 text
        file, with `default_flow_style=False, sort_keys=False,
        allow_unicode=True, width=10000` (so a long title stays on one line),
        flushes it to disk, renames it over the real name, and flushes the
        directory (`os.open(dir, os.O_RDONLY | os.O_DIRECTORY)` and
        `os.fsync`). On any error it deletes the temporary file and re-raises.
    *   `delete(path) -> None`: `unlink` plus a directory flush. A file that is
        already missing is not an error.
    *   `move_to_broken(path, workdir) -> Path`: creates `broken/` if missing,
        renames the file to `broken/<name>`, adding a `.<n>` suffix if the name
        is taken, and flushes both directories.
    *   `remove_temp_files(workdir) -> list[Path]`: deletes `.*.tmp` in the
        working directory, `cards/` and every area directory (repair rule R1).
    *   `normalize_card(raw, card_id, mtime, in_area) -> (dict, list[str])`:
        converts types (see "Data in memory" in the Proposed Architecture) and
        returns the card plus a list of fix-up messages for the log. `mtime` is
        the file's modification time as a UTC string; `in_area` is true for a
        file in an area directory. The returned dict has the keys in the order
        `id, title, category, due, end, description, fields, created,
        moved_on`, with kept unknown keys last; every card write uses it.
        *   Dates (`due`, `end`): a `datetime` becomes `.date().isoformat()`
            (checked first, because `datetime` is a subclass of `date`), a
            `date` becomes its ISO string, a string must match `YYYY-MM-DD` (or
            `YYYY-MM-DD HH:MM[:SS]`, cut to the date) and be a real calendar
            date (`date.fromisoformat`). Anything else becomes `None` and is
            logged.
        *   `created`, `moved_on`: a `datetime` becomes a UTC string
            `YYYY-MM-DDTHH:MM:SS.ffffffZ` (a naive value is read as UTC). A
            string must have a time part, checked with a regular expression
            first (`datetime.fromisoformat("2026-12-29")` would return
            midnight), and is then parsed the same way. A missing, date-only
            or unparsable `created` becomes `mtime`. In an area, a missing,
            null, date-only or unparsable `moved_on` becomes `mtime`. On the
            board, `moved_on` is set to null. Every such fix is logged.
        *   `title`, `description` and item texts: `None` becomes `""`, other
            non-strings use `str()`. Lossy results are logged: `title: yes`
            becomes `"True"` and `012` becomes `"10"`.
        *   `done` accepts only a boolean, otherwise it is `False`.
        *   `fields` must be a list. An entry without a known `type` is dropped
            and logged. A missing or duplicate `name` is fixed (an empty name
            becomes "Field", a duplicate gets " (2)", " (3)" and so on) and
            logged. `items` that is not a list becomes `[]`. `text` that is not
            a string uses the rule for texts.
        *   `id` is taken from the file name.
        *   Unknown keys are kept.
    *   `normalize_config(raw)` and `normalize_columns(raw)`: an invalid title
        becomes "MeKan", an invalid `date_format` becomes `YYYY-MM-DD`, an
        invalid colour becomes `#ffffff` (categories) or `#dfe3e6` (columns). A
        missing `default` category is added. A malformed or duplicate ID gets a
        new one. IDs in `cards:` that are not strings are converted, and those
        that do not match the ID pattern are dropped and logged. A template
        entry with an unknown type is dropped. Both raise `ValueError` for
        structural problems (for example `columns` is not a list) and for
        `schema > 1`.
    *   `self_check()` under `if __name__ == "__main__"`: writes, reads back and
        normalises a card containing `yes`, `012`, a date and multi-line text in
        a temporary directory.

#### 3. `store.py` (Create)

*   **Type / Scope**: data model and every change. No Flask import.
*   **Proposed Changes**:
    *   Exceptions: `StartupError`, `StaleError(current_version)`,
        `RuleError(message)` for bad input or rule violations (including a
        malformed ID or an `area` outside `AREAS`, which become HTTP 400),
        `NotFound(what)` for a well-formed ID that does not exist (404), and
        `StoreFailed` (HTTP 500, see `_change`).
    *   `new_id(taken)`: a random 8-character hex ID (`secrets.token_hex(4)`),
        drawn again while `taken(id)` is true. `taken` is a callable; `Store`
        passes `_id_taken`, and the import passes `lambda i: i in used`.
    *   `class Store`:
        *   Constant `AREAS = ("archive", "attic", "backlog")`.
        *   Attributes: `workdir`, `config`, `columns`, `cards`, `areas`
            (a dict from area name to a small `Area` record with `ids`, `cards`
            and `loaded`, see "Data in memory"), `version` (`"<8 hex>-<n>"`: a token
            from `secrets.token_hex(4)` for this run, plus a counter that
            starts at 0, for example `3f9a0c1e-0`; a malformed `version` in a
            request counts as stale), `failed` (the write-failure flag),
            `broken_count` (files set aside in this run), `repairs` (a
            `list[str]` with every repair and normalisation fix found at
            startup), and a `threading.Lock`.
        *   `load_areas()`: called by every method that needs the content of
            parked cards (see "Lazy loading of the storage areas"). It does
            nothing when the areas are loaded. Otherwise it reads every area
            file, moves unreadable ones to `broken/` with a log line (each one drops
            out of the area's `ids` and adds one to `broken_count`), and sets
            `loaded`. The caller already holds the lock. It is called by
            `card()` for a parked card, `area_page`, `search_areas`,
            `category_usage` and `restore_card`. While `loaded` is false, parking
            from the board adds to `ids` only, deleting a parked card removes
            from `ids` only, and an area-to-area move reads only that card's
            file and changes two `ids`. If that file cannot be parsed, it goes
            to `broken/` and the move raises `RuleError("This card's file is
            damaged and was set aside.")`.
        *   `@classmethod open(workdir) -> Store`: the startup steps 4–7 from the
            Proposed Architecture, in this order:
            *   Create the missing directories: `cards/`, the three area
                directories and `broken/`.
            *   R1: remove temp files.
            *   Load `config.yaml` and `columns.yaml`. A `yaml.YAMLError`,
                `ValueError` or `OSError` becomes a
                `StartupError` that names the file and the line (the line is
                `problem_mark.line + 1`, read with `getattr(e, "problem_mark",
                None)`, because a `ReaderError` has none). A
                missing file is created with defaults only on a first start
                (`cards/` and every area directory hold no card file); if card
                files exist, raise `StartupError` naming the file. Fixes made
                by `normalize_config` and `normalize_columns` (for example a
                new ID) are written back, so they stay the same after a
                restart.
            *   Load `cards/`. A card file is unreadable when `read_yaml`
                raises `yaml.YAMLError` or `OSError`, or the result is not a
                mapping; it goes to `broken/`. In the area
                directories, read only the file names (`files.list_ids`).
            *   Repairs in this order: R2 (creates "Recovered" with a new ID and
                colour `#dfe3e6`), R3, R4 (reads only the two files of each
                duplicated ID),
                R5 (concerns `cards/` only), R6, R7 (appends in file-name
                order).
            *   Write back only the files that a repair changed. Every
                repair and every normalisation fix is added to `repairs`.
            *   Every repair is one `log.warning` line. `mekan.py` writes the
                startup summary line.
        *   `_id_taken(id) -> bool`: true if the ID is in `cards`, in the ID set
            of any area, any column or any category, or if `broken/<id>.yaml`
            exists. It needs no area content, so it never triggers loading.
        *   `_change(expected_version)`: a context manager. It takes the lock,
            raises `StoreFailed` while `failed` is set (no file access),
            raises `StaleError` if the version differs, and yields. On normal
            exit it increments the counter. On an `OSError` from a file step
            it sets `failed`, logs, and re-raises. On any exception, memory
            stays unchanged, because every method computes new objects first
            and assigns them only after its file steps succeeded. `_change`
            also logs a stale rejection with both versions.
        *   Read methods, all taken under the lock and returning deep copies.
            Each page route calls one of the three page methods, so a page
            and its `version` come from one locked read:
            *   `board_page() -> (config, columns, cards_by_id, version)`
            *   `archive_page(area, offset) -> (config, columns, rows,
                has_more, counts, version)`: combines `area_page` and
                `area_counts`; `columns` is for the restore dialog.
            *   `config_page() -> (config, usage, version)`: `usage` maps each
                category ID to its `category_usage` count.
            *   `card(id) -> (card, place)`, where `place` is `"board"` or an
                area name.
            *   `area_page(area, offset, limit=100) -> (config, cards,
                has_more)`: sorts by `moved_on` descending with the ID
                ascending as tiebreaker, and slices.
                An area name outside `AREAS` raises `RuleError`.
            *   `search_areas(query, offset, limit=100) -> (config, rows,
                has_more)`: keeps the cards of all areas whose `search_text` contains the
                query, sorts the same way, slices, and returns each card
                together with its area name.
            *   `area_counts() -> dict[str, int]`, for the tab labels. It counts
                the ID sets, so it needs no loading.
            *   `category_usage(cat_id) -> int`: counts the board and all
                areas.
        *   Change methods (each takes `version` first and returns
            `(new_version, result)`, where `result` is a deep copy of what the
            reply in the reply table of "HTTP interface" needs, for example the
            card and the config for `card_html`; the route renders the reply
            from it after the lock is released). The file steps follow the
            write order table in the Proposed Architecture:
            *   `create_card(version, column_id)`: builds a new card with an empty
                title and description, category `default`, null dates, the
                template fields (empty) and `created`. Appends it to the
                column.
            *   `update_card(version, card)`: checks the card exists and is
                active (on the board). A card in an area cannot be edited:
                `RuleError("Restore the card to a column to edit it.")`.
                The body must have all seven keys `id`, `title`,
                `description`, `category`, `due`, `end` and `fields`; a missing
                key or a wrong type is a `RuleError`. `created` and `moved_on`
                are ignored. Each field needs `type` (`text` or `checklist`), a
                `name`, and `text` (a string) or `items` (a list of `{text,
                done}` with a boolean `done`). A malformed date, a non-boolean
                `done`, a `category` that is neither `default` nor a valid ID,
                and an unknown field type are `RuleError`s. An unknown but
                well-formed category ID is stored as sent. Unknown keys already
                in the stored card are kept. Limits: title, checklist names and
                item texts 1,000 characters, texts 100,000, field names 1–100
                and unique within the card. They apply only to values that
                differ from the stored card, so a card that is already over a
                limit stays editable. It writes the card file in the key order
                of `normalize_card`.
            *   `move_card(version, card_id, column_id, index)`: the card must
                be on the board (a parked card is a `RuleError`). It removes
                the ID from its column and inserts it into the target column at
                `index`, the position in the list after the card was removed.
                `index` is clamped to the column length; a negative `index` is
                a `RuleError`. Writes `columns.yaml`.
            *   `park_card(version, card_id, area)`: the card may be on the
                board or in another area (parking it in the area it is already
                in is a `RuleError`). It sets `moved_on` to the current UTC
                time (microseconds) and writes
                `<area>/<id>`. From the board, it then removes the ID from its
                column, writes `columns.yaml`, and deletes `cards/<id>`. From
                another area, it then deletes the old area's file.
            *   `restore_card(version, card_id, column_id)`: the card must be in
                an area. It clears `moved_on`, writes `cards/<id>`, appends the
                ID to the column, writes `columns.yaml`, then deletes the area
                file.
            *   `delete_card(version, card_id)`: deletes the file first (from
                `cards/` or an area directory). For a board card it then writes
                `columns.yaml`.
            *   `create_column(version, name, color)` and
                `update_column(version, column_id, name, color)`: names are
                1–100 characters after stripping (column IDs are checked with
                `files.valid_id`), and `color` must match
                `^#[0-9a-fA-F]{6}$`.
            *   `move_column(version, column_id, index)`: the same index rule
                as `move_card`.
            *   `delete_column(version, column_id)`: raises
                `RuleError("Column 'X' still has N cards; move or park them
                first.")` if the column has cards, and also refuses to delete
                the last column.
            *   `update_config(version, config)`: validates the title (1–100
                characters), the date format against the allowed list,
                categories (names 1–100 characters after stripping and unique
                ignoring case, valid colours, `default` present and still named
                "default") and the template (types `text` or `checklist`, names
                with the same rule). New categories without an ID get
                one. Writes `config.yaml`.
        *   Every change method ends with one `log.info` line, for example
            `"card 3f9a0c1e moved to column 1b3f9e20 index 2"`. User text is
            logged as `%.60r`.
    *   `search_text(card, config) -> str`: all searchable text of a card joined
        and lowercased: the title, the description, every field name and text,
        every checklist name and item, the category name (an unknown ID counts
        as "default"), and both dates in the configured display format. It is
        the one place that defines what search covers. The board page puts it
        into each card's `data-search` attribute, and the area search tests
        `query.lower() in search_text(card, config)`.
    *   `format_date(iso, fmt) -> str`: turns a stored ISO date into the display
        format. It is the only date formatter; the Jinja `date` filter calls it.

#### 4. `render.py` (Create)

*   **Type / Scope**: Markdown to HTML conversion. It is the only module that
    produces HTML from user text.
*   **Proposed Changes**:
    *   `build_converter(inline=False)`: a `markdown.Markdown` instance.
        *   The block converter (`inline=False`) loads the standard extensions
            fenced code, sane lists and `nl2br` (a single line break shows as a
            line break, as in WeKan).
        *   The inline converter (`inline=True`) loads no extensions and keeps
            only the `paragraph` block processor, so `# x`, `- a`, `___`,
            `[id]: url` and indented text stay plain text.
        *   Both deregister the preprocessor `html_block` and the inline
            patterns `html`, `autolink` and `automail`. The `entity` pattern
            stays (see "Markdown and browser security").
        *   Both register a bare-URL inline pattern at priority 115 (after
            `autolink` at 120, before `automail` at 110; `backtick` at 190 and
            `link` at 160 run first, so code spans and link targets are
            already taken). It sets `ANCESTOR_EXCLUDES = ('a',)`, so it does
            not match inside link text, uses the regular expression
            `https?://[^\s<>\x02\x03]+` (`\x02` and `\x03` are Markdown's
            placeholder markers), leaves the trailing characters
            `. , ; : ) ]` out of the link, and stores the link text as an
            `AtomicString`, so it is not parsed again.
        *   Both register a tree processor at priority 15 (after `inline` at
            20, before `prettify` at 10). It applies the allow-list from
            "Markdown and browser security": link targets are trimmed, and
            the scheme is lowercased for the check (the stored link keeps its
            case, because paths can depend on it); a target whose scheme is not `http`, `https` or
            `mailto` (including a target without a scheme and one with
            control characters in the scheme) is replaced by its text; every
            `img` becomes a link to its source with the same check; every link
            gets `target="_blank"` and `rel="noopener noreferrer"`. At this
            priority an `href` can still hold escape markers (for `a\_b`:
            `a\x0295\x03b`, decoded later by `unescape` at 0). A marker in the
            path is normal; a scheme that contains `\x02` counts as a control
            character and is rejected.
    *   The two converters are kept in `g.md_block` and `g.md_inline` when
        `flask.has_app_context()` is true (one pair per request); otherwise
        (tests, the self-check) fresh ones are built. A converter is reset
        before each call.
    *   `render_block(text) -> Markup`: for the description and text fields.
    *   `render_inline(text) -> Markup`: for titles. Newlines become spaces, the
        inline converter renders, and the single outer `<p>…</p>` is stripped.
    *   A self-check under `__main__` with the cases in `tests/test_render.py`.

#### 5. `web.py` (Create)

*   **Type / Scope**: Flask routes.
*   **Proposed Changes**:
    *   `create_app(store, host) -> Flask`:
        *   Stores the allowed host set computed from the bind address as
            described under "Request check" in the Proposed Architecture. The
            loopback names are `127.0.0.1`, `::1` and `localhost`; the set
            stores `::1` without brackets.
        *   `MAX_CONTENT_LENGTH = 1_000_000`.
        *   Registers the Jinja filters `md_inline`, `md_block`, `date` (display
            format, `format_date`), `text_color` and `search_text`. `text_color`
            uses the WCAG relative luminance of the background: white text when
            it is below 0.179, otherwise black. `search_text` uses
            `@jinja2.pass_context` and takes `board_config` from the template
            context, so partial renders (`card_html`, `rows_html`,
            `column_html`) pass `board_config` too.
        *   A context processor gives every template `broken_count` and
            `store_failed`. Every page route passes `version` from its page
            method. Templates call the config `board_config`, because
            `config` is Flask's own template global.
    *   `before_request`, in this order:
        1.  The Host check: the host part of the `Host` header (without the
            port, IPv6 brackets removed, lowercased, a trailing dot removed)
            must be in the allowed set; otherwise
            400. It is skipped for a wildcard bind.
        2.  For `POST`: 403 JSON unless `request.is_json` and `X-MeKan: 1` are
            both present. The body must be a JSON object, otherwise 400.
    *   `after_request`: sets `Content-Security-Policy: default-src 'self';
        script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self';
        frame-ancestors 'none'` on every response, including errors and static
        files (checked on the VM: Flask runs `after_request` for static files and
        for 404, 403, 413 and bad-JSON replies). Templates contain no inline
        `<script>` and no `on*=` handlers.
    *   The page and API routes from the Proposed Architecture table. A route
        validates IDs with `files.valid_id`, the `area` against `AREAS`, and
        `offset` (missing means 0; otherwise an integer of 0 or more, else
        400); a missing, empty or whitespace-only `q` gives an empty result. A
        boolean is rejected where an integer is required (`index`). IDs are
        checked before the store is called, so a malformed ID gets 400 even
        when the version is stale.
        *   A change route reads `request.get_json()`, checks that the required
            keys are present and of the right type (400 otherwise), calls the
            store method, and builds the reply from the returned deep copies.
        *   Reply shapes: the reply table in "HTTP interface".
    *   Error handlers:
        *   `HTTPException` (404, 405, 400 from bad JSON, 413 and so on) → its
            own code, with a JSON `{error}` for `/api/*`. Flask uses the
            handler of the most specific class, so this one wins over the
            `Exception` handler.
        *   `StaleError` → 409 with `{error: "The board was changed in another
            tab. Copy unsaved text, then reload.", version}`. This is the only
            place that defines the text.
        *   `RuleError` → 400. `NotFound` → 404.
        *   `StoreFailed`, and the `OSError` of the file step that failed
            first (the store has logged it and set `failed`), → 500 with
            `{error: "MeKan has a write problem. Restart it."}`.
        *   Any other exception → logged with traceback, then 500 with
            `{error: "Internal error, see mekan.log"}`.
        *   Non-API paths get a plain HTML error page.

#### 6. `wekan_import.py` (Create)

*   **Type / Scope**: one-time conversion program (executable).
*   **Proposed Changes**:
    *   CLI: `wekan_import.py EXPORT_JSON TARGET_DIR`. The WeKan list names
        `Archive`, `Attic` and `Backlog` are constants at the top of the script
        and map to the areas of the same name. The script exits with code 1 if
        `TARGET_DIR` contains `config.yaml`, `columns.yaml`, `cards/` or any area
        directory (so a re-run after MeKan has started on the directory also
        fails, because MeKan creates the area directories). It calls
        `os.umask(0o077)` first and runs the libyaml check like `mekan.py`,
        before it imports `files` and `store`.
    *   The mapping is the one in the "Import script" section of the Technical
        Plan, using these keys (all of them exist in the author's real
        export):
        *   `lists[]`: `_id`, `title`, `sort`, `archived`, `color`.
        *   `cards[]`: `_id`, `title`, `description`, `listId`, `sort`, `dueAt`,
            `endAt`, `color`, `archived`, `archivedAt`, `dateLastActivity`,
            `modifiedAt`, `createdAt`.
        *   Sort values are integers or floats and are compared as numbers.
        *   `checklists[]`: `_id`, `cardId`, `title`, `sort`.
        *   `checklistItems[]`: `checklistId`, `title`, `isFinished`, `sort`.
        *   `customFields[]`: `_id`, `name`, `type` (the board-level
            definitions). `cards[].customFields[]` holds `{_id, value}`. A
            definition with a type other than `text` is reported as skipped.
    *   Each non-empty custom field value becomes a field
        `{type: text, name: <field name>, text: <value>}` on the card, in the
        order of the board-level definitions. Fields are added after the card's
        checklists. If a name is already taken on that card, the new field gets
        " (2)" appended.
    *   ISO UTC timestamps for `dueAt` and `endAt` are converted to local dates
        with `datetime.fromisoformat(...).astimezone()`. For a parked
        card, `moved_on` is `archivedAt`, else `dateLastActivity`, else
        `modifiedAt`, else the import time, as UTC with microseconds; a board
        card gets null. `created` is `createdAt` as UTC, else the import time.
    *   Rules: cards that WeKan itself archived go to the Archive area whatever
        their list; archived lists do not become columns; a card without a colour
        gets the category "default"; the order of cards and lists follows
        `sort`; a list colour becomes the column colour, and a list without a
        colour gets `#dfe3e6`. The board title is "WeKan import" (it can be
        changed on the config page).
    *   `WEKAN_COLORS: dict[str, str]` is this literal table (WeKan name to hex):
        white `#ffffff`, green `#61bd4f`, yellow `#f2d600`, orange `#ff9f1a`,
        red `#eb5a46`, purple `#c377e0`, blue `#0079bf`, sky `#00c2e0`, lime
        `#51e898`, pink `#ff78cb`, black `#344563`, silver `#c4c9cc`, peachpuff
        `#ffdab9`, crimson `#dc143c`, plum `#dda0dd`, darkgreen `#006400`,
        slateblue `#6a5acd`, magenta `#ff00ff`, gold `#ffd700`, navy `#000080`,
        gray `#808080`, saddlebrown `#8b4513`, paleturquoise `#afeeee`,
        mistyrose `#ffe4e1`, indigo `#4b0082`. An unknown name gets `#cccccc` and
        a warning. The same table serves list colours.
    *   An active card whose list is missing or archived goes to the first
        column, with a warning.
    *   It writes through `files.write_yaml` and creates IDs with
        `store.new_id(lambda i: i in used)`, where `used` is the set of IDs
        created so far. At the end it prints a summary: columns with their card
        counts, the card count of each area, categories, and the skipped labels,
        members, comments, attachments and swimlanes, plus the number of
        custom field values that were imported.
    *   It finishes by calling `Store.open(TARGET_DIR)` and then
        `load_areas()` (the import runs in one thread, so it needs no lock), so
        the area files are checked too. If `repairs` or `broken_count` is not
        empty afterwards, the script reports it as an import bug and exits with
        code 1.

#### 7. `templates/base.html` (Create)

*   **Type / Scope**: Jinja base layout.
*   **Proposed Changes**:
    *   `<meta name="mekan-version" content="{{ version }}">` (every page
        context has `version`) and
        `<title>{{ board_config.title }} – MeKan</title>`.
    *   A header with the board title, links to Board, Archive and Config, and a
        search box (`<input type="search">`) on the board and archive pages.
        The Archive link is the page with the three area tabs.
    *   Banners: the error banner (filled by `showBanner`), "N files were set
        aside in broken/ since the start" when `broken_count` is above 0, and
        "MeKan has a write problem. Restart it." when `store_failed` is set.
    *   Includes `style.css`, `common.js` and a `scripts` block.

#### 8. `templates/board.html` (Create)

*   **Type / Scope**: board page.
*   **Proposed Changes**:
    *   Context: `board_config`, `columns`, `cards`, `version`.
    *   One `_column.html` per column, plus an "Add column" button (it shows
        an inline text input for the name; no `prompt()`).
    *   Includes `_dialog.html`.
    *   Loads `dialog.js` and `board.js`.

#### 9. `templates/_column.html` (Create)

*   **Type / Scope**: one column.
*   **Proposed Changes**:
    *   A draggable header: name, card count, and a menu with Rename (an
        inline text input in the header), Colour (`<input type="color">`) and
        Delete.
    *   A card list (minimum height, so an empty column still accepts drops)
        with `_card.html` per card.
    *   An "+ Add card" button.

#### 10. `templates/_card.html` (Create)

*   **Type / Scope**: one card on the board. The page and the save replies
    share this file.
*   **Proposed Changes**:
    *   A `<div class="card" data-id data-search data-due data-end>` with the
        category colour as background and `text_color` for the text.
    *   The inline-rendered title.
    *   Date labels, shown only for dates that are set.
    *   A checklist counter `done/total`, and markers for a non-empty
        description and for text fields.
    *   A "Move to…" icon (opens the menu with the three areas) and a delete
        icon. Both are buttons with an `aria-label` and a `title` tooltip.

#### 11. `templates/_dialog.html` (Create)

*   **Type / Scope**: `<dialog>` and `<template>` elements for the card dialog.
*   **Proposed Changes**:
    *   The skeleton: title area, category select, two date inputs, description
        area, field list, "Add field" menu and a close button.
    *   Sub-templates for a text field and a checklist field (view and edit
        variants), filled in by `dialog.js` using `textContent`, or innerHTML
        for server-rendered `parts` only.
    *   A `<script type="application/json" id="dialog-data">` block with the
        category list and the template entries for `dialog.js`. The CSP allows
        it, because the browser does not execute it.

#### 12. `templates/archive.html` and `templates/_archive_row.html` (Create)

*   **Type / Scope**: the archive page with three area tabs, and one row.
*   **Proposed Changes**:
    *   Context from `archive_page`: `board_config`, `area`, `rows`,
        `has_more`, `counts`, `columns` (for the restore dialog), `version`.
        A row is `<div class="row" data-id
        data-area>`.
    *   Three tabs, "Archive", "Attic" and "Backlog", each with its card count
A tab is a link to `/archive?area=<area>`. The page
        shows one area at a time.
    *   Rows show the colour strip, title, category name and `moved_on` (as
        the local date in the configured format),
        plus a "Move to…" menu (the other two areas and "Restore to
        column…") and a delete icon.
    *   In a search result list, each row also shows its area as a label, and
        the "Move to…" menu leaves out that area.
    *   Rows are followed by a "Show more" button while `has_more` is true.
    *   "Restore to column…" opens a small `<dialog>` with a `<select>` of the
        columns.
    *   Includes `_dialog.html` in read-only mode.

#### 13. `templates/config.html` (Create)

*   **Type / Scope**: config page.
*   **Proposed Changes**: context from `config_page`: `board_config`, the
    usage count per category, and `version`. One form with these sections and one
    Save button. All
    of it goes to `/api/config/update`.
    *   **Board title** (text).
    *   **Date format** (select).
    *   **Categories:** a table of name, colour and delete. Delete shows the
        usage count from `category_usage` and is disabled for "default".
        There is an "Add category" row.
    *   **Template fields:** a list of type plus name, with up and down buttons,
        delete, and add.

#### 14. `static/style.css` (Create)

*   **Type / Scope**: all styling, in the look of WeKan (272 px columns, cards as
    boxes with a shadow).
*   **Proposed Changes**:
    *   Horizontal columns (`display: flex`, horizontal scrolling), each
        272 px wide with a header in the column colour.
    *   Cards as rounded boxes with a 1 px shadow, background `#ffffff` unless
        the category sets a colour.
    *   Classes for faded (search), the date labels (`soon` yellow, `due` red)
        and the drag states. Class and attribute names used by the scripts:
        `.column[data-id]`, `.cards`, `.card[data-id][data-search][data-due]
        [data-end]`, `.date-label`, `.faded`, `.banner`, `dialog#card-dialog`,
        `template#dialog-template`, `.field[data-name][data-type]`,
        `.row[data-id][data-area]`.
    *   No external fonts: the system font stack only.

#### 15. `static/common.js` (Create)

*   **Type / Scope**: shared browser code.
*   **Proposed Changes**:
    *   `save(path, body, {pageFirst})`: described in "Browser side". `body`
        may be a function that is called after the previous reply; calls are
        chained. `pageFirst: true` marks a call whose page change is already
        made (card drag, column drag, park, delete). The chain stops after such
        a call fails, and after any 409, 5xx or network error; a 400 on a call
        without `pageFirst` rejects only that call. It sends the headers
        `Content-Type: application/json` and `X-MeKan: 1`.
    *   `showBanner(message, withReload)`: shows the message in the error banner
        and, when `withReload` is true, a Reload button. Messages: the
        server's `error` text (409, 400, 5xx) and "MeKan cannot be reached."
        (network).
    *   `makeSortable(container, itemSelector, handleSelector, onDrop)`: native
        drag and drop for cards, columns and checklist items. Its comments
        explain the browser pitfalls (the handle element is the only draggable
        part, because Firefox blocks text selection inside a draggable parent):
        `dragover` must call `preventDefault`,
        Firefox needs `setData` in `dragstart`, `getData` is empty during
        `dragover` (keep the dragged element in a variable), a card's drag
        events must not reach its column, links get `draggable=false`, and
        enter/leave counting stops the highlight from flickering. `onDrop`
        gets the drop index as the position in the list after the dragged item
        is removed (the rule of `move_card`).
    *   `colorDates(root)`: run on load and on `visibilitychange`.
    *   `initBoardSearch()`: fades non-matching cards. Esc clears the search
        unless a dialog is open, and "/" puts the cursor in the search box.

#### 16. `static/dialog.js` (Create)

*   **Type / Scope**: the card dialog, shared by the board and archive pages.
*   **Proposed Changes**:
    *   `openCard(id, {readOnly})`. `dialog.js` owns the dialog code and the
        remembered card for both pages; in read-only mode no save is possible.
        Esc is caught by a capture-phase `keydown` handler, and a click on the
        backdrop is told apart from a click on the padding by the bounding
        rectangle. The category list and the template entries come from the
        `#dialog-data` block.
    *   The per-field view and edit behaviour, exactly as in the "Card dialog"
        section. A field is renamed by clicking its name.
    *   `saveCard(changeFn)`: calls `save('/api/card/update', body)` where `body`
        is a function. The function runs after the previous save finished,
        copies the remembered card, applies `changeFn`, and returns the card.
        When the reply arrives, the remembered card is replaced by `card` from
        the reply, and the dialog part (from `parts`, keyed by the field's name
        after the save) and the board card (from `card_html`) are updated. On
        failure a text field stays in edit mode, and a checkbox, select or date
        input reverts to the remembered card.

#### 17. `static/board.js` (Create)

*   **Type / Scope**: board page behaviour.
*   **Proposed Changes**:
    *   Column add and rename (inline text input in the header), colour
        change, move (`makeSortable` on headers) and delete (with `confirm`).
    *   Card add (opens the dialog), move (`makeSortable` on card lists),
        move to an area through the "Move to…" menu (with `confirm`), delete
        (with `confirm`), and opening a card on click. Moving a card or column
        and parking or deleting a card update the page before they call
        `save` with `{pageFirst: true}`.

#### 18. `static/archive.js` (Create)

*   **Type / Scope**: behaviour of the archive page (all three areas).
*   **Proposed Changes**:
    *   Search, debounced by 300 ms, through `/api/search?q=`. A non-empty box
        hides the tab bar and shows the result list (rows with an area label);
        emptying it or Esc restores the open tab.
    *   "Show more" with `offset`, for a tab and for search results. The rows
        removed on the page since the last load are subtracted from `offset`.
    *   The "Move to…" menu: another area (`/api/card/park`, with `confirm`) or
        "Restore to column…" (column picker, `/api/card/restore`). Delete uses
        `confirm`. Park and delete remove the row and update the tab counts
        first, then call `save` with `{pageFirst: true}`. Restore waits for the
        reply, then removes the row and updates the counts.
    *   Opening a row in the read-only dialog.

#### 19. `static/config.js` (Create)

*   **Type / Scope**: config page behaviour.
*   **Proposed Changes**:
    *   Adds and removes category and template rows.
    *   Confirms a category delete with its usage count ("N cards will fall back
        to 'default'").
    *   Collects the form into the config JSON and saves it. On success, shows
        "Saved".

#### 20. `tests/test_files.py` (Create)

*   **Type / Scope**: unit tests.
*   **Proposed Changes**:
    *   An atomic write leaves no temp file. A failing dump leaves the old file
        intact. A written file has mode 0600 and a new directory 0700 (the test
        sets `umask 077` like `main()` and restores the old umask afterwards).
    *   Normalisation of `yes` (becomes `"True"`) and `012` (becomes `"10"`),
        asserted as lossy results; `null` names, `date` and `datetime` objects
        (also with a time zone, and the string `2027-01-15 10:00`), `None` for
        title and description, empty or duplicate field names, a field without a
        type, `items` that is not a list, a string `done`. Unknown keys are
        kept and come last.
    *   `normalize_card` time stamps: in an area, a date-only or missing
        `moved_on` becomes `mtime`; on the board, `moved_on` becomes null; an
        impossible date such as `2027-02-30` becomes `None`; a `datetime` value
        for `due` becomes its date.
    *   A round trip: the dumper writes `due`, `created` and `moved_on` as
        quoted strings, and a long title stays on one line.
    *   `valid_id`: accepts eight lowercase hex characters, rejects `../x`,
        upper case and `default` (unless `allow_default`). `list_ids` ignores
        other file names.
    *   Multi-line strings come out in block style (the test uses strings the
        emitter does not have to quote).

#### 21. `tests/test_store.py` (Create)

*   **Type / Scope**: unit tests on a temporary directory.
*   **Proposed Changes**:
    *   Every change method on the happy path, plus its rule errors:
        non-empty column, last column, "default" category, invalid colour, a
        malformed ID (`RuleError`), an unknown ID (`NotFound`), an `area` outside
        `AREAS`, a title over 1,000 characters, an `update_card` body with a
        missing key, a malformed date or a non-boolean `done`, a negative
        `index`, and `move_card` on a parked card. An over-limit value that is
        unchanged is accepted.
    *   A stale version (also a malformed one) raises `StaleError` and writes
        nothing.
    *   **Write failure:** `files.write_yaml` patched to raise leaves memory and
        version unchanged and sets `Store.failed`. A second change is then
        refused with `StoreFailed` without file access, a read still works, and
        a failure at step 1 of a one-step operation sets the flag too.
    *   **Crash test:** for each operation in the write order table and each of
        its file steps *n*, the test counts the calls of `files.write_yaml` and
        `files.delete`, and raises `SystemExit` after call *n* has completed
        (each case wraps the operation in `assertRaises(SystemExit)`). Then a
        fresh `Store` opens the same directory. The test checks that the card
        exists exactly once, in the expected place, and that no data is lost.
        Create card uses the first column, because R7 puts an unreferenced
        card there. The expected place per operation follows from the repair
        rules: create after step 1 gives the new card at the end of the first
        column (R7); park and restore give the old place until `columns.yaml`
        is written and the new place after it (R3); an area-to-area move gives
        the destination after step 1 (R4); a delete gives the deleted state
        after step 1 (R5). `SystemExit` unwinds the stack, so this simulates a
        stop between file steps; the `finally` cleanup of a temporary file still
        runs, which a real kill would skip. One extra case runs the store in a
        subprocess that calls `os._exit` after call *n* and checks the restart.
        It includes the case of an area-to-area move interrupted between its two
        steps (R4 keeps the destination copy).
    *   Each repair rule (R1 to R7) is tested separately.
    *   Parking from the board, moving between areas, restoring, parking into
        the same area (error) and editing a parked card (error).
    *   **Lazy loading:** after `Store.open`, no area file has been parsed (the
        tab counts are right and `loaded` is false). The first read that needs
        content loads all areas once. A corrupt area file goes to `broken/` at
        that load, drops out of the counts, and raises `broken_count` to 1.
        Parking a board card, an area-to-area move and deleting a parked card do
        not trigger the load. An area-to-area move of a corrupt file moves it to
        `broken/` and raises `RuleError`.
    *   **Time stamps:** `moved_on` has microseconds and UTC; a restore clears
        it.
    *   A corrupt card goes to `broken/`. A corrupt `columns.yaml` raises
        `StartupError` that names the file and the line. A missing `columns.yaml`
        or `config.yaml` raises `StartupError` when card files exist, and is
        created only on a first start.
    *   `search_text` covers every searchable part. Area paging, sorting by
        `moved_on` and search across all three areas (with the area label) are
        tested.

#### 22. `tests/test_render.py` (Create)

*   **Type / Scope**: unit tests.
*   **Proposed Changes**:
    *   The tests run without a Flask app context.
    *   `<script>` and `<b>` come out as text; `<javascript:alert(1)>` and
        `<a@b.c>` appear as typed; `<https://x.org>` keeps its angle brackets
        around a link; `&amp;` shows as `&` and `&lt;b&gt;` as the text `<b>`.
    *   `[x](javascript:alert(1))` has no href; so have entity-encoded and
        whitespace-split schemes, `data:` URLs, a reference-style link, `//host`
        and `/path`.
    *   `mailto:` links work; `<img>` becomes a link; every link has
        `target="_blank"` and `rel="noopener noreferrer"`.
    *   `https://example.com.` links without the dot; a bare URL inside a code
        span and inside link text is not linked twice; `[t](https://x.org)`
        and `[https://a.org](https://b.org)` are one link each;
        `https://d.org/a_b_c` keeps its underscores.
    *   `**b**` gives `<strong>`; fenced code and nested emphasis work.
    *   Titles: `# x`, `___`, `[id]: http://x.org` and an indented line stay
        text; the result has no outer `<p>`.

#### 23. `tests/test_web.py` (Create)

*   **Type / Scope**: tests with the Flask test client.
*   **Proposed Changes**:
    *   A POST without `X-MeKan` gets 403 (with an allowed Host). A wrong Host
        gets 400, with or without the header. A body that is not a JSON object
        gets 400.
    *   Error mapping: an unknown URL gets 404, a wrong method 405, bad JSON
        400, a body over 1 MB 413 (sent with `Content-Type: application/json`
        and `X-MeKan: 1`, so the size check answers), and none of them is
        logged as a traceback.
    *   Stale requests get 409. A rule error gets 400. After a patched write
        failure every change gets 500 and a page shows the write-problem banner.
    *   Each reply has the keys of the reply table in "HTTP interface".
    *   `Content-Security-Policy` is present on `GET /`, on a JSON reply and on
        a 404.
    *   A corrupt area file loaded by the first area request shows the broken
        files banner with count 1 on the next page.
    *   **Timing check:** `GET /` with 300 cards, and `GET /api/area/archive` and
        `GET /api/search?q=toner` with 5,000 parked cards. The fixtures come from
        `tests/helpers.py`. One warm-up request runs first (it includes the lazy
        load); only the later requests are timed. The test prints the times as a
        hint (target: under 100 ms each). It fails only above 10 s, as a hang
        check, not as a timing limit.
    *   **Host check:** a loopback bind (`127.0.0.1`, `::1` or `localhost`)
        accepts `127.0.0.1`, `localhost` and `[::1]` with and without a port,
        also as `LOCALHOST.`, and answers 400 for another host. A bind to a single
        other address accepts that address. A wildcard bind accepts any host.

#### 24. `tests/test_import.py` and `tests/data/wekan_sample.json` (Create)

*   **Type / Scope**: import tests with a small, hand-made export.
*   **Proposed Changes**:
    *   The sample is a small, hand-made export in the structure of the real
        export, with these contents:

        | Item | Content |
        |---|---|
        | Lists | 5: one normal list without a colour, "Archive", "Attic", "Backlog", one archived list |
        | Cards | 8: one archived by WeKan, two with colours, one without a colour, one whose `dueAt` carries a time |
        | Checklists | 1, with 3 items |
        | Custom fields | 2 definitions; values on 2 cards (one card with two values, one with an empty value) |
        | Swimlanes | 2 |

        No data from the author's real board is committed.
    *   The test checks columns, categories, the colour table, dates, checklist
        order, area placement, `moved_on` (the fallback chain `archivedAt`,
        `dateLastActivity`, `modifiedAt` for parked cards; null on the board),
        `created`, the board title, archived lists, the default column colour,
        custom field values and the skip report.
    *   After the import, `Store.repairs` and `broken_count` are empty. A
        second run on the same directory exits with code 1.

#### 25. `README.md` (Create)

*   **Type / Scope**: user and reviewer documentation.
*   **Proposed Changes**:
    *   Installation: `zypper install python314 python314-Flask
        python314-PyYAML python314-Markdown` (PyYAML must have its libyaml
        bindings; MeKan stops with a message otherwise).
    *   Starting MeKan, and the command-line options.
    *   The working directory layout and the YAML formats (copied from this
        design), the files' modes (0600, directories 0700), the exact Markdown
        rules, the repair rules, and the banners (files in `broken/`, write
        problem).
    *   The rule to stop MeKan before editing files by hand.
    *   Backup advice.
    *   An explanation of the Flask "development server" warning.
    *   The WeKan import.
    *   How to run the tests from the project root.

#### 26. `tests/helpers.py` (Create)

*   **Type / Scope**: shared test fixtures.
*   **Proposed Changes**:
    *   Builds a working directory with 300 board cards, and one with 5,000
        parked cards (spread over the three areas, some containing "toner"),
        in a temporary directory. `test_web.py` uses them for the timing check.
    *   Tests import it with `from tests import helpers`. `tests/__init__.py`
        (empty) makes `tests` a package.

#### 27. `ruff.toml` (Create)

*   **Type / Scope**: lint settings.
*   **Proposed Changes**: ruff 0.17 (`python314-ruff`) enables a broad rule
    set by default. Two of its rules contradict this design and are ignored:
    `EXE001` (every Python file has the shebang, but only the two programs
    are executable) and `TRY004` (`normalize_config` and `normalize_columns`
    raise `ValueError` for every structural problem, also for a wrong type).
    Further ignores need a reason in a comment.

#### 28. `Dockerfile` and `.containerignore` (Create)

*   **Type / Scope**: container image for running MeKan on the author's host
    with rootless Podman (added after the first implementation, at the
    author's request).
*   **Proposed Changes**:
    *   Base image `registry.opensuse.org/opensuse/tumbleweed`. The packages
        `python314`, `python314-Flask`, `python314-PyYAML` and
        `python314-Markdown` come from the Tumbleweed repository with
        `zypper`, so the policy is kept inside the image too.
    *   The image holds only the program: the five modules, `wekan_import.py`,
        `templates/` and `static/`, copied by name. The working directory is
        never part of the image; it is the volume `/data`. `.containerignore`
        also excludes `wekan-export-board.json`, the tests and the design.
    *   `ENTRYPOINT ["/usr/bin/python3.14", "/app/mekan.py", "/data"]`, with
        `--host 127.0.0.1 --port 8085` as the default `CMD`.
    *   **Network (decided during implementation):** the container uses the
        host's network (`--network=host`). MeKan then binds `127.0.0.1` on the
        host itself, and the Host check stays on. A published port would need
        a wildcard bind inside the container, which switches the Host check
        off.
    *   **User:** the process runs as root inside the container. With rootless
        Podman that is the host user, so the files in the volume belong to that
        user (mode 0600 as always). The volume gets the SELinux label `:Z`.
    *   **Time zone:** the container uses the host's time zone (`--tz=local`),
        because MeKan shows `moved_on` and imports WeKan dates as local dates.
    *   `podman stop` sends SIGTERM, which MeKan handles like Ctrl-C.

#### 29. `contrib/mekan.container` (Create)

*   **Type / Scope**: Podman Quadlet unit for autostart as the user.
*   **Proposed Changes**: copied to `~/.config/containers/systemd/`, it makes
    systemd generate the user service `mekan.service` that runs the image with
    the settings of file 28 and the volume `%h/mekan-board:/data:Z`. It is
    started at boot (`WantedBy=default.target`, plus `loginctl enable-linger`
    so the user's services start without a login). The README documents
    building, updating and starting.

### Verification Plan

*   **Build:** none. `python3.14 -m py_compile *.py` checks the syntax.
*   **Unit tests:** `python3.14 -m unittest discover -s tests -v` on the
    Tumbleweed VM (test data paths come from `__file__`), after installing
    `python314`, `python314-Flask`,
    `python314-PyYAML` and `python314-Markdown` with `zypper`.
*   **Self-checks:** `python3.14 render.py` and `python3.14 files.py`.
*   **Static analysis:** `ruff check .` (the Tumbleweed package `python314-ruff`;
    accepted by the author for development only).
*   **Container:** as a normal user, `podman build`, start through the Quadlet
    unit, check that the volume files belong to the user, and restart the
    user's service manager (`systemctl restart user@<uid>`, as at a boot
    with linger) to see MeKan start without a login.
*   **Crash safety:** the crash test in `test_store.py` covers every file
    step of every multi-file operation, with the `SystemExit` limits described
    there and one `os._exit` case.
*   **Write cost:** measure the time to write one card file with `fsync` and a
    directory flush on the VM's file system (btrfs). Expected under 10 ms
    (measured: 1.6 ms on average). A value of 10–50 ms is noted in the review;
    above 50 ms, tell the author.
*   **Manual browser test (Firefox on the VM):** walk through CUJs 1 to 7 and
    5b (the area-to-area move) of the Critical User Journeys section. Check:
    *   Drag and drop within and between columns.
    *   Column reordering.
    *   Checklist item reordering.
    *   Date colours, with the system date set forward.
    *   Two tabs triggering the stale banner.
    *   Quick consecutive saves of two fields: the second is built from the
        first reply, and nothing is lost.
    *   The chain stops after a failed save (a move after stopping the server),
        and a 400 (a duplicate field name) does not stop it.
    *   The write-problem banner and the broken files banner.
    *   No Content-Security-Policy violation in the browser console.
    *   Restore and park from an area row.
    *   The developer tools Network tab shows how long every save takes (target:
        under 100 ms; misses are noted in the review).
    *   Start MeKan with `--host` and `--port` for another address and port, and
        open it from another machine to check the Host rules.
*   **Import:** on the test VM, where the libraries are installed, run
    `wekan_import.py` on the real export of the author's board
    (`wekan-export-board.json`). The author allowed copying the export to the
    VM for this; the normal code copy excludes it.
    Expected result: 4 columns with 30 cards,
    and 725 (Archive), 94 (Attic) and 67 (Backlog) parked cards. Start
    MeKan on the result and compare it with WeKan on ten sample cards: titles,
    due dates, checklist order, and the card counts per column and area. The
    export contains private data, so it stays out of the repository and out of
    the test data.

--------------------------------------------------------------------------------

*Drafted with EGM*
