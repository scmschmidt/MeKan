# MeKan

A small kanban board for one person, written in Python (Flask). It replaces
WeKan for daily use: columns, cards with Markdown, due and end dates,
checklists and text fields, three storage areas (Archive, Attic, Backlog), and
search. The data are plain YAML files in one directory. There is no database
and no login.

The design, with every decision and its reason, is
[docs/designs/mekan.md](docs/designs/mekan.md).

## Installation (openSUSE Tumbleweed)

```sh
zypper install python314 python314-Flask python314-PyYAML python314-Markdown
```

Nothing else is needed: no PyPI packages and no JavaScript libraries. PyYAML
must have its libyaml bindings (the Tumbleweed build has them). Without them
MeKan stops with the message "PyYAML without libyaml bindings".

## Starting MeKan

```sh
./mekan.py [DIRECTORY] [--host HOST] [--port PORT]
```

* `DIRECTORY`: the working directory with the board data (default: the current
  directory). It is created if it does not exist. On a first start (no card
  files) MeKan creates a board with the columns "To Do", "Doing" and "Done".
* `--host`: the IP address to listen on, or `localhost` (default `127.0.0.1`).
* `--port`: the port (default `8085`).

Then open `http://127.0.0.1:8085/` in the browser. Stop MeKan with Ctrl-C or
`kill` (SIGTERM); both finish a change that is still being written.

MeKan has **no authentication**. With the default address only programs on
this computer can reach it. With any other address everyone who can reach that
address can read and change the board; MeKan logs a warning at every start in
that case. Only one MeKan can use a directory at a time (`.mekan.lock`). For a
second board, start a second MeKan with another directory and port.

### The "development server" warning

MeKan uses Flask's built-in web server. Flask calls it a development server
because it is not meant for many users on the internet. For one person on
their own computer it is enough, and it needs no extra package. MeKan never
runs Flask's debug mode.

## Running in a container (rootless Podman)

The `Dockerfile` builds an image from the openSUSE Tumbleweed base image with
the same four Tumbleweed packages. The image holds only the program; the
board data stay in a directory on the host that is mounted at `/data`.
Everything below runs as your normal user, not as root.

**Build the image** (from the project directory):

```sh
podman build -t localhost/mekan:latest .
```

**Try it once by hand:**

```sh
mkdir -p ~/mekan-board
podman run --rm --network=host --tz=local \
    -v ~/mekan-board:/data:Z localhost/mekan:latest
```

Open `http://127.0.0.1:8085/`, stop with Ctrl-C. Notes on the options:

* `--network=host`: MeKan listens on `127.0.0.1` of the host itself. This keeps
  its Host check (protection against other web pages) switched on. Do not use
  `-p`: a published port would need MeKan to listen on all addresses inside the
  container, which switches the check off.
* `--tz=local`: dates are shown in your time zone.
* `-v ~/mekan-board:/data:Z`: the working directory. `:Z` sets the SELinux
  label so the container may use it. Inside the container MeKan runs as root,
  which rootless Podman maps to you, so the files belong to you (mode 0600).
* Other address or port: append the arguments, for example
  `localhost/mekan:latest --host 127.0.0.1 --port 8090`.

On a new directory the board title is "data" (the name of the directory
inside the container); change it on the config page.

**Start at boot as a user service** (Podman Quadlet, Podman 4.4 or newer):

```sh
mkdir -p ~/.config/containers/systemd
cp contrib/mekan.container ~/.config/containers/systemd/
systemctl --user daemon-reload          # generates mekan.service
systemctl --user start mekan
loginctl enable-linger "$USER"          # start your services at boot, without a login
```

`contrib/mekan.container` uses `~/mekan-board` as the working directory and
`127.0.0.1:8085`; edit `Volume=` and `Exec=` there to change them, then run
`systemctl --user daemon-reload` and `systemctl --user restart mekan`. The
service starts automatically because the file has `WantedBy=default.target`
(a generated unit is not "enabled" with `systemctl enable`).

