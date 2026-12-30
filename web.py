#!/usr/bin/python3.14
"""Flask routes for MeKan: pages, the JSON API, request checks and errors.

A route checks its input, calls exactly one store method, and renders the
reply from the deep copies the store returns, after the store lock is
released. web.py never touches files.
"""

import logging
from datetime import datetime

import jinja2
from flask import Flask, abort, jsonify, render_template, request
from markupsafe import Markup, escape
from werkzeug.exceptions import HTTPException

import files
import store as store_module
from render import render_block, render_inline
from store import AREAS, RuleError, StaleError, StoreFailed, format_date

log = logging.getLogger("mekan")

LOOPBACK = ("127.0.0.1", "::1", "localhost")
WILDCARD = ("0.0.0.0", "::", "")

CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
       "img-src 'self'; frame-ancestors 'none'")
STALE_MESSAGE = "The board was changed in another tab. Copy unsaved text, then reload."
WRITE_PROBLEM = "MeKan has a write problem. Restart it."


def allowed_hosts(bind_host: str) -> set[str] | None:
    """The Host header names accepted for a bind address; None means any."""
    host = bind_host.strip("[]").lower()
    if host in WILDCARD:
        return None
    if host in LOOPBACK:
        return set(LOOPBACK)
    return {host, "127.0.0.1", "localhost"}


def host_of(header: str) -> str:
    """The host part of a Host header: no port, no brackets, lowercased, no trailing dot."""
    header = header.strip().lower()
    if header.startswith("["):
        host = header[1:header.find("]")] if "]" in header else header[1:]
    else:
        host = header.rsplit(":", 1)[0] if ":" in header else header
    return host.rstrip(".")


