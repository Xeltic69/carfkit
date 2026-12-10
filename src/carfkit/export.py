"""Models -> the documented JSON (+ CSV) input layout (the inverse of ``carfkit.inputs``).

``message_to_dict(parse_xml(path))`` turns an existing CARF XML file into the editable
JSON layout of ``docs/input-format.md``; ``carfkit build`` turns it back into XML.
DocSpec values and MessageRefId are always written out, so a rebuilt message keeps
its identifiers. Amounts and units are written as strings to keep every digit.
"""

from __future__ import annotations

import csv
from datetime import date, datetime
from pathlib import Path
from typing import Any

from .inputs import CSV_COLUMNS
from .models import (
    TIN,
    Address,
    CARFBody,
    CARFMessage,
    CryptoUser,
    DocSpec,
    IdentificationNumber,
    OrganisationName,
    Party,
    Person,
    PersonName,
    Transaction,
)


def _clean(d: dict[str, Any]) -> dict[str, Any]:
    """Drop keys whose value is None or an empty list."""
    return {k: v for k, v in d.items() if v is not None and v != []}


def _iso(value: date | datetime | str) -> str:
    return value if isinstance(value, str) else value.isoformat()


def _tin(t: TIN) -> dict[str, Any]:
    return _clean({"value": t.value, "issued_by": t.issued_by, "unknown": t.unknown})


def _ident(i: IdentificationNumber) -> dict[str, Any]:
    return _clean({"value": i.value, "issued_by": i.issued_by, "in_type": i.in_type})


def _address(a: Address) -> dict[str, Any]:
    return _clean(
        {
            "country_code": a.country_code,
            "city": a.city,
            "street": a.street,
            "building_identifier": a.building_identifier,
            "suite_identifier": a.suite_identifier,
            "floor_identifier": a.floor_identifier,
            "district_name": a.district_name,
            "pob": a.pob,
            "post_code": a.post_code,
            "country_subentity": a.country_subentity,
            "additional_address_info": a.additional_address_info,
            "legal_address_type": a.legal_address_type,
        }
    )


def _name(n: PersonName) -> dict[str, Any]:
    return _clean(
        {
            "preceding_title": n.preceding_title,
            "titles": list(n.titles),
            "first_name": n.first_name,
            "first_name_type": n.first_name_type,
            "middle_names": list(n.middle_names),
            "middle_name_types": list(n.middle_name_types)
            if any(t is not None for t in n.middle_name_types)
            else None,
            "name_prefix": n.name_prefix,
            "name_prefix_type": n.name_prefix_type,
            "last_name": n.last_name,
            "last_name_type": n.last_name_type,
            "generation_identifiers": list(n.generation_identifiers),
            "suffixes": list(n.suffixes),
            "general_suffix": n.general_suffix,
            "name_type": n.name_type,
        }
    )


def _person(p: Person) -> dict[str, Any]:
    bp = p.birth_place
    return _clean(
        {
            "res_country_codes": list(p.res_country_codes),
            "tins": [_tin(t) for t in p.tins],
            "iins": [_ident(i) for i in p.iins],
            "names": [_name(n) for n in p.names],
            "addresses": [_address(a) for a in p.addresses],
            "birth_date": _iso(p.birth_date),
            "birth_place": _clean(
                {
                    "city": bp.city,
                    "city_subentity": bp.city_subentity,
                    "country_code": bp.country_code,
                    "former_country_name": bp.former_country_name,
                }
            )
            if bp
            else None,
        }
    )


def _party(party: Party) -> dict[str, Any]:
    if isinstance(party, Person):
        return {"individual": _person(party)}
    names: list[Any] = [
        _clean({"value": n.value, "name_type": n.name_type})
        if isinstance(n, OrganisationName) and n.name_type
        else (n.value if isinstance(n, OrganisationName) else n)
        for n in party.names
    ]
    return {
        "entity": _clean(
            {
                "res_country_codes": list(party.res_country_codes),
                "tins": [_tin(t) for t in party.tins],
                "ins": [_ident(i) for i in party.ins],
                "iins": [_ident(i) for i in party.iins],
                "names": names,
                "addresses": [_address(a) for a in party.addresses],
            }
        )
    }


