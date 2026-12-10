"""v0.3.0: XML -> models parser, models -> JSON export, name types, multiple CARFBody."""

from __future__ import annotations

import copy
import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from lxml import etree

from carfkit import (
    History,
    ParseError,
    message_to_dict,
    parse_xml,
    to_xml,
    validate,
    write_transactions_csv,
)
from carfkit.cli import main
from carfkit.inputs import InputError, load_input, message_from_dict
from carfkit.models import NS_CARF, OrganisationName

VEC = Path(__file__).parent / "vectors"
EX = Path(__file__).parent.parent / "examples"
C = f"{{{NS_CARF}}}"

VALID = [*sorted(VEC.glob("valid_*.xml")), EX / "dac8_de_2026.xml"]
# Vectors whose content the builder writes differently on purpose (2-decimal
# amounts, merged/split RelevantTransactions) or that carry content outside the
# models (Nationality, CorrMessageRefId) or are not mappable (missing City).
NOT_EXACT = {
    "DOC-006_corrmessagerefid_in_docspec.xml",
    "PTY-005_nationality_present.xml",
    "TRX-002_amount_not_two_decimals.xml",
    "TRX-003_units_more_than_six_decimals.xml",
    "TRX-005_duplicate_aggregate.xml",
    "xsd_missing_city.xml",
    "xsd_two_categories_in_one_relevanttransactions.xml",
}
EXACT = [p for p in sorted(VEC.glob("*.xml")) if p.name not in NOT_EXACT] + [
    EX / "dac8_de_2026.xml"
]


def canon(xml: bytes) -> bytes:
    root = etree.fromstring(xml, etree.XMLParser(remove_blank_text=True, remove_comments=True))
    return etree.tostring(root, method="c14n", exclusive=True)


def via_json(xml_path: Path) -> bytes:
    data = json.loads(json.dumps(message_to_dict(parse_xml(xml_path))))
    return to_xml(message_from_dict(data))


@pytest.mark.parametrize("path", EXACT, ids=lambda p: p.name)
def test_roundtrip_exact(path):
    notes: list[str] = []
    msg = parse_xml(path, notes)
    assert notes == []
    original = canon(path.read_bytes())
    assert canon(to_xml(msg)) == original
    assert canon(via_json(path)) == original


@pytest.mark.parametrize("path", VALID, ids=lambda p: p.name)
def test_roundtrip_stays_valid(path, schema):
    report = validate(via_json(path), xsd=True)
    assert report.ok, report.findings


def test_parsed_values_are_typed():
    msg = parse_xml(EX / "dac8_de_2026.xml")
    assert msg.message_spec.reporting_period == date(2026, 12, 31)
    assert msg.message_spec.timestamp == "2027-03-15T09:45:30"
    users = msg.bodies[0].users
    assert len(users) == 4
    tx = users[0].transactions[0]
    assert isinstance(tx.amount, Decimal) and isinstance(tx.units, Decimal)
    assert sum(len(u.transactions) for u in users) == 18
    assert msg.bodies[0].rcasp.nexus == "CARF906"


def test_dropped_content_is_reported():
    notes: list[str] = []
    parse_xml(VEC / "PTY-005_nationality_present.xml", notes)
    assert len(notes) == 1 and "Nationality" in notes[0] and "PTY-005" in notes[0]
    notes = []
    parse_xml(VEC / "DOC-006_corrmessagerefid_in_docspec.xml", notes)
    assert len(notes) == 1 and "CorrMessageRefId" in notes[0]
    assert notes[0].startswith("/CARF_OECD/CARFBody/CryptoUsers[1]/DocSpec/")


def test_unknown_element_and_attribute_are_reported():
    root = etree.parse(str(VEC / "valid_base_domestic.xml")).getroot()
    ms = root.find(C + "MessageSpec")
    etree.SubElement(ms, C + "Extra").text = "x"
    ms.set("foo", "bar")
    notes: list[str] = []
    parse_xml(etree.tostring(root), notes)
    assert any("dropped element Extra" in n for n in notes)
    assert any("dropped attribute foo" in n for n in notes)


def test_category_less_relevant_transactions_reported():
    root = etree.parse(str(VEC / "valid_base_domestic.xml")).getroot()
    user = root.find(f"{C}CARFBody/{C}CryptoUsers")
    rt = etree.Element(C + "RelevantTransactions")
    etree.SubElement(rt, C + "CryptoAsset").text = "Empty"
    user.find(C + "DocSpec").addprevious(rt)
    notes: list[str] = []
    parse_xml(etree.tostring(root), notes)
    assert any("'Empty' without a transaction category" in n for n in notes)


