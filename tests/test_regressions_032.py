"""v0.3.2 regressions: leaf text after processing instructions and child elements,
undeclared attributes on leaves, wrong namespaces, xsd:decimal/integer/date lexical
forms, and notes from ``new-correction --json``."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from carfkit import ParseError, parse_xml, validate
from carfkit.cli import main
from carfkit.models import NS_STF

VEC = Path(__file__).parent / "vectors"
EX = Path(__file__).parent.parent / "examples"
TEXT = (EX / "dac8_de_2026.xml").read_text(encoding="utf-8")


def _parse(text: str) -> tuple[object, list[str]]:
    notes: list[str] = []
    return parse_xml(text.encode(), notes), notes


def _city(msg) -> str:
    return msg.bodies[0].rcasp.party.addresses[0].city


def test_processing_instruction_inside_leaf_keeps_the_whole_text(schema):
    text = TEXT.replace("<City>Berlin</City>", "<City>Ber<?keep x?>lin</City>", 1)
    assert validate(text.encode(), schema=schema).ok  # schema-valid input
    msg, notes = _parse(text)
    assert _city(msg) == "Berlin"
    assert notes == []


def test_child_element_inside_leaf_is_noted_and_surrounding_text_kept():
    text = TEXT.replace("<City>Berlin</City>", "<City>Ber<b>x</b>lin</City>", 1)
    msg, notes = _parse(text)
    assert _city(msg) == "Berlin"
    assert len(notes) == 1
    assert notes[0].endswith("dropped element b: City has text content only")
    assert "/AddressFix/City/b" in notes[0]


@pytest.mark.parametrize(
    "old,new,where",
    [
        ("<City>Berlin</City>", '<City code="X">Berlin</City>', "/AddressFix/City"),
        (
            "<Timestamp>2027-03-15T09:45:30</Timestamp>",
            '<Timestamp tz="1">2027-03-15T09:45:30</Timestamp>',
            "/MessageSpec/Timestamp",
        ),
        (
            "<stf:DocRefId>DE2026RCASP-0001</stf:DocRefId>",
            '<stf:DocRefId a="1">DE2026RCASP-0001</stf:DocRefId>',
            "/DocSpec/",
        ),
        ("<ResCountryCode>DE</ResCountryCode>", '<ResCountryCode x="1">DE</ResCountryCode>', ""),
    ],
)
def test_undeclared_attribute_on_leaf_is_noted(old, new, where):
    assert old in TEXT
    _, notes = _parse(TEXT.replace(old, new, 1))
    assert len(notes) == 1 and "dropped attribute" in notes[0] and where in notes[0]


def test_declared_leaf_attributes_are_not_noted():
    for vec in ("valid_base_domestic.xml",):
        notes: list[str] = []
        parse_xml(VEC / vec, notes)
        assert notes == []
    _, notes = _parse(TEXT)
    assert notes == []


def test_wrong_namespace_is_noted_not_rebuilt_silently():
    text = TEXT.replace(
        "<Street>Hauptstrasse</Street>",
        f'<stf:Street xmlns:stf="{NS_STF}">Hauptstrasse</stf:Street>',
        1,
    )
    msg, notes = _parse(text)
    assert msg.bodies[0].users[0].party.addresses[0].street is None
    assert len(notes) == 1 and "namespace" in notes[0] and "Street" in notes[0]
    # a required element in the wrong namespace is missing, not accepted
    text = TEXT.replace("<City>Berlin</City>", f'<x:City xmlns:x="{NS_STF}">Berlin</x:City>', 1)
    with pytest.raises(ParseError, match="missing City"):
        _parse(text)


@pytest.mark.parametrize("value", ["1.5E2", "1e5000", "1_000", "Infinity", "0x10", "", "1 2"])
def test_amount_outside_xsd_decimal_is_a_parse_error(value):
    text = re.sub(r"(<Amount[^>]*>)[^<]*", r"\g<1>" + value, TEXT, count=1)
    with pytest.raises(ParseError, match=r"/Amount: '.*' is not an xsd:decimal number"):
        _parse(text)


@pytest.mark.parametrize("value", ["150", "+1.50", "-.5", "7.", " 12.30 "])
def test_xsd_decimal_forms_still_parse(value):
    text = re.sub(r"(<NumberofUnits>)[^<]*", r"\g<1>" + value, TEXT, count=1)
    _parse(text)


def test_integer_and_date_lexical_forms():
    text = re.sub(r"(<NumberofTransactions>)[^<]*", r"\g<1>1_000", TEXT, count=1)
    with pytest.raises(ParseError, match="'1_000' is not an integer"):
        _parse(text)
    text = TEXT.replace("<BirthDate>1985-04-12</BirthDate>", "<BirthDate>19850412</BirthDate>")
    with pytest.raises(ParseError, match="'19850412' is not a date"):
        _parse(text)


def test_new_correction_json_prints_notes(tmp_path, capsys):
    corr = tmp_path / "corr.json"
    rc = main(
        [
            "new-correction",
            str(VEC / "PTY-005_nationality_present.xml"),
            "--doc-ref-id",
            "DE2026U1",
            "--json",
            "-o",
            str(corr),
        ]
    )
    assert rc == 0
    err = capsys.readouterr().err
    assert "note: " in err and "Nationality" in err and "PTY-005" in err
    assert "Nationality" not in corr.read_text(encoding="utf-8")
    json.loads(corr.read_text(encoding="utf-8"))