def _docspec(ds: DocSpec) -> dict[str, Any]:
    return _clean(
        {
            "doc_type_indic": ds.doc_type_indic,
            "doc_ref_id": ds.doc_ref_id,
            "corr_doc_ref_id": ds.corr_doc_ref_id,
        }
    )


def transaction_to_dict(t: Transaction) -> dict[str, Any]:
    """One transaction with the keys of the transactions CSV (numbers as strings)."""
    return _clean(
        {
            "crypto_asset": t.crypto_asset,
            "category": t.category,
            "number_of_transactions": t.number_of_transactions,
            "amount": format(t.amount, "f"),
            "currency": t.currency,
            "units": format(t.units, "f"),
            "exchange_type": t.exchange_type,
            "transfer_type": t.transfer_type,
            "alt_valuation": t.alt_valuation,
        }
    )


def _user(u: CryptoUser, ref: str, inline: bool) -> dict[str, Any]:
    d: dict[str, Any] = {"ref": ref, **_party(u.party)}
    if u.controlling_persons:
        d["controlling_persons"] = [
            {"types": list(cp.types), "individual": _person(cp.individual)}
            for cp in u.controlling_persons
        ]
    if inline and u.transactions:
        d["transactions"] = [transaction_to_dict(t) for t in u.transactions]
    d.update(_docspec(u.doc_spec))
    return d


def _body(body: CARFBody, refs: dict[int, str], inline: bool) -> dict[str, Any]:
    r = body.rcasp
    rcasp: dict[str, Any] = _party(r.party)
    if r.nexus:
        rcasp["nexus"] = r.nexus
    if r.other_nexus:
        rcasp["other_nexus"] = {"nexus": r.other_nexus[0], "res_country_code": r.other_nexus[1]}
    rcasp.update(_docspec(r.doc_spec))
    return {"rcasp": rcasp, "users": [_user(u, refs[id(u)], inline) for u in body.users]}


def _refs(msg: CARFMessage) -> dict[int, str]:
    users = [u for b in msg.bodies for u in b.users]
    return {id(u): f"u{i}" for i, u in enumerate(users, start=1)}


def message_to_dict(msg: CARFMessage, *, inline_transactions: bool = True) -> dict[str, Any]:
    """Return the JSON input layout for ``msg``.

    One CARFBody becomes top-level ``rcasp``/``users``; none becomes ``"rcasp": null``
    (nil report without CARFBody); several become ``bodies``. Users get refs
    ``u1``, ``u2``, ... (unique across bodies). With ``inline_transactions=False``
    the transactions are left out; write them with :func:`write_transactions_csv`.
    """
    ms = msg.message_spec
    data: dict[str, Any] = {
        "message": _clean(
            {
                "transmitting_country": ms.transmitting_country,
                "receiving_country": ms.receiving_country,
                "reporting_period": _iso(ms.reporting_period),
                "message_type_indic": ms.message_type_indic,
                "message_ref_id": ms.message_ref_id,
                "timestamp": _iso(ms.timestamp),
                "sending_entity_in": ms.sending_entity_in,
                "warning": ms.warning,
                "contact": ms.contact,
            }
        )
    }
    if msg.version != "1.5":  # the default of the input layout
        data["message"]["version"] = msg.version
    refs = _refs(msg)
    bodies = [_body(b, refs, inline_transactions) for b in msg.bodies]
    if not bodies:
        data["rcasp"] = None
    elif len(bodies) == 1:
        data.update(bodies[0])
    else:
        data["bodies"] = bodies
    return data


def write_transactions_csv(msg: CARFMessage, path: str | Path) -> int:
    """Write all transactions as the transactions CSV (refs as in ``message_to_dict``).

    Returns the number of rows written.
    """
    refs = _refs(msg)
    rows = 0
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        for body in msg.bodies:
            for u in body.users:
                for t in u.transactions:
                    writer.writerow({"user_ref": refs[id(u)], **transaction_to_dict(t)})
                    rows += 1
    return rows
