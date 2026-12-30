# MeKan

A small single-user kanban board in Python (Flask), a replacement for WeKan. It runs on one person's machine
and stores data as YAML files. **The design is `docs/designs/mekan.md`. It is the source of truth** for
requirements, decisions and the implementation plan. Read it before changing anything. If code and design
disagree, change the design first and say so.

## Rules from company policy (must never be broken)

- The code is reviewed by the author, so it is **Python first**. HTML, CSS and JavaScript only where needed.
- **Only packages from the openSUSE Tumbleweed repository.** No PyPI, no npm, no JavaScript framework or
  library, nothing loaded from external pages. Allowed: `python314`, `python314-Flask` (with Werkzeug and
  Jinja2), `python314-PyYAML` (with libyaml), `python314-Markdown`. Development only: `python314-ruff`.
- Data are local YAML files. No database.

## Conventions

- Target: Python 3.14 on Tumbleweed. Programs start with `#!/usr/bin/python3.14`.
- Tests use the standard library `unittest`. Run them from the project root:
  `python3.14 -m unittest discover -s tests -v`. Lint: `ruff check .`.
- Readability is more important than compact code. Comment the intent. English only (UI, code, comments).
- Build in the phase order of the design section "Build order". Each phase ends with a passing test command.
- Never use Flask's debug mode. Never write data files without the atomic write in `files.py`.

## Decisions already made (do not re-open without the author)

- Three storage areas Archive, Attic, Backlog, one directory each; parked cards load lazily on first use.
- No authentication, one user, localhost (`127.0.0.1:8085` by default, set with `--host` and `--port`).
- The amount of JavaScript is not capped. Each card field is edited on its own (as in WeKan).
- Due and end dates are coloured labels, not the card background (the category sets the background).
- Timing figures are targets, not limits enforced by failing tests.

## Test machine and private data

- A Tumbleweed VM for development and testing: `ssh root@192.168.56.129` (key login). Packages from the
  Tumbleweed repository may be installed there for development and testing. This machine does not have the
  libraries, so run the tests on the VM. Copy the code there with `rsync`.
- Version control: the author syncs this directory into git on another system. No git setup is needed here.
- `wekan-export-board.json` is the author's real WeKan export. **It is private.** Never commit it, never copy it
  into tests or test data, never send its content anywhere. Use it only to run `wekan_import.py`, on this
  machine or on the test VM (the author allowed copying it there for the import). The normal code copy to the
  VM excludes it: `rsync --exclude wekan-export-board.json`.
