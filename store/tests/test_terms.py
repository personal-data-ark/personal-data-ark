"""The catalog's terms (G2, GF7; DR-260), without a database: store/catalog/terms.yaml reads, defines each term
once, and names for each the gold columns it comes from, each a field a gold entry of the catalog describes. The
file is no dataset: the catalog's own loader reads nothing from it."""

from __future__ import annotations

import pytest

from store import catalog
from store.catalog import terms


def test_the_terms_file_reads_and_each_column_is_a_gold_field_the_catalog_describes():
    found = terms.read()
    assert len(found) >= 30 and found == terms.load()
    assert terms.check(found, catalog.load()) == []
    assert all(c.startswith("gold.") for t in found for c in (*t.columns, *t.at_full_columns))
    assert {t.domain for t in found} == {"mail", "calendar", "errands", "every"}
    assert "terms.yaml" not in {d["_file"] for d in catalog.load()}, "terms are not a dataset"


def test_the_check_catches_a_column_no_gold_entry_describes():
    bad = terms.Term("shouted", "mail", "A message in capitals.", ("gold.mail_messages.volume",))
    assert terms.check((bad,), catalog.load()) == [
        "terms: shouted comes from gold.mail_messages.volume, which no gold entry of the catalog describes"]
    below = terms.Term("headers", "mail", "What a sender wrote.", ("gold.mail_messages.subject",),
                       "the raw headers", ("gold.people.address",))
    assert terms.check((below,), catalog.load()) == []


@pytest.mark.parametrize("body,why", [
    ("terms: []\n", "a list `terms`"),
    ("terms:\n  - term: a\n    domain: mail\n    means: x\n    from: [gold.t.c]\n"
     "  - term: A\n    domain: mail\n    means: y\n    from: [gold.t.c]\n", "more than once"),
    ("terms:\n  - term: a\n    domain: health\n    means: x\n    from: [gold.t.c]\n", "domain is one of"),
    ("terms:\n  - term: a\n    domain: mail\n    from: [gold.t.c]\n", "says what it means"),
    ("terms:\n  - term: a\n    domain: mail\n    means: x\n    from: [silver.mail.subject]\n", "gold columns"),
    ("terms:\n  - term: a\n    domain: mail\n    means: x\n    from: [gold.t.c]\n    colour: red\n", "unknown keys"),
    ("terms:\n  - term: a\n    domain: mail\n    means: x\n    from: [gold.t.c]\n    at_full: y\n", "come together"),
])
def test_a_malformed_terms_file_is_refused_saying_what_is_wrong(tmp_path, body, why):
    path = tmp_path / "terms.yaml"
    path.write_text(body, encoding="utf-8")
    with pytest.raises(terms.TermsError, match=why):
        terms.read(path)


def test_a_terms_key_reads_as_a_result_writes_it():
    assert terms.key("by week (from Monday)") == "by week from monday"
    assert terms.key("due in the next 7 days") == "due in the next days"
    assert terms.key("data_as_of") == "data_as_of"
