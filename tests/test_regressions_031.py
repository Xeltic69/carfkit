"""v0.3.1 regressions: timestamps through the JSON path, entity references,
schema-invalid content in the parser, implicit vs. explicit user refs."""

from __future__ import annotations

import copy
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from lxml import etree

from carfkit import ParseError, message_to_dict, parse_xml, to_xml, validate
from carfkit.cli import main
from carfkit.inputs import InputError, is_xsd_datetime, message_from_dict
from carfkit.models import NS_CARF

VEC = Path(__file__).parent / "vectors"
EX = Path(__file__).parent.parent / "examples"
C = f"{{{NS_CARF}}}"


def _with_timestamp(ts: str) -> bytes:
    root = etree.parse(str(EX / "dac8_de_2026.xml")).getroot()
    root.find(f"{C}MessageSpec/{C}Timestamp").text = ts
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8")


def _timestamp_of(xml: bytes) -> str:
    return etree.fromstring(xml).find(f"{C}MessageSpec/{C}Timestamp").text


TIMESTAMPS = [
    "2027-03-15T09:45:30",
    "2027-03-15T09:45:30.5",
    "2027-03-15T09:45:30.123",
    "2027-03-15T09:45:30.1234567",
    "2027-03-15T09:45:30Z",
    "2027-03-15T09:45:30.5Z",
    "2027-03-15T09:45:30+05:00",
    "2027-03-15T09:45:30.25-03:30",
]


@pytest.mark.parametrize("ts", TIMESTAMPS)
def test_timestamp_kept_as_written_through_json(ts, schema):
    """to-json -> build keeps the Timestamp text (fraction digits and UTC offset)."""
    data = json.loads(json.dumps(message_to_dict(parse_xml(_with_timestamp(ts)))))
    assert data["message"]["timestamp"] == ts
    xml = to_xml(message_from_dict(data))
    assert _timestamp_of(xml) == ts
    assert validate(xml, schema=schema).ok


def test_cli_to_json_build_fractional_offset_timestamp(tmp_path, capsys):
    src = tmp_path / "in.xml"
    src.write_bytes(_with_timestamp("2027-03-15T09:45:30.5+05:00"))
    assert main(["to-json", str(src), "-o", str(tmp_path / "m.json")]) == 0
    assert main(["build", str(tmp_path / "m.json"), "-o", str(tmp_path / "out.xml")]) == 0
    assert _timestamp_of((tmp_path / "out.xml").read_bytes()) == "2027-03-15T09:45:30.5+05:00"
    capsys.readouterr()


@pytest.mark.parametrize(
    ("text", "ok"),
    [
        ("2027-03-15T09:45:30", True),
        ("2027-03-15T09:45:30.000001Z", True),
        ("2027-03-15T09:45:30+14:00", True),
        ("2027-03-15T09:45:30+14:30", False),
        ("2027-03-15T09:45:30+05:60", False),
        ("2027-02-30T09:45:30", False),
        ("2027-03-15T24:00:00", False),
        ("2027-03-15T09:45", False),
        ("2027-03-15 09:45:30", False),
        ("2027-03-15T09:45:30.", False),
    ],
)
def test_is_xsd_datetime(text, ok):
    assert is_xsd_datetime(text) is ok


def test_json_timestamp_other_iso_forms_and_errors():
    data = json.loads((EX / "dac8_de_2026.json").read_text(encoding="utf-8"))
    data["message"]["timestamp"] = "2027-03-15 09:45:30.500"  # Python ISO, not xsd:dateTime
    assert _timestamp_of(to_xml(message_from_dict(data))) == "2027-03-15T09:45:30.500"
    data["message"]["timestamp"] = "15.03.2027"
    with pytest.raises(InputError, match=r"\$\.message\.timestamp: '15\.03\.2027' is not"):
        message_from_dict(data)


def test_aware_datetime_keeps_its_offset():
    data = json.loads((EX / "dac8_de_2026.json").read_text(encoding="utf-8"))
    msg = message_from_dict(data)
    tz = timezone(timedelta(hours=5, minutes=30))
    msg.message_spec.timestamp = datetime(2027, 3, 15, 9, 45, 30, 500000, tzinfo=tz)
    assert _timestamp_of(to_xml(msg)) == "2027-03-15T09:45:30.500+05:30"
    msg.message_spec.timestamp = datetime(2027, 3, 15, 9, 45, 30, tzinfo=timezone.utc)
    assert _timestamp_of(to_xml(msg)) == "2027-03-15T09:45:30Z"
    msg.message_spec.timestamp = datetime(2027, 3, 15, 9, 45, 30)
    assert _timestamp_of(to_xml(msg)) == "2027-03-15T09:45:30"