def text_color(background: str) -> str:
    """Black or white text, by the WCAG relative luminance of the background."""
    try:
        channels = [int(background[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    except (TypeError, ValueError):
        return "#000000"
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    luminance = 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]
    return "#ffffff" if luminance < 0.179 else "#000000"


def checklist_counts(card: dict) -> tuple[int, int]:
    """(done, total) over all checklist items of a card."""
    items = [i for f in card["fields"] if f["type"] == "checklist" for i in f["items"]]
    return sum(1 for i in items if i["done"]), len(items)


def has_field_text(card: dict) -> bool:
    return any(f["type"] == "text" and f["text"].strip() for f in card["fields"])


def local_date(stamp: str | None) -> str:
    """A UTC time stamp as the local ISO date."""
    if not stamp:
        return ""
    return datetime.fromisoformat(stamp).astimezone().date().isoformat()


def card_parts(card: dict) -> dict:
    """The rendered Markdown parts of a card, for the dialog."""
    return {"title": render_inline(card["title"]),
            "description": render_block(card["description"]),
            "fields": {f["name"]: render_block(f["text"])
                       for f in card["fields"] if f["type"] == "text"}}


def create_app(store: store_module.Store, host: str) -> Flask:
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 1_000_000
    hosts = allowed_hosts(host)

    # ------------------------------------------------------------ templates

    @jinja2.pass_context
    def search_text_filter(context: jinja2.runtime.Context, card: dict) -> str:
        return store_module.search_text(card, context["board_config"])

    @jinja2.pass_context
    def date_filter(context: jinja2.runtime.Context, iso: str | None) -> str:
        return format_date(iso, context["board_config"]["date_format"])

    app.jinja_env.filters.update(
        md_inline=render_inline, md_block=render_block, date=date_filter,
        text_color=text_color, search_text=search_text_filter, local_date=local_date)
    app.jinja_env.globals.update(
        category_of=store_module.category_of, checklist_counts=checklist_counts,
        has_field_text=has_field_text, AREAS=AREAS, DATE_FORMATS=files.DATE_FORMATS)

    @app.context_processor
    def banners() -> dict:
        return {"broken_count": store.broken_count, "store_failed": store.failed}

    def card_html(card: dict, config: dict) -> Markup:
        return Markup(render_template("_card.html", card=card, board_config=config))

    def rows_html(rows: list[tuple[dict, str]], config: dict, show_area: bool) -> str:
        return "".join(render_template("_archive_row.html", card=card, row_area=area,
                                       show_area=show_area, board_config=config)
                       for card, area in rows)

    def dialog_data(config: dict) -> dict:
        return {"categories": config["categories"], "template": config["template"]}

    # ------------------------------------------------------- request checks

    @app.before_request
    def check_request():
        if hosts is not None and host_of(request.headers.get("Host", "")) not in hosts:
            abort(400, "This host name is not allowed.")
        if request.method == "POST":
            if not request.is_json or request.headers.get("X-MeKan") != "1":
                abort(403, "Requests must be JSON with the header X-MeKan: 1.")
            if not isinstance(request.get_json(), dict):
                abort(400, "The request body must be a JSON object.")

    @app.after_request
    def add_csp(response):
        response.headers["Content-Security-Policy"] = CSP
        return response

    # ---------------------------------------------------------- input help

    def body() -> dict:
        return request.get_json()

    def need(data: dict, key: str, kind: type | tuple = str):
        if key not in data:
            raise RuleError(f"The request has no '{key}'.")
        value = data[key]
        if not isinstance(value, kind) or (kind is int and isinstance(value, bool)):
            raise RuleError(f"'{key}' has the wrong type.")
        return value

    def need_id(data: dict, key: str) -> str:
        value = need(data, key)
        if not files.valid_id(value):
            raise RuleError(f"Malformed ID in '{key}'.")
        return value

    def need_area(value) -> str:
        if value not in AREAS:
            raise RuleError("Unknown storage area.")
        return value

    def offset_arg() -> int:
        value = request.args.get("offset", "0")
        if not value.isdigit():
            raise RuleError("The offset must be a whole number of 0 or more.")
        return int(value)

    def reply(version: str, **parts) -> tuple:
        return jsonify(version=version, **parts), 200

    def card_reply(version: str, result: dict) -> tuple:
        card, config = result["card"], result["config"]
        return reply(version, card=card, card_html=card_html(card, config),
                     parts=card_parts(card))

    # ------------------------------------------------------------- pages

    @app.get("/")
    def board_page():
        config, columns, cards, version = store.board_page()
        return render_template("board.html", board_config=config, columns=columns,
                               cards=cards, version=version, page="board",
                               dialog_data=dialog_data(config))

    @app.get("/archive")
    def archive_page():
        area = need_area(request.args.get("area", "archive"))
        config, columns, cards, has_more, counts, version = store.archive_page(area, 0)
        return render_template("archive.html", board_config=config, columns=columns,
                               area=area, rows=cards, has_more=has_more, counts=counts,
                               version=version, page="archive",
                               dialog_data=dialog_data(config))

    @app.get("/config")
    def config_page():
        config, usage, version = store.config_page()
        return render_template("config.html", board_config=config, usage=usage,
                               version=version, page="config")

    # ------------------------------------------------------------ reads

    @app.get("/api/area/<area>")
    def area_rows(area):
        need_area(area)
        config, cards, has_more = store.area_page(area, offset_arg())
        return jsonify(rows_html=rows_html([(c, area) for c in cards], config, False),
                       has_more=has_more)

    @app.get("/api/search")
    def search():
        offset = offset_arg()
        config, rows, has_more = store.search_areas(request.args.get("q", ""), offset)
        return jsonify(rows_html=rows_html(rows, config, True), has_more=has_more)

    @app.get("/api/card/<card_id>")
    def card(card_id):
        if not files.valid_id(card_id):
            raise RuleError("Malformed card ID.")
        data, place = store.card(card_id)
        return jsonify(card=data, parts=card_parts(data), place=place)

    # ----------------------------------------------------------- changes

    @app.post("/api/card/create")
    def card_create():
        data = body()
        column_id = need_id(data, "column_id")
        return card_reply(*store.create_card(data.get("version"), column_id))

    @app.post("/api/card/update")
    def card_update():
        data = dict(body())
        version = data.pop("version", None)
        need_id(data, "id")
        return card_reply(*store.update_card(version, data))

    @app.post("/api/card/move")
    def card_move():
        data = body()
        card_id, column_id = need_id(data, "card_id"), need_id(data, "column_id")
        index = need(data, "index", int)
        version, _ = store.move_card(data.get("version"), card_id, column_id, index)
        return reply(version)

    @app.post("/api/card/park")
    def card_park():
        data = body()
        card_id, area = need_id(data, "card_id"), need_area(data.get("area"))
        version, _ = store.park_card(data.get("version"), card_id, area)
        return reply(version)

    @app.post("/api/card/restore")
    def card_restore():
        data = body()
        card_id, column_id = need_id(data, "card_id"), need_id(data, "column_id")
        version, result = store.restore_card(data.get("version"), card_id, column_id)
        return reply(version, card_html=card_html(result["card"], result["config"]),
                     column_id=result["column_id"])

    @app.post("/api/card/delete")
    def card_delete():
        data = body()
        card_id = need_id(data, "card_id")
        version, _ = store.delete_card(data.get("version"), card_id)
        return reply(version)

    def column_reply(version: str, result: dict) -> tuple:
        cards = {c["id"]: c for c in result["cards"]}
        html = render_template("_column.html", column=result["column"], cards=cards,
                               board_config=result["config"])
        return reply(version, column_html=html)

    @app.post("/api/column/create")
    def column_create():
        data = body()
        name, color = need(data, "name"), need(data, "color")
        return column_reply(*store.create_column(data.get("version"), name, color))

    @app.post("/api/column/update")
    def column_update():
        data = body()
        column_id = need_id(data, "column_id")
        name, color = need(data, "name"), need(data, "color")
        return column_reply(*store.update_column(data.get("version"), column_id, name, color))

    @app.post("/api/column/move")
    def column_move():
        data = body()
        column_id, index = need_id(data, "column_id"), need(data, "index", int)
        version, _ = store.move_column(data.get("version"), column_id, index)
        return reply(version)

    @app.post("/api/column/delete")
    def column_delete():
        data = body()
        column_id = need_id(data, "column_id")
        version, _ = store.delete_column(data.get("version"), column_id)
        return reply(version)

    @app.post("/api/config/update")
    def config_update():
        data = dict(body())
        version = data.pop("version", None)
        version, result = store.update_config(version, data)
        return reply(version, config=result["config"])

    # ------------------------------------------------------------ errors

    def error(status: int, message: str, **extra):
        if request.path.startswith("/api/"):
            return jsonify(error=message, **extra), status
        page = (f"<!doctype html><title>MeKan: {status}</title>"
                f"<h1>{status}</h1><p>{escape(message)}</p><p><a href=\"/\">Board</a></p>")
        return page, status

    @app.errorhandler(HTTPException)
    def http_error(e: HTTPException):
        return error(e.code or 500, e.description or e.name)

    @app.errorhandler(StaleError)
    def stale(e: StaleError):
        return error(409, STALE_MESSAGE, version=e.current_version)

    @app.errorhandler(RuleError)
    def rule(e: RuleError):
        return error(400, str(e))

    @app.errorhandler(store_module.NotFound)
    def not_found(e: store_module.NotFound):
        return error(404, f"Not found: {e}")

    @app.errorhandler(StoreFailed)
    def refused(_e: StoreFailed):
        return error(500, WRITE_PROBLEM)

    @app.errorhandler(OSError)
    def os_error(e: OSError):
        if store.failed:  # a file step failed; the store logged it
            return error(500, WRITE_PROBLEM)
        return internal(e)

    @app.errorhandler(Exception)
    def internal(e: Exception):
        log.exception("internal error on %s %s", request.method, request.path)
        return error(500, "Internal error, see mekan.log")

    return app
