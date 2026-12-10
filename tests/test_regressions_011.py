"""Regression tests for the v0.1.1 review findings."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from carfkit import validate
from carfkit.cli import main
from carfkit.inputs import InputError, message_from_dict

VEC = Path(__file__).parent / "vectors"
EX = Path(__file__).parent.parent / "examples"


def _example() -> dict:
    return json.loads((EX / "dac8_de_2026.json").read_text(encoding="utf-8"))


# 1. wrong JSON types / structure -> InputError with the field path (no TypeError/KeyError)
@pytest.mark.parametrize(
    ("mutate", "path"),
    [
        (lambda d: d["message"].update(transmitting_country=276), "$.message.transmitting_country"),
        (lambda d: d["message"].update(reporting_period=20261231), "$.message.reporting_period"),
        (
            lambda d: d["message"].update(reporting_period="31.12.2026"),
            "$.message.reporting_period",
        ),
        (lambda d: d["message"].update(timestamp="yesterday"), "$.message.timestamp"),
        (lambda d: d.update(message=[]), "$.message"),
        (lambda d: d.pop("message"), "$.message"),
        (lambda d: d["message"].pop("receiving_country"), "$.message.receiving_country"),
        (lambda d: d["rcasp"]["entity"].update(name=123), "$.rcasp.entity.name"),
        (lambda d: d["rcasp"]["entity"].update(tin={"value": 1}), "$.rcasp.entity.tin.value"),
        (lambda d: d["rcasp"]["entity"]["address"].update(city=5), "$.rcasp.entity.address.city"),
        (lambda d: d["rcasp"]["entity"]["address"].update(zip="1"), "$.rcasp.entity.address"),
        (lambda d: d["rcasp"].update(entity="Example"), "$.rcasp.entity"),
        (lambda d: d["rcasp"].update(other_nexus="CARF901"), "$.rcasp.other_nexus"),
        (lambda d: d.update(rcasp=[1]), "$.rcasp"),
        (lambda d: d.update(users={}), "$.users"),
        (lambda d: d["users"].append("u5"), "$.users[4]"),
        (
            lambda d: d["users"][0]["individual"].update(birth_date=None),
            "$.users[0].individual.birth_date",
        ),
        (
            lambda d: d["users"][0]["individual"]["names"][0].update(first_name=["A"]),
            "$.users[0].individual.names[0].first_name",
        ),
        (lambda d: d["users"][1]["individual"].pop("last_name"), "$.users[1].individual.last_name"),
        (
            lambda d: d["users"][0].update(
                transactions=[
                    {
                        "crypto_asset": "BTC",
                        "category": "RRPT",
                        "amount": "abc",
                        "currency": "EUR",
                        "units": 1,
                    }
                ]
            ),
            "$.users[0].transactions[0].amount",
        ),
        (
            lambda d: d["users"][0].update(
                transactions=[
                    {
                        "crypto_asset": "BTC",
                        "category": "RRPT",
                        "amount": 1,
                        "currency": "EUR",
                        "units": 1,
                        "number_of_transactions": 1.5,
                    }
                ]
            ),
            "$.users[0].transactions[0].number_of_transactions",
        ),
        (
            lambda d: d["users"][3]["controlling_persons"][0].update(individual=None),
            "$.users[3].controlling_persons[0].individual",
        ),
        (
            lambda d: d["users"][2]["individual"].update(tin={"value": "X", "unknown": "yes"}),
            "$.users[2].individual.tin.unknown",
        ),
    ],
)
def test_bad_input_reports_field_path(mutate, path):
    data = _example()
    mutate(data)
    with pytest.raises(InputError) as exc:
        message_from_dict(data)
    assert str(exc.value).startswith(path), str(exc.value)


def test_cli_build_bad_input_exit_2(tmp_path, capsys):
    bad = tmp_path / "bad.json"
    data = _example()
    data["message"]["transmitting_country"] = 276
    bad.write_text(json.dumps(data), encoding="utf-8")
    assert main(["build", str(bad), "-o", str(tmp_path / "o.xml")]) == 2
    err = capsys.readouterr().err
    assert "error: invalid input: $.message.transmitting_country: expected a string" in err
    bad.write_text("{not json", encoding="utf-8")
    assert main(["build", str(bad), "-o", str(tmp_path / "o.xml")]) == 2
    assert "invalid JSON" in capsys.readouterr().err
    csv = tmp_path / "tx.csv"
    csv.write_text(
        "user_ref,crypto_asset,category,amount,currency,units\nu-anna,BTC,RRPT,x,EUR,1\n",
        encoding="utf-8",
    )
    assert (
        main(
            [
                "build",
                str(EX / "dac8_de_2026.json"),
                "--transactions",
                str(csv),
                "-o",
                str(tmp_path / "o.xml"),
            ]
        )
        == 2
    )
    assert "tx.csv:2.amount: 'x' is not a number" in capsys.readouterr().err


# 2. missing / unreadable files -> clean message, exit 2 (not 1, which means INVALID)
def test_cli_missing_files_exit_2(tmp_path, capsys):
    assert main(["validate", str(tmp_path / "nofile.xml")]) == 2
    assert "file not found" in capsys.readouterr().err
    assert (
        main(["validate", "--prior", str(tmp_path / "p.xml"), str(VEC / "valid_base_domestic.xml")])
        == 2
    )
    assert main(["build", str(tmp_path / "in.json"), "-o", str(tmp_path / "o.xml")]) == 2
    assert (
        main(
            [
                "new-correction",
                str(tmp_path / "p.xml"),
                "--doc-ref-id",
                "X",
                "-o",
                str(tmp_path / "o.xml"),
            ]
        )
        == 2
    )
    broken = tmp_path / "broken.xml"
    broken.write_text("<CARF_OECD>", encoding="utf-8")
    assert (
        main(["new-correction", str(broken), "--doc-ref-id", "X", "-o", str(tmp_path / "o.xml")])
        == 2
    )
    assert "cannot parse XML" in capsys.readouterr().err


# 3. identifier composition: warning in domestic context, error in exchange context
@pytest.mark.parametrize(
    ("vector", "rule"),
    [("DOC-003_docrefid_format.xml", "DOC-003"), ("MSG-001_messagerefid_format.xml", "MSG-001")],
)
def test_identifier_rules_severity_by_context(vector, rule, schema):
    dom = validate(VEC / vector, schema=schema)
    assert dom.ok and [f.severity for f in dom.findings if f.rule_id == rule] == ["warning"]
    exch = validate(VEC / vector, schema=schema, context="exchange")
    assert [f.severity for f in exch.findings if f.rule_id == rule] == ["error"]
