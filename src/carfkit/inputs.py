"""Simple reporting-provider input layout: JSON (+ optional transactions CSV) -> models.

The layout is documented in ``docs/input-format.md``. Summary::

    {
      "message": {"transmitting_country": "DE", "receiving_country": "DE",
                  "reporting_period": "2026-12-31", "message_type_indic": "CARF701"},
      "rcasp": {"entity": {...}, "nexus": "CARF906"},
      "users": [{"ref": "u1", "individual": {...}, "transactions": [...]}]
    }

Transactions can also come from a CSV file with the columns
``user_ref,crypto_asset,category,number_of_transactions,amount,currency,units,
exchange_type,transfer_type,alt_valuation``.
"""

from __future__ import annotations

import csv
import json
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from .models import (
    CATEGORIES,
    RCASP,
    TIN,
    Address,
    BirthPlace,
    CARFBody,
    CARFMessage,
    ControllingPerson,
    CryptoUser,
    DocSpec,
    IdentificationNumber,
    MessageSpec,
    Organisation,
    Party,
    Person,
    PersonName,
    Transaction,
    new_doc_ref_id,
    new_message_ref_id,
)

CSV_COLUMNS = (
    "user_ref",
    "crypto_asset",
    "category",
    "number_of_transactions",
    "amount",
    "currency",
    "units",
    "exchange_type",
    "transfer_type",
    "alt_valuation",
)


class InputError(ValueError):
    pass


def _list(d: dict, plural: str, singular: str) -> list:
    if plural in d:
        v = d[plural]
        return v if isinstance(v, list) else [v]
    return [d[singular]] if singular in d else []


def _tin(v: Any) -> TIN:
    if isinstance(v, str):
        return TIN.notin() if v == "NOTIN" else TIN(v)
    return TIN(v["value"], v.get("issued_by"), v.get("unknown"))


def _ident(v: Any) -> IdentificationNumber:
    if isinstance(v, str):
        return IdentificationNumber(v)
    return IdentificationNumber(v["value"], v.get("issued_by"), v.get("in_type"))


def _address(v: dict) -> Address:
    return Address(**v)


def _name(v: dict) -> PersonName:
    return PersonName(**v)


def _person(d: dict) -> Person:
    names = [_name(n) for n in d.get("names", [])]
    if not names and "first_name" in d:
        names = [PersonName(d["first_name"], d["last_name"])]
    bp = d.get("birth_place")
    return Person(
        res_country_codes=_list(d, "res_country_codes", "res_country_code"),
        tins=[_tin(t) for t in _list(d, "tins", "tin")],
        names=names,
        addresses=[_address(a) for a in _list(d, "addresses", "address")],
        birth_date=date.fromisoformat(d["birth_date"]),
        birth_place=BirthPlace(**bp) if bp else None,
        iins=[_ident(i) for i in d.get("iins", [])],
    )


def _organisation(d: dict) -> Organisation:
    return Organisation(
        res_country_codes=_list(d, "res_country_codes", "res_country_code"),
        tins=[_tin(t) for t in _list(d, "tins", "tin")],
        names=_list(d, "names", "name"),
        addresses=[_address(a) for a in _list(d, "addresses", "address")],
        ins=[_ident(i) for i in d.get("ins", [])],
        iins=[_ident(i) for i in d.get("iins", [])],
    )


def _party(d: dict, where: str) -> Party:
    if "individual" in d:
        return _person(d["individual"])
    if "entity" in d:
        return _organisation(d["entity"])
    raise InputError(f"{where}: needs 'individual' or 'entity'")


def _transaction(d: dict, where: str) -> Transaction:
    cat = d.get("category")
    if cat not in CATEGORIES:
        raise InputError(f"{where}: category must be one of {', '.join(CATEGORIES)}")
    n = d.get("number_of_transactions")
    return Transaction(
        crypto_asset=str(d["crypto_asset"]),
        category=cat,
        amount=Decimal(str(d["amount"])),
        currency=str(d["currency"]),
        units=Decimal(str(d["units"])),
        number_of_transactions=int(n) if n not in (None, "") else None,
        exchange_type=d.get("exchange_type") or None,
        transfer_type=d.get("transfer_type") or None,
        alt_valuation=d.get("alt_valuation") or None,
    )


def read_transactions_csv(path: str | Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        missing = {"user_ref", "crypto_asset", "category", "amount", "currency", "units"} - set(
            reader.fieldnames or []
        )
        if missing:
            raise InputError(f"{path}: missing CSV columns {sorted(missing)}")
        return [dict(row) for row in reader]


def message_from_dict(
    data: dict, *, transactions_csv: str | Path | None = None, now: datetime | None = None
) -> CARFMessage:
    """Convert the documented JSON layout into a :class:`CARFMessage`."""
    m = data["message"]
    tc, rc = m["transmitting_country"], m["receiving_country"]
    rp = date.fromisoformat(m["reporting_period"])
    mti = m.get("message_type_indic", "CARF701")
    default_indic = "OECD11" if m.get("test") else "OECD1"
    spec = MessageSpec(
        transmitting_country=tc,
        receiving_country=rc,
        message_ref_id=m.get("message_ref_id") or new_message_ref_id(tc, rp.year, rc),
        message_type_indic=mti,
        reporting_period=rp,
        timestamp=datetime.fromisoformat(m["timestamp"])
        if m.get("timestamp")
        else (now or datetime.now()),
        sending_entity_in=m.get("sending_entity_in"),
        warning=m.get("warning"),
        contact=m.get("contact"),
    )

    def docspec(d: dict) -> DocSpec:
        return DocSpec(
            d.get("doc_type_indic", default_indic),
            d.get("doc_ref_id") or new_doc_ref_id(tc, rp.year),
            d.get("corr_doc_ref_id"),
        )

    r = data.get("rcasp")
    if not r:  # international nil report (CARF703) without CARFBody
        return CARFMessage(spec, [])
    on = r.get("other_nexus")
    rcasp = RCASP(
        party=_party(r, "rcasp"),
        doc_spec=docspec(r),
        nexus=r.get("nexus"),
        other_nexus=(on["nexus"], on["res_country_code"]) if on else None,
    )
    users: list[CryptoUser] = []
    by_ref: dict[str, CryptoUser] = {}
    for i, u in enumerate(data.get("users", [])):
        where = f"users[{i}]"
        user = CryptoUser(
            party=_party(u, where),
            doc_spec=docspec(u),
            transactions=[
                _transaction(t, f"{where}.transactions[{j}]")
                for j, t in enumerate(u.get("transactions", []))
            ],
            controlling_persons=[
                ControllingPerson(_person(cp["individual"]), list(cp["types"]))
                for cp in u.get("controlling_persons", [])
            ],
        )
        users.append(user)
        by_ref[str(u.get("ref", i))] = user
    if transactions_csv:
        for k, row in enumerate(read_transactions_csv(transactions_csv), start=2):
            user = by_ref.get(row["user_ref"])
            if user is None:
                raise InputError(f"{transactions_csv}:{k}: unknown user_ref '{row['user_ref']}'")
            user.transactions.append(_transaction(row, f"{transactions_csv}:{k}"))
    return CARFMessage(spec, [CARFBody(rcasp, users)])


def load_input(path: str | Path, *, transactions_csv: str | Path | None = None) -> CARFMessage:
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    return message_from_dict(data, transactions_csv=transactions_csv)
