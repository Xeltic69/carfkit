"""Regenerate src/carfkit/input.schema.json (JSON Schema of the `carfkit build` input).

The layout is the one in docs/input-format.md and carfkit/inputs.py. Code lists
(countries, currencies, CARF/OECD codes) are read from the SHA-256-verified official
XSD (CARFXML_v1.5.xsd, oecdcarftypes_v5.0.xsd, isocarftypes_v1.1.xsd), so they are
exactly the XSD enumerations. The test suite regenerates the schema and compares it
with the committed file. Run: python scripts/make_input_schema.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from lxml import etree

from carfkit.inputs import (
    BODY_KEYS,
    CSV_COLUMNS,
    IDENT_KEYS,
    MESSAGE_KEYS,
    ORGANISATION_KEYS,
    PERSON_KEYS,
    RCASP_KEYS,
    TIN_KEYS,
    TOP_KEYS,
    USER_KEYS,
)
from carfkit.models import CATEGORIES
from carfkit.schema import ensure_schema

OUT = Path(__file__).resolve().parent.parent / "src" / "carfkit" / "input.schema.json"
SCHEMA_ID = "https://raw.githubusercontent.com/Xeltic69/carfkit/main/src/carfkit/input.schema.json"
XS = "{http://www.w3.org/2001/XMLSchema}"


def xsd_enums(xsd_dir: Path) -> dict[str, list[str]]:
    """Named simpleType -> enumeration values, plus the anonymous INType list."""
    out: dict[str, list[str]] = {}
    for f in ("CARFXML_v1.5.xsd", "oecdcarftypes_v5.0.xsd", "isocarftypes_v1.1.xsd"):
        tree = etree.parse(str(xsd_dir / f))
        for st in tree.iter(f"{XS}simpleType"):
            values = [e.get("value") for e in st.iter(f"{XS}enumeration")]
            if st.get("name") and values:
                out[st.get("name")] = values
        for attr in tree.iter(f"{XS}attribute"):
            if attr.get("name") == "INType":
                out["INType"] = [e.get("value") for e in attr.iter(f"{XS}enumeration")]
    return out


def _ref(name: str) -> dict[str, str]:
    return {"$ref": f"#/$defs/{name}"}


def _one_or_many(item: dict[str, Any]) -> dict[str, Any]:
    """carfkit accepts a single value or an array for the plural keys."""
    return {"anyOf": [item, {"type": "array", "items": item}]}


def _obj(
    keys: tuple[str, ...],
    props: dict[str, Any],
    required: tuple[str, ...] = (),
    description: str | None = None,
    **extra: Any,
) -> dict[str, Any]:
    missing = set(keys) ^ set(props)
    if missing:  # the schema must list exactly the keys carfkit accepts
        raise SystemExit(f"key mismatch with carfkit.inputs: {sorted(missing)}")
    out: dict[str, Any] = {"type": "object"}
    if description:
        out["description"] = description
    out["properties"] = {k: props[k] for k in keys}
    if required:
        out["required"] = list(required)
    out["additionalProperties"] = False
    out.update(extra)
    return out


def _not_both(a: str, b: str) -> dict[str, Any]:
    return {"not": {"required": [a, b]}}


def build_schema(xsd_dir: Path) -> dict[str, Any]:
    e = xsd_enums(xsd_dir)

    def enum(name: str, description: str) -> dict[str, Any]:
        return {"type": "string", "enum": e[name], "description": description}

    text = {"type": "string", "minLength": 1}
    date = {"type": "string", "pattern": r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$", "format": "date"}
    decimal = {
        "anyOf": [
            {"type": "number"},
            {"type": "string", "pattern": r"^\s*[+-]?([0-9]+(\.[0-9]*)?|\.[0-9]+)\s*$"},
        ],
        "description": "number, or a string to keep every digit",
    }
    integer = {"anyOf": [{"type": "integer"}, {"type": "string", "pattern": r"^\s*[0-9]+\s*$"}]}
    docspec = {
        "doc_type_indic": enum(
            "OECDDocTypeIndic_EnumType", "DocTypeIndic; default OECD1 (OECD11 with test: true)"
        ),
        "doc_ref_id": {**text, "description": "DocRefId; default: generated"},
        "corr_doc_ref_id": {**text, "description": "CorrDocRefId (corrections, deletions)"},
    }
    party_common = {
        "res_country_code": _ref("country"),
        "res_country_codes": _one_or_many(_ref("country")),
        "tin": _ref("tin"),
        "tins": _one_or_many(_ref("tin")),
        "address": _ref("address"),
        "addresses": _one_or_many(_ref("address")),
        "iin": _ref("identification_number"),
        "iins": _one_or_many(_ref("identification_number")),
    }
    party_rules = [
        _not_both("res_country_code", "res_country_codes"),
        _not_both("tin", "tins"),
        _not_both("name", "names"),
        _not_both("address", "addresses"),
        _not_both("iin", "iins"),
    ]
    party_choice = {
        "oneOf": [{"required": ["individual"]}, {"required": ["entity"]}],
    }
    transfer_types = e["TransferType_EnumType"] + e["TransferOutType_EnumType"]
    tx_props = {
        "user_ref": {
            "type": ["string", "integer"],
            "description": "optional inline; must equal the user's ref",
        },
        "crypto_asset": {**text, "description": "name of the Relevant Crypto-Asset"},
        "category": {"type": "string", "enum": list(CATEGORIES)},
        "number_of_transactions": {
            **integer,
            "description": "required except for TransferWallet",
        },
        "amount": {**decimal, "description": "aggregate amount; rounded half-up to 2 decimals"},
        "currency": _ref("currency"),
        "units": {**decimal, "description": "number of units; rounded to 6 decimals"},
        "exchange_type": enum("ExchangeType_EnumType", "exchange categories"),
        "transfer_type": {
            "type": "string",
            "enum": transfer_types,
            "description": "transfer categories: CARF501-509 (in), CARF601-606 (out)",
        },
        "alt_valuation": enum("AltValuation_EnumType", "alternative valuation method"),
    }
    person_name_props = {
        "first_name": text,
        "last_name": text,
        "middle_names": _one_or_many(text),
        "titles": _one_or_many(text),
        "generation_identifiers": _one_or_many(text),
        "suffixes": _one_or_many(text),
        "preceding_title": text,
        "name_prefix": text,
        "general_suffix": text,
        "name_type": enum("OECDNameType_EnumType", "nameType attribute"),
        "first_name_type": {**text, "description": "xnlNameType of FirstName"},
        "last_name_type": {**text, "description": "xnlNameType of LastName"},
        "name_prefix_type": {**text, "description": "xnlNameType of NamePrefix"},
        "middle_name_types": {
            "type": "array",
            "items": {"type": ["string", "null"]},
            "description": "xnlNameType per middle name (parallel to middle_names), null = none",
        },
    }
    defs: dict[str, Any] = {
        "country": {**enum("CountryCode_Type", "ISO 3166-1 alpha-2 country code")},
        "currency": {**enum("currCode_Type", "ISO 4217 currency code")},
        "tin": {
            "anyOf": [
                {"type": "string", "description": '"NOTIN" = no TIN (unknown="true")'},
                _obj(
                    TIN_KEYS,
                    {
                        "value": text,
                        "issued_by": _ref("country"),
                        "unknown": {"type": "boolean"},
                    },
                    ("value",),
                ),
            ]
        },
        "identification_number": {
            "anyOf": [
                {"type": "string"},
                _obj(
                    IDENT_KEYS,
                    {
                        "value": text,
                        "issued_by": _ref("country"),
                        "in_type": {"type": "string", "enum": e["INType"]},
                    },
                    ("value",),
                ),
            ]
        },
        "address": _obj(
            (
                "country_code",
                "city",
                "street",
                "building_identifier",
                "suite_identifier",
                "floor_identifier",
                "district_name",
                "pob",
                "post_code",
                "country_subentity",
                "additional_address_info",
                "legal_address_type",
            ),
            {
                "country_code": _ref("country"),
                "city": text,
                **{
                    k: text
                    for k in (
                        "street",
                        "building_identifier",
                        "suite_identifier",
                        "floor_identifier",
                        "district_name",
                        "pob",
                        "post_code",
                        "country_subentity",
                        "additional_address_info",
                    )
                },
                "legal_address_type": enum("OECDLegalAddressType_EnumType", "legalAddressType"),
            },
            ("country_code", "city"),
        ),
        "person_name": _obj(
            tuple(person_name_props), person_name_props, ("first_name", "last_name")
        ),
        "organisation_name": {
            "anyOf": [
                text,
                _obj(
                    ("value", "name_type"),
                    {"value": text, "name_type": enum("OECDNameType_EnumType", "nameType")},
                    ("value",),
                ),
            ]
        },
        "person": _obj(
            PERSON_KEYS,
            {
                **party_common,
                "name": _ref("person_name"),
                "names": _one_or_many(_ref("person_name")),
                "first_name": {**text, "description": "short form instead of names"},
                "last_name": {**text, "description": "short form instead of names"},
                "birth_date": date,
                "birth_place": _obj(
                    ("city", "country_code", "former_country_name", "city_subentity"),
                    {
                        "city": text,
                        "country_code": _ref("country"),
                        "former_country_name": text,
                        "city_subentity": text,
                    },
                    ("city",),
                ),
            },
            ("birth_date",),
            "an individual (Person_Type)",
            allOf=[
                *party_rules,
                {  # names/name or the first_name + last_name short form, not both
                    "if": {"anyOf": [{"required": ["names"]}, {"required": ["name"]}]},
                    "then": {
                        "not": {
                            "anyOf": [{"required": ["first_name"]}, {"required": ["last_name"]}]
                        }
                    },
                },
            ],
        ),
        "organisation": _obj(
            ORGANISATION_KEYS,
            {
                **party_common,
                "name": _ref("organisation_name"),
                "names": _one_or_many(_ref("organisation_name")),
                "in": _ref("identification_number"),
                "ins": _one_or_many(_ref("identification_number")),
            },
            (),
            "an entity (Organisation_Type)",
            allOf=[*party_rules, _not_both("in", "ins")],
        ),
        "transaction": _obj(
            CSV_COLUMNS,
            tx_props,
            ("crypto_asset", "category", "amount", "currency", "units"),
            "one aggregated RelevantTransactions line (same keys as the CSV columns)",
        ),
        "rcasp": _obj(
            RCASP_KEYS,
            {
                "individual": _ref("person"),
                "entity": _ref("organisation"),
                "nexus": enum("Nexus_EnumType", "Nexus"),
                "other_nexus": _obj(
                    ("nexus", "res_country_code"),
                    {"nexus": enum("Nexus_EnumType", "Nexus"), "res_country_code": _ref("country")},
                    ("nexus", "res_country_code"),
                ),
                **docspec,
            },
            (),
            "the Reporting Crypto-Asset Service Provider",
            **party_choice,
        ),
        "user": _obj(
            USER_KEYS,
            {
                "ref": {
                    "type": ["string", "integer"],
                    "description": "used by the CSV user_ref; default: the array index",
                },
                "individual": _ref("person"),
                "entity": _ref("organisation"),
                "controlling_persons": {
                    "type": "array",
                    "items": _obj(
                        ("types", "type", "individual"),
                        {
                            "types": _one_or_many(
                                enum("CarfCtrlgPersonType_EnumType", "CtrlgPersonType")
                            ),
                            "type": enum("CarfCtrlgPersonType_EnumType", "CtrlgPersonType"),
                            "individual": _ref("person"),
                        },
                        ("individual",),
                        allOf=[_not_both("type", "types")],
                    ),
                },
                "transactions": {"type": "array", "items": _ref("transaction")},
                **docspec,
            },
            (),
            "a Crypto-Asset User",
            **party_choice,
        ),
        "body": _obj(
            BODY_KEYS,
            {"rcasp": _ref("rcasp"), "users": {"type": "array", "items": _ref("user")}},
            ("rcasp",),
            "one CARFBody",
        ),
    }
    message = _obj(
        MESSAGE_KEYS,
        {
            "transmitting_country": _ref("country"),
            "receiving_country": _ref("country"),
            "reporting_period": {**date, "description": "last day of the period"},
            "message_type_indic": enum(
                "CarfMessageTypeIndic_EnumType", "MessageTypeIndic; default CARF701"
            ),
            "message_ref_id": {**text, "description": "MessageRefId; default: generated"},
            "timestamp": {"type": "string", "description": "xsd:dateTime; default: now"},
            "sending_entity_in": text,
            "warning": text,
            "contact": text,
            "version": {
                "type": ["string", "null"],
                "description": 'version attribute of CARF_OECD; default "1.5", null = none',
            },
            "test": {"type": "boolean", "description": "true = default DocTypeIndic OECD11"},
        },
        ("transmitting_country", "receiving_country", "reporting_period"),
        "MessageSpec",
    )
    top = _obj(
        TOP_KEYS,
        {
            "$schema": {"type": "string", "description": "URL of this schema (for editors)"},
            "message": message,
            "rcasp": {
                "anyOf": [_ref("rcasp"), {"type": "null"}],
                "description": "null = international nil report without CARFBody",
            },
            "users": {"type": "array", "items": _ref("user")},
            "bodies": {
                "type": "array",
                "items": _ref("body"),
                "description": "several CARFBody elements; instead of rcasp + users",
            },
        },
        ("message",),
        allOf=[_not_both("bodies", "rcasp"), _not_both("bodies", "users")],
    )
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": SCHEMA_ID,
        "title": "carfkit build input (OECD CARF XML v1.5)",
        "description": (
            "Input layout of 'carfkit build' (docs/input-format.md). Code lists are the "
            "enumerations of the official CARF XSD v1.5. Not tax or legal advice."
        ),
        **top,
        "$defs": defs,
    }


def render(schema: dict[str, Any]) -> str:
    return json.dumps(schema, indent=2, ensure_ascii=False) + "\n"


def main() -> int:
    OUT.write_text(render(build_schema(ensure_schema())), encoding="utf-8", newline="\n")
    print(f"wrote {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