def _entity_xml() -> bytes:
    body = (EX / "dac8_de_2026.xml").read_bytes().split(b"?>", 1)[1]
    assert b"<City>Berlin</City>" in body
    body = body.replace(b"<City>Berlin</City>", b"<City>&c;</City>", 1)
    return b'<?xml version="1.0"?>' + b'<!DOCTYPE CARF_OECD [<!ENTITY c "Berlin">]>' + body


def test_entity_reference_is_a_parse_error(tmp_path, capsys):
    with pytest.raises(ParseError, match=r"City: entity reference &c; is not supported"):
        parse_xml(_entity_xml())
    src = tmp_path / "ent.xml"
    src.write_bytes(_entity_xml())
    assert main(["to-json", str(src), "-o", str(tmp_path / "m.json")]) == 2
    assert "entity reference &c;" in capsys.readouterr().err
    assert not (tmp_path / "m.json").exists()


def test_validate_entity_reference_is_a_finding_not_a_crash(tmp_path, capsys, schema):
    report = validate(_entity_xml(), schema=schema)
    assert not report.ok
    assert [f.rule_id for f in report.findings] == ["XML"]
    assert "entity reference &c;" in report.findings[0].message
    assert report.findings[0].path.endswith("City")
    src = tmp_path / "ent.xml"
    src.write_bytes(_entity_xml())
    assert main(["validate", str(src)]) == 1
    assert "entity reference &c;" in capsys.readouterr().out


def _base() -> etree._Element:
    return etree.parse(str(VEC / "valid_base_domestic.xml")).getroot()


def test_userid_with_individual_and_entity_is_noted():
    root = _base()
    uid = root.find(f".//{C}CryptoUsers/{C}UserID")
    kept = uid[0]
    other_tag = "Entity" if etree.QName(kept).localname == "Individual" else "Individual"
    other = copy.deepcopy(root.find(f".//{C}RCASP/{C}RCASP_ID")[0])
    other.tag = C + other_tag
    uid.append(other)
    notes: list[str] = []
    msg = parse_xml(etree.tostring(root), notes)
    assert any(f"dropped element {other_tag}: UserID allows either" in n for n in notes), notes
    expected = parse_xml(VEC / "valid_base_domestic.xml")
    assert msg.bodies[0].users[0].party == expected.bodies[0].users[0].party


def test_extra_copies_of_single_elements_are_noted():
    root = _base()
    bd = root.find(f".//{C}BirthDate")
    extra = copy.deepcopy(bd)
    extra.text = "1999-01-01"
    bd.addnext(extra)
    nexus = root.find(f".//{C}RCASP/{C}Nexus")
    if nexus is not None:
        nexus.addnext(copy.deepcopy(nexus))
    fn = root.find(f".//{C}FirstName")
    fn.addnext(copy.deepcopy(fn))
    notes: list[str] = []
    msg = parse_xml(etree.tostring(root), notes)
    assert any("BirthDate[2]: dropped element BirthDate: only one" in n for n in notes), notes
    assert any("FirstName[2]: dropped element FirstName" in n for n in notes), notes
    if nexus is not None:
        assert any("dropped element Nexus" in n for n in notes), notes
    expected = parse_xml(VEC / "valid_base_domestic.xml")
    assert msg.bodies[0].users == expected.bodies[0].users


def test_amount_without_currcode_is_a_parse_error():
    root = _base()
    amount = root.find(f".//{C}Amount")
    del amount.attrib["currCode"]
    with pytest.raises(ParseError, match=r"Amount: missing currCode attribute"):
        parse_xml(etree.tostring(root))


def test_explicit_ref_takes_precedence_over_index_ref(tmp_path):
    data = json.loads((EX / "dac8_de_2026.json").read_text(encoding="utf-8"))
    assert len(data["users"]) >= 2
    for u in data["users"]:
        u.pop("ref", None)
        u["transactions"] = []
    data["users"][1]["ref"] = "0"  # users[0] has the index default "0"
    csv = tmp_path / "tx.csv"
    csv.write_text(
        "user_ref,crypto_asset,category,amount,currency,units\n0,BTC,CryptoFiatOut,10.00,EUR,1\n",
        encoding="utf-8",
    )
    msg = message_from_dict(data, transactions_csv=csv)
    users = msg.bodies[0].users
    assert users[0].transactions == []
    assert len(users[1].transactions) == 1
