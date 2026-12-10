from __future__ import annotations

import json
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from lxml import etree

from carfkit import (
    RCASP,
    TIN,
    Address,
    CARFBody,
    CARFMessage,
    CryptoUser,
    DocSpec,
    MessageSpec,
    Organisation,
    Person,
    PersonName,
    Transaction,
    to_xml,
    validate,
)
from carfkit.builder import format_amount, format_units, group_transactions
from carfkit.inputs import InputError, load_input, message_from_dict
from carfkit.models import NS_CARF, new_doc_ref_id, new_message_ref_id

EX = Path(__file__).parent.parent / "examples"
C = f"{{{NS_CARF}}}"


def test_format_amount_two_decimals():
    assert format_amount(1000) == "1000.00"
    assert format_amount("12.345") == "12.35"
    assert format_amount(Decimal("0.5")) == "0.50"


def test_format_units_max_six_decimals():
    assert format_units("0.1") == "0.1"
    assert format_units("0.12345678") == "0.123457"
    assert format_units(Decimal("1E+3")) == "1000"


def test_group_transactions_one_category_per_element():
    t = [
        Transaction("BTC", "CryptoFiatIn", Decimal(1), "EUR", Decimal(1), 1),
        Transaction("ETH", "CryptoFiatIn", Decimal(1), "EUR", Decimal(1), 1),
        Transaction("BTC", "CryptoFiatOut", Decimal(1), "EUR", Decimal(1), 1),
        Transaction(
            "BTC", "CryptoFiatIn", Decimal(2), "EUR", Decimal(1), 1, exchange_type="CARF401"
        ),
    ]
    groups = group_transactions(t)
    assert [(a, len(items)) for a, items in groups] == [("BTC", 2), ("ETH", 1), ("BTC", 1)]


def test_id_helpers_follow_user_guide_structure():
    assert new_message_ref_id("DE", 2026, "FR", "X1") == "DE2026FRX1"
    assert new_doc_ref_id("DE", 2026, "abc") == "DE2026abc"
    assert new_doc_ref_id("DE", 2026).startswith("DE2026")


def _minimal() -> CARFMessage:
    return CARFMessage(
        MessageSpec(
            "DE",
            "DE",
            "DE2026DE1",
            "CARF701",
            date(2026, 12, 31),
            datetime(2027, 1, 2, 3, 4, 5, 678000),
        ),
        [
            CARFBody(
                RCASP(
                    Organisation(["DE"], [TIN("1", "DE")], ["R"], [Address("DE", "Berlin")]),
                    DocSpec("OECD1", "DE2026R"),
                    nexus="CARF901",
                ),
                [
                    CryptoUser(
                        Person(
                            ["DE"],
                            [TIN.notin()],
                            [PersonName("A", "B")],
                            [Address("DE", "Bonn")],
                            date(1990, 1, 1),
                        ),
                        DocSpec("OECD1", "DE2026U"),
                        [
                            Transaction(
                                "Bitcoin", "TransferWallet", Decimal("5"), "EUR", Decimal("0.1")
                            )
                        ],
                    )
                ],
            )
        ],
    )


def test_minimal_model_round_trip(schema):
    xml = to_xml(_minimal())
    root = etree.fromstring(xml)
    assert root.findtext(f"{C}MessageSpec/{C}Timestamp") == "2027-01-02T03:04:05.678"
    tw = root.find(f".//{C}TransferWallet")
    assert tw.find(C + "NumberofTransactions") is None
    assert tw.findtext(C + "Amount") == "5.00"
    report = validate(xml, schema=schema)
    assert report.ok, [f.to_dict() for f in report.findings]


def test_example_json_csv_builds_valid_report(schema):
    msg = load_input(
        EX / "dac8_de_2026.json", transactions_csv=EX / "dac8_de_2026_transactions.csv"
    )
    xml = to_xml(msg)
    report = validate(xml, schema=schema)
    assert report.findings == []
    root = etree.fromstring(xml)
    assert len(root.findall(f".//{C}CryptoUsers")) == 4
    cats = {etree.QName(e).localname for e in root.iterfind(f".//{C}RelevantTransactions/*")}
    assert cats >= {
        "CryptoToCryptoIn",
        "CryptoToCryptoOut",
        "CryptoFiatIn",
        "CryptoFiatOut",
        "CryptoTransferIn",
        "CryptoTransferOut",
        "TransferWallet",
        "RRPT",
    }
    # committed example output is reproducible
    assert xml == (EX / "dac8_de_2026.xml").read_bytes()


def test_input_errors(tmp_path):
    data = json.loads((EX / "dac8_de_2026.json").read_text(encoding="utf-8"))
    data["users"][0]["transactions"] = [
        {"crypto_asset": "X", "category": "Bogus", "amount": 1, "currency": "EUR", "units": 1}
    ]
    with pytest.raises(InputError, match="category"):
        message_from_dict(data)
    bad = tmp_path / "tx.csv"
    bad.write_text("user_ref,crypto_asset\nu,X\n", encoding="utf-8")
    with pytest.raises(InputError, match="missing CSV columns"):
        load_input(EX / "dac8_de_2026.json", transactions_csv=bad)
    bad.write_text(
        "user_ref,crypto_asset,category,amount,currency,units\nnobody,X,RRPT,1,EUR,1\n",
        encoding="utf-8",
    )
    with pytest.raises(InputError, match="unknown user_ref"):
        load_input(EX / "dac8_de_2026.json", transactions_csv=bad)


def test_international_nil_report_without_body(schema):
    data = {
        "message": {
            "transmitting_country": "DE",
            "receiving_country": "FR",
            "reporting_period": "2026-12-31",
            "message_type_indic": "CARF703",
            "message_ref_id": "DE2026FRNIL1",
            "timestamp": "2027-01-01T00:00:00",
        },
        "rcasp": None,
    }
    xml = to_xml(message_from_dict(data))
    assert validate(xml, schema=schema, context="exchange").findings == []


def test_not_well_formed():
    report = validate(b"<CARF_OECD><oops></CARF_OECD>", xsd=False)
    assert not report.ok and report.findings[0].rule_id == "XML"