def test_parse_errors_name_the_xpath():
    root = etree.parse(str(VEC / "valid_base_domestic.xml")).getroot()
    bad = copy.deepcopy(root)
    ms = bad.find(C + "MessageSpec")
    ms.remove(ms.find(C + "MessageRefId"))
    with pytest.raises(ParseError, match=r"^/CARF_OECD/MessageSpec: missing MessageRefId"):
        parse_xml(etree.tostring(bad))
    bad = copy.deepcopy(root)
    bad.find(f"{C}MessageSpec/{C}ReportingPeriod").text = "2026-13-01"
    with pytest.raises(ParseError, match="ReportingPeriod: '2026-13-01' is not a date"):
        parse_xml(etree.tostring(bad))
    bad = copy.deepcopy(root)
    bad.find(f".//{C}Amount").text = "NaN"
    with pytest.raises(ParseError, match="Amount: 'NaN' is not an xsd:decimal number"):
        parse_xml(etree.tostring(bad))
    with pytest.raises(ParseError, match="root element is not CARF_OECD"):
        parse_xml(b"<html/>")


def test_entities_are_not_resolved():
    xml = (
        b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]>'
        + (VEC / "valid_base_domestic.xml").read_bytes().split(b"?>", 1)[1]
    )
    msg = parse_xml(xml)  # the entity is declared but not used; parsing must not fetch it
    assert msg.message_spec.transmitting_country


def _name_type_message() -> dict:
    data = json.loads((EX / "dac8_de_2026.json").read_text(encoding="utf-8"))
    data["message"]["timestamp"] = "2027-03-15T09:45:30Z"
    data["rcasp"]["entity"].pop("name")  # 'name' and 'names' together are an error
    data["rcasp"]["entity"]["names"] = [
        {"value": "Example Crypto Exchange GmbH", "name_type": "OECD207"},
        "ECE",
    ]
    user = next(u for u in data["users"] if "individual" in u)
    user["individual"].pop("first_name", None)
    user["individual"].pop("last_name", None)
    user["individual"]["names"] = [
        {
            "first_name": "Anna",
            "first_name_type": "Given Name",
            "middle_names": ["Maria", "Luise"],
            "middle_name_types": [None, "Second given name"],
            "name_prefix": "von",
            "name_prefix_type": "LastName",
            "last_name": "Muster",
            "last_name_type": "Family Name",
            "name_type": "OECD202",
        }
    ]
    return data


def test_name_types_build_validate_and_roundtrip(schema):
    msg = message_from_dict(
        _name_type_message(), transactions_csv=EX / "dac8_de_2026_transactions.csv"
    )
    assert msg.message_spec.timestamp == "2027-03-15T09:45:30Z"  # kept as written (0.3.1)
    xml = to_xml(msg)
    root = etree.fromstring(xml)
    first = root.find(f".//{C}FirstName")
    assert first.get("xnlNameType") == "Given Name"
    middles = root.findall(f".//{C}MiddleName")
    assert [m.get("xnlNameType") for m in middles] == [None, "Second given name"]
    assert root.find(f".//{C}NamePrefix").get("xnlNameType") == "LastName"
    org_names = root.findall(f"{C}CARFBody/{C}RCASP/{C}RCASP_ID/{C}Entity/{C}Name")
    assert [(n.text, n.get("nameType")) for n in org_names] == [
        ("Example Crypto Exchange GmbH", "OECD207"),
        ("ECE", None),
    ]
    assert validate(xml, xsd=True).ok
    parsed = parse_xml(xml)
    assert parsed.bodies[0].rcasp.party.names[0] == OrganisationName(
        "Example Crypto Exchange GmbH", "OECD207"
    )
    name = next(u for u in parsed.bodies[0].users if hasattr(u.party, "birth_date")).party.names[0]
    assert name.middle_name_types == [None, "Second given name"]
    assert canon(to_xml(message_from_dict(message_to_dict(parsed)))) == canon(xml)


def test_middle_name_types_input_errors():
    data = _name_type_message()
    user = next(u for u in data["users"] if "individual" in u)
    user["individual"]["names"][0]["middle_name_types"] = [None, None, "x"]
    with pytest.raises(InputError, match="more entries than middle_names"):
        message_from_dict(data)
    user["individual"]["names"][0]["middle_name_types"] = [1]
    with pytest.raises(InputError, match=r"middle_name_types\[0\]: expected a string or null"):
        message_from_dict(data)


def _two_body_input() -> dict:
    data = json.loads((EX / "dac8_de_2026.json").read_text(encoding="utf-8"))
    rcasp, users = data.pop("rcasp"), data.pop("users")
    second = copy.deepcopy(rcasp)
    second["doc_ref_id"] = "DE2026RCASP-0002"
    data["message"]["message_ref_id"] = "DE2026DE0002TWOBODIES"
    data["bodies"] = [
        {"rcasp": rcasp, "users": users[:2]},
        {"rcasp": second, "users": users[2:]},
    ]
    return data


def test_multiple_carfbody_input(schema, tmp_path):
    data = _two_body_input()
    path = tmp_path / "two.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    msg = load_input(path, transactions_csv=EX / "dac8_de_2026_transactions.csv")
    assert [len(b.users) for b in msg.bodies] == [2, 2]
    assert sum(len(u.transactions) for b in msg.bodies for u in b.users) == 18
    xml = to_xml(msg)
    assert len(etree.fromstring(xml).findall(C + "CARFBody")) == 2
    assert validate(xml, xsd=True).ok
    exported = message_to_dict(parse_xml(xml))
    assert "bodies" in exported and "rcasp" not in exported
    assert canon(to_xml(message_from_dict(exported))) == canon(xml)