* Status and log: `systemctl --user status mekan`, `journalctl --user -u mekan`,
  and `~/mekan-board/mekan.log`.
* Stop: `systemctl --user stop mekan` (MeKan finishes a running change first).

**Update the image** after changing or pulling the code:

```sh
podman build -t localhost/mekan:latest .
systemctl --user restart mekan
podman image prune -f                   # remove the old, untagged image
```

To pick up a newer Tumbleweed base image and packages, add `--pull` to
`podman build`.

**WeKan import in the container** (the target must be a new, empty directory):

```sh
mkdir ~/mekan-board
podman run --rm --tz=local -v ~/mekan-board:/data:Z \
    -v ./export.json:/import/export.json:ro,Z \
    --entrypoint /usr/bin/python3.14 localhost/mekan:latest \
    /app/wekan_import.py /import/export.json /data
```

## Using it

* **Board:** drag cards between columns and drag columns by their header. "+
  Add card" creates a card and opens it. The ⇥ icon on a card moves it to an
  area, × deletes it. The column menu (⋯) renames, recolours or deletes a
  column (only an empty one).
* **Card dialog:** click a card. Each part is edited on its own: click the
  text (or ✎), edit, then Save or Ctrl+Enter; Esc cancels that part. Category
  and dates are saved as soon as they change. "Add field…" adds a template
  field, a text field or a checklist; click a field's name to rename it.
* **Dates:** the due and end date labels turn yellow on the day before and red
  on the day and after.
