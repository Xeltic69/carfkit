from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from lxml import etree

from carfkit import History, new_correction, validate
from carfkit.cli import main
from carfkit.models import NS_CARF, NS_STF
from carfkit.schema import (
    FILE_SHA256,
    SchemaError,
    default_schema_dir,
    install_from_path,
    verify_dir,
)

VEC = Path(__file__).parent / "vectors"
EX = Path(__file__).parent.parent / "examples"
C, S = f"{{{NS_CARF}}}", f"{{{NS_STF}}}"


def test_cli_validate_human_and_exit_codes(capsys, schema):
    assert main(["validate", str(VEC / "valid_base_domestic.xml")]) == 0
    assert "VALID (0 errors" in capsys.readouterr().out
    assert (
        main(["validate", "--context", "exchange", str(VEC / "DOC-003_docrefid_format.xml")]) == 1
    )
    out = capsys.readouterr().out
    assert "DOC-003" in out and "/CARF_OECD/CARFBody/CryptoUsers[1]/DocSpec" in out
    # warnings only: exit 0, but 1 with --strict
    assert main(["validate", str(VEC / "PTY-004_tin_without_issuedby.xml")]) == 0
    assert main(["validate", "--strict", str(VEC / "PTY-004_tin_without_issuedby.xml")]) == 1


def test_cli_validate_json(capsys, schema):
    rc = main(["validate", "--json", str(VEC / "xsd_bad_currency.xml")])
    data = json.loads(capsys.readouterr().out)
    assert rc == 1 and data["valid"] is False and data["xsd_checked"] is True
    f = data["findings"][0]
    assert f["rule_id"] == "XSD" and f["oecd_code"] == "50007" and "Amount" in f["path"]


def test_cli_validate_with_prior(capsys, schema):
    rc = main(
        [
            "validate",
            "--prior",
            str(VEC / "valid_base_domestic.xml"),
            str(VEC / "DOC-012_corrdocrefid_unknown.xml"),
        ]
    )
    assert rc == 1 and "DOC-012" in capsys.readouterr().out


def test_cli_build_and_rules(tmp_path, capsys, schema):
    out = tmp_path / "o.xml"
    rc = main(
        [
            "build",
            str(EX / "dac8_de_2026.json"),
            "--transactions",
            str(EX / "dac8_de_2026_transactions.csv"),
            "-o",
            str(out),
        ]
    )
    assert rc == 0 and out.read_bytes() == (EX / "dac8_de_2026.xml").read_bytes()
    assert main(["rules"]) == 0
    assert "MSG-001" in capsys.readouterr().out
    assert main(["rules", "--json"]) == 0
    assert len(json.loads(capsys.readouterr().out)) >= 30


def test_cli_new_correction_and_delete(tmp_path, schema):
    prior = VEC / "valid_base_domestic.xml"
    out = tmp_path / "c.xml"
    assert main(["new-correction", str(prior), "--doc-ref-id", "DE2026U2", "-o", str(out)]) == 0
    root = etree.parse(str(out)).getroot()
    assert root.findtext(f"{C}MessageSpec/{C}MessageTypeIndic") == "CARF702"
    indics = [e.text for e in root.iter(S + "DocTypeIndic")]
    assert indics == ["OECD0", "OECD2"]
    assert root.findtext(f".//{C}CryptoUsers/{C}DocSpec/{S}CorrDocRefId") == "DE2026U2"
    report = validate(out, history=History.from_files([prior]), schema=schema)
    assert report.findings == [], [f.to_dict() for f in report.findings]
    assert main(["new-correction", str(prior), "--doc-ref-id", "NOPE", "-o", str(out)]) == 2


def test_correction_chain_detects_stale_reference(schema):
    prior = VEC / "valid_base_domestic.xml"
    first = new_correction(prior, ["DE2026U1"], message_ref_id="DE2026DEC1")
    hist = History.from_files([prior])
    hist.add(etree.fromstring(first))
    # correcting the original version again must be flagged (80003)
    again = new_correction(prior, ["DE2026U1"], message_ref_id="DE2026DEC2")
    ids = {f.rule_id for f in validate(again, history=hist, schema=schema).findings}
    assert ids == {"DOC-013"}
    # correcting the latest version is fine
    latest = new_correction(
        first,
        [etree.fromstring(first).findtext(f".//{C}CryptoUsers/{C}DocSpec/{S}DocRefId")],
        message_ref_id="DE2026DEC3",
    )
    assert validate(latest, history=hist, schema=schema).findings == []


def test_schema_install_and_verify(tmp_path):
    src = default_schema_dir()
    assert verify_dir(src) == []
    target = tmp_path / "xsd"
    install_from_path(src, target)
    assert verify_dir(target) == []
    shutil.make_archive(str(tmp_path / "carf"), "zip", src)
    install_from_path(tmp_path / "carf.zip", tmp_path / "fromzip")
    assert verify_dir(tmp_path / "fromzip") == []
    bad = tmp_path / "bad"
    shutil.copytree(src, bad)
    name = next(iter(FILE_SHA256))
    (bad / name).write_bytes((bad / name).read_bytes() + b" ")
    assert verify_dir(bad) == [f"SHA-256 mismatch for {name}"]
    with pytest.raises(SchemaError):
        install_from_path(bad, tmp_path / "nope")


def test_cli_schema_info(capsys):
    assert main(["schema", "info"]) == 0
    assert "SHA-256 verified" in capsys.readouterr().out
