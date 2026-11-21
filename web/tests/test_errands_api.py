"""Errands through the page's API, kept in the user's store: the errands scenario's first half,
the user's side (add "pick up dry cleaning" due Friday, see it, tick one off, edit one), unticking and dropping, the input checks
(lengths, dates, control characters, unknown fields), and text that looks like SQL or HTML kept
as plain text. The data layer is the only code that writes the errands table."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

from web.tests.conftest import TODAY

REPO = Path(__file__).resolve().parents[2]


def ids(page, **query):
    path = "/api/errands" + (f"?state={query['state']}" if query else "")
    return [(e["title"], e["state"]) for e in page.get(path).json["errands"]]


def test_s3_add_see_tick_off_and_edit(page):
    added = page.post("/api/errands", {"title": "pick up dry cleaning", "due_on": "2026-10-09"})
    assert added.status == 201
    errand = added.json
    assert (errand["title"], errand["due_on"], errand["state"], errand["source"]) == (
        "pick up dry cleaning", "2026-10-09", "open", "page")
    other = page.post("/api/errands", {"title": "Return the library books", "notes": "Two of them"}).json
    assert ids(page) == [("pick up dry cleaning", "open"), ("Return the library books", "open")]
    assert page.get("/api/session").json["today"] == TODAY

    ticked = page.patch(f"/api/errands/{other['errand_id']}", {"state": "done"}).json
    assert ticked["state"] == "done" and ticked["done_at"] is not None
    assert ids(page, state="open") == [("pick up dry cleaning", "open")]
    assert ids(page, state="done") == [("Return the library books", "done")]

    edited = page.patch(f"/api/errands/{errand['errand_id']}",
                        {"title": "Pick up the dry cleaning", "due_on": "2026-10-10", "notes": "Ticket 42"}).json
    assert (edited["title"], edited["due_on"], edited["notes"], edited["state"]) == (
        "Pick up the dry cleaning", "2026-10-10", "Ticket 42", "open")


def test_untick_clear_and_drop(page):
    errand = page.post("/api/errands", {"title": "Water the plants", "due_on": "2026-10-05", "notes": "x"}).json
    path = f"/api/errands/{errand['errand_id']}"
    done = page.patch(path, {"state": "done"}).json
    again = page.patch(path, {"state": "done"}).json
    assert again["done_at"] == done["done_at"], "ticking a ticked errand keeps when it was done"
    unticked = page.patch(path, {"state": "open"}).json
    assert unticked["state"] == "open" and unticked["done_at"] is None
    cleared = page.patch(path, {"due_on": None, "notes": None}).json
    assert cleared["due_on"] is None and cleared["notes"] is None
    dropped = page.patch(path, {"state": "dropped"}).json
    assert dropped["state"] == "dropped" and dropped["done_at"] is None


@pytest.mark.parametrize("body,field", [
    ({}, "title"),
    ({"title": ""}, "title"),
    ({"title": "   "}, "title"),
    ({"title": "x" * 201}, "title"),
    ({"title": "two\nlines"}, "title"),
    ({"title": "a\x00b"}, "title"),
    ({"title": 42}, "title"),
    ({"title": "lone " + chr(0xD800) + " surrogate"}, "title"),   # a JSON escape no database can store
    ({"title": "pay " + chr(0x202E) + "gnp.exe"}, "title"),       # a right-to-left override
    ({"title": "in" + chr(0x2066) + "visible" + chr(0x2069)}, "title"),  # an isolate
    ({"title": "zero" + chr(0x200B) + "width"}, "title"),
    ({"title": chr(0xFEFF) + "bom"}, "title"),
    ({"title": "join" + chr(0x200D) + "er"}, "title"),
    ({"title": "ok", "notes": "half " + chr(0xDC00)}, "notes"),
    ({"title": "ok", "notes": "turn " + chr(0x202D)}, "notes"),
    ({"title": "ok", "notes": "n" * 2001}, "notes"),
    ({"title": "ok", "notes": "bell\x07"}, "notes"),
    ({"title": "ok", "due_on": "2026-02-30"}, "due_on"),
    ({"title": "ok", "due_on": "3000-01-01"}, "due_on"),
    ({"title": "ok", "due_on": "Friday"}, "due_on"),
    ({"title": "ok", "due_on": "2026-10-9"}, "due_on"),
    ({"title": "ok", "state": "done"}, "state"),
    ({"title": "ok", "source": "assistant"}, "source"),
    ({"title": "ok", "errand_id": 7}, "errand_id"),
])
def test_bad_input_is_refused_naming_the_field(page, body, field):
    reply = page.post("/api/errands", body)
    assert reply.status == 400 and reply.json["field"] == field, reply.json
    assert ids(page) == []


def test_bad_edits_and_addresses(page):
    errand = page.post("/api/errands", {"title": "Ok"}).json
    path = f"/api/errands/{errand['errand_id']}"
    assert page.patch(path, {"state": "finished"}).json["field"] == "state"
    assert page.patch(path, {}).status == 400
    assert page.patch(path, ["not", "an", "object"]).status == 400
    assert page.patch("/api/errands/999999", {"state": "done"}).status == 404
    assert page.request("DELETE", path).status == 405
    assert page.patch("/api/errands/x1", {"state": "done"}).status == 404
    assert page.get("/api/errands?state=everything").status == 400
    assert page.request("POST", "/api/errands", raw=b"{not json").status == 400
    assert page.request("POST", "/api/errands", raw=b"{" + b" " * 20_000 + b"}").status == 413
    assert page.get("/api/nothing-here").status == 404
    assert ids(page) == [("Ok", "open")]


def test_text_that_looks_like_sql_or_html_is_kept_as_text(page):
    titles = ["'); drop table errands.errands; --", "<img src=x onerror=alert(1)>", "Tea & cake \"tonight\""]
    for title in titles:
        assert page.post("/api/errands", {"title": title, "notes": "<script>alert(2)</script>"}).status == 201
    got = page.get("/api/errands").json["errands"]
    assert [e["title"] for e in got] == titles and {e["notes"] for e in got} == {"<script>alert(2)</script>"}
    assert page.get("/api/errands").headers["content-type"].startswith("application/json")


def test_errands_are_kept_in_the_users_store(page, test_store):
    page.post("/api/errands", {"title": "Kept in the store", "due_on": "2026-10-07"})
    with test_store.connect(test_store.settings.get("store.database")) as conn:
        assert conn.execute("select title, due_on::text, source from errands.errands").fetchall() == [
            ("Kept in the store", "2026-10-07", "page")]
    with test_store.connect(test_store.settings.get("store.demo_database")) as conn:
        assert conn.execute("select count(*) from errands.errands where title = 'Kept in the store'").fetchone()[0] == 0


def test_the_data_layer_is_the_only_writer_of_errands():
    """Only web/errands.py writes errands.errands (and the made-up life's loader, which writes the
    demo database alone, and the tests). Code may name the table only where the list below says
    why; a new reader or writer has to be added here, on purpose."""
    files = subprocess.run(["git", "ls-files", "-co", "--exclude-standard", "*.py", "*.sql", "*.sh", "*.js",
                            "*.svelte"], cwd=REPO, capture_output=True, text=True, check=True).stdout.split()
    naming = sorted(f for f in files if "/tests/" not in f and "node_modules" not in f
                    and re.search(r"errands\s*\.\s*errands", (REPO / f).read_text(encoding="utf-8", errors="replace")))
    assert naming == [
        "demo/files.py",                # the made-up life's loader: the demo database alone
        "sources/runner.py",            # its checksums read the durable tables, to prove it never writes them
        "sources/testing.py",           # the tests' planting helper: an errand as the page would write it, tests alone
        "store/initdb/20_roles.sh",     # the services' roles: grants the page's role this table alone (DR-32)
        "store/schema/40_errands.sql",  # the table itself
        "store/schema/45_gold_errands.sql",  # gold.errands, the view of it the gateway reads (G1): a select alone
        "web/errands.py",               # the one writer
    ], naming
    view = (REPO / "store" / "schema" / "45_gold_errands.sql").read_text(encoding="utf-8")
    assert not re.search(r"(insert\s+into|update|delete\s+from|truncate)\s+[^;\n]*errands\.errands", view, re.I)
    runner = (REPO / "sources" / "runner.py").read_text(encoding="utf-8")
    assert not re.search(r"(insert\s+into|update|delete\s+from|truncate)\s+[^;\n]*errands\.errands", runner, re.I)
    reader = (REPO / "gateway" / "records.py").read_text(encoding="utf-8")
    assert "from gold.errands" in reader, "the gateway reads the page's errands through gold's view (G1)"
    assert not re.search(r"(insert\s+into|update|delete\s+from|truncate)\s+[^;\n]*errands", reader, re.I)
    assert not re.search(r"^\s*(from|import)\s+web\b", reader, re.M), "the gateway never imports the page's layer"