* **Archive page:** the three areas Archive, Attic and Backlog as tabs, newest
  first. A card can move to another area, go back to a column ("Restore to
  column…"), or be deleted. A parked card is read-only; restore it to edit it.
* **Search:** on the board, typing fades the cards that do not match. On the
  archive page, typing searches all three areas at once. "/" jumps into the
  search box, Esc clears it.
* **Config page:** the board title, the date format, the categories (a card's
  background colour) and the template fields that every new card gets.
  Deleting a category makes its cards show as "default".
* **Two tabs:** if another tab changed the board, a save is refused with "The
  board was changed in another tab. Copy unsaved text, then reload." Nothing
  is overwritten.

## The working directory

```text
config.yaml        board title, date format, categories, template
columns.yaml       the columns in order, each with its card IDs in order
cards/<id>.yaml    one file per card on the board
archive/<id>.yaml  one file per parked card, the same format
attic/<id>.yaml
backlog/<id>.yaml
broken/            files MeKan could not read (set aside, never deleted)
mekan.log          the log (1 MB, three old files kept)
.mekan.lock        the instance lock
```

Every file is created with mode 0600 and every directory with mode 0700. Every
write goes to a temporary file first, which is flushed to disk and then renamed
over the real file, so a file is never half written.

### File formats

```yaml
# config.yaml
schema: 1
title: "MeKan"
date_format: "YYYY-MM-DD"      # or DD.MM.YYYY or MM/DD/YYYY
categories:                    # order = order on the config page
  - {id: default, name: default, color: "#ffffff"}   # "default" is fixed
  - {id: 7c21e0aa, name: Urgent, color: "#f4a3a3"}
template:                      # empty fields copied to every new card
  - {type: text, name: Notes}
  - {type: checklist, name: Tasks}
```

```yaml
# columns.yaml
schema: 1
columns:
  - id: 1b3f9e20
    name: To Do
    color: "#dfe3e6"
    cards: [3f9a0c1e, 9d00b7a2]   # top to bottom
```

```yaml
# cards/<id>.yaml (and archive/, attic/, backlog/)
id: 3f9a0c1e                       # the same as the file name
title: "Fix **printer** config"
category: 7c21e0aa                 # an unknown ID is shown as "default"
due: "2027-01-15"                  # YYYY-MM-DD or null
end: null
description: |
  See https://example.com
fields:                            # in display order, names unique per card
  - {type: text, name: Notes, text: "..."}
  - type: checklist
    name: Tasks
    items:
      - {text: "Order toner", done: true}
      - {text: "Install", done: false}
created: "2026-12-29T14:03:11.250000Z"  # UTC
moved_on: null                     # UTC; when it entered its area; null on the board
```

IDs are eight lowercase hexadecimal characters. Unknown keys in a file are
kept. Values of the wrong type are converted when the file is loaded, and the
fix is logged (for example `title: yes` becomes the text "True").

### Editing files by hand

**Stop MeKan first.** MeKan keeps everything in memory and does not notice
changes made while it runs; its next save overwrites them.

### Backups

Backups are your job. Copy the working directory (while MeKan is stopped, or
at least between changes), or keep it in git. Restoring is copying it back.

## Markdown

Titles, descriptions and text fields are Markdown (Python-Markdown with fenced
code, sane lists and "a line break is a line break"). Titles allow only inline
Markdown: bold, italic, code and links; `# x` or `- a` in a title stays text.

* Raw HTML is shown as text, never as HTML. `<https://x.org>` keeps its angle
  brackets around a link. HTML entities such as `&amp;` show as their
  character.
* Bare `http://` and `https://` addresses become links; a trailing `. , ; : ) ]`
  is not part of the link.
* Only `http:`, `https:` and `mailto:` links are links. Any other target
  (`javascript:`, `data:`, `/path`, `//host`, …) is shown as plain text.
* Images are shown as links to the image. Every link opens in a new tab.

## When something goes wrong

At every start MeKan checks the directory and repairs what an interrupted
change can leave behind. Every repair is one line in `mekan.log`:

* R1: leftover temporary files (`.*.tmp`) are deleted.
* R2: if there is no column, a column "Recovered" is created.
* R3: a card in `cards/` and in an area: if a column lists it, it stays on the
  board; otherwise it stays in the area.
* R4: a card in two areas: the copy that entered its area later stays.
* R5: a column entry for a card file that does not exist is removed.
* R6: a card listed twice in the columns keeps its first place.
* R7: a card file on the board that no column lists goes to the first column.

Banners at the top of the page:

* **"N files were set aside in broken/ since the start"**: MeKan could not
  read these files and moved them to `broken/`. Look at them, fix them, stop
  MeKan, and move them back into `cards/` or an area directory.
* **"MeKan has a write problem. Restart it."**: a file could not be written
  (disk full, permissions, …). MeKan refuses further changes until it is
  restarted, so nothing is lost silently. Fix the cause, then restart; the
  repair rules finish or undo the interrupted change.

A damaged or missing `config.yaml` or `columns.yaml` stops the start with a
message that names the file. MeKan creates these files only on a first start,
never as a replacement when cards exist.

## Importing from WeKan

Export the board in WeKan (board menu, "Export board", JSON), then:

```sh
./wekan_import.py export.json ~/mekan-board
./mekan.py ~/mekan-board
```

The target must be a new or empty directory. Lists become columns, except the
lists named "Archive", "Attic" and "Backlog", whose cards go to the areas of
the same name (the names are constants at the top of the script). Cards that
WeKan archived go to the Archive area. Card colours become categories,
checklists become checklist fields, and text custom fields become text fields.
Labels, members, comments, attachments and swimlanes are not imported; the
script prints how many of each were skipped. At the end it opens the result the
way MeKan does and fails with an error if MeKan would have to repair anything.

## Tests (for developers)

From the project root, on Tumbleweed:

```sh
python3.14 -m unittest discover -s tests -v
python3.14 files.py && python3.14 render.py      # self-checks
ruff check .                                     # python314-ruff, development only
```

The tests use only the standard library `unittest`. The timing test prints the
measured times as a hint and fails only above 10 s.