def test_bodies_input_errors():
    data = _two_body_input()
    data["rcasp"] = data["bodies"][0]["rcasp"]
    with pytest.raises(InputError, match="either 'bodies' or 'rcasp'"):
        message_from_dict(data)
    data = _two_body_input()
    data["bodies"][1]["users"][0]["ref"] = data["bodies"][0]["users"][0]["ref"]
    with pytest.raises(InputError, match=r"bodies\[1\]\.users\[0\]\.ref: duplicate ref"):
        message_from_dict(data)
    data = json.loads((EX / "dac8_de_2026.json").read_text(encoding="utf-8"))
    data["rcasp"] = None
    with pytest.raises(InputError, match=r"\$\.users: users need an 'rcasp'"):
        message_from_dict(data)


def test_implicit_index_refs_do_not_clash_with_explicit_refs():
    data = json.loads((EX / "dac8_de_2026.json").read_text(encoding="utf-8"))
    for u in data["users"]:
        u.pop("ref", None)
    data["users"][0]["ref"] = "1"  # explicit "1" vs. implicit index 1 of the 2nd user
    msg = message_from_dict(data)
    assert len(msg.bodies[0].users) == len(data["users"])


def test_csv_export_roundtrip(tmp_path):
    msg = parse_xml(EX / "dac8_de_2026.xml")
    csv_path = tmp_path / "tx.csv"
    assert write_transactions_csv(msg, csv_path) == 18
    data = message_to_dict(msg, inline_transactions=False)
    assert all("transactions" not in u for u in data["users"])
    rebuilt = message_from_dict(data, transactions_csv=csv_path)
    assert canon(to_xml(rebuilt)) == canon((EX / "dac8_de_2026.xml").read_bytes())


def test_nil_report_without_body_and_version():
    root = etree.parse(str(VEC / "valid_nil_exchange.xml")).getroot()
    for body in root.findall(C + "CARFBody"):
        root.remove(body)
    del root.attrib["version"]
    xml = etree.tostring(root)
    data = message_to_dict(parse_xml(xml))
    assert data["rcasp"] is None and data["message"]["version"] is None
    assert canon(to_xml(message_from_dict(data))) == canon(xml)


def test_cli_to_json_and_build(tmp_path, capsys, schema):
    out = tmp_path / "report.json"
    assert main(["to-json", str(EX / "dac8_de_2026.xml"), "-o", str(out)]) == 0
    assert "rebuild with" in capsys.readouterr().err
    xml_out = tmp_path / "report.xml"
    assert main(["build", str(out), "-o", str(xml_out)]) == 0
    assert canon(xml_out.read_bytes()) == canon((EX / "dac8_de_2026.xml").read_bytes())
    # CSV variant
    csv_out = tmp_path / "tx.csv"
    assert (
        main(["to-json", str(EX / "dac8_de_2026.xml"), "-o", "-", "--transactions", str(csv_out)])
        == 0
    )
    captured = capsys.readouterr()
    assert json.loads(captured.out)["message"]["message_ref_id"] == "DE2026DE0001EXAMPLECASP"
    assert "18 transaction row(s)" in captured.err


def test_cli_to_json_notes_and_errors(tmp_path, capsys):
    assert main(["to-json", str(VEC / "PTY-005_nationality_present.xml"), "-o", "-"]) == 0
    assert "note: /CARF_OECD/" in capsys.readouterr().err
    assert main(["to-json", str(VEC / "xsd_missing_city.xml"), "-o", "-"]) == 2
    assert "missing City" in capsys.readouterr().err
    bad = tmp_path / "bad.xml"
    bad.write_text("<html/>", encoding="utf-8")
    assert main(["to-json", str(bad), "-o", "-"]) == 2
    assert main(["to-json", str(tmp_path / "missing.xml"), "-o", "-"]) == 2


def test_cli_new_correction_json_edit_build(tmp_path, capsys, schema):
    corr = tmp_path / "corr.json"
    rc = main(
        [
            "new-correction",
            str(EX / "dac8_de_2026.xml"),
            "--doc-ref-id",
            "DE2026USER-0001",
            "--json",
            "-o",
            str(corr),
        ]
    )
    assert rc == 0
    data = json.loads(corr.read_text(encoding="utf-8"))
    assert data["message"]["message_type_indic"] == "CARF702"
    assert data["rcasp"]["doc_type_indic"] == "OECD0"
    (user,) = data["users"]
    assert user["doc_type_indic"] == "OECD2" and user["corr_doc_ref_id"] == "DE2026USER-0001"
    user["transactions"][0]["amount"] = "1234.56"  # the actual correction
    corr.write_text(json.dumps(data), encoding="utf-8")
    out = tmp_path / "corr.xml"
    assert main(["build", str(corr), "-o", str(out)]) == 0
    root = etree.parse(str(out)).getroot()
    assert root.find(f".//{C}Amount").text == "1234.56"
    report = validate(out, history=History.from_files([EX / "dac8_de_2026.xml"]), schema=schema)
    assert report.ok, report.findings
