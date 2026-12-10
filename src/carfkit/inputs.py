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
import io
import json
import re
from collections.abc import Callable
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from .models import (
    CATEGORIES,
    MAX_INTEGER_DIGITS,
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
    OrganisationName,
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
    """Invalid input; the message starts with the JSON path or CSV location."""


#: Anything outside the XML 1.0 ``Char`` production (W3C XML 1.0 Fifth Edition,
#: section 2.2): NUL and other C0 controls except tab/LF/CR, lone surrogates,
#: U+FFFE and U+FFFF. Such text cannot be written to an XML document at all.
_NON_XML_CHAR = re.compile("[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")


def check_xml_chars(value: Any, path: str) -> None:
    """Raise :class:`InputError` for the first string (at any depth) XML 1.0 cannot carry."""
    stack = [(value, path)]
    while stack:
        v, p = stack.pop()
        if isinstance(v, str):
            m = _NON_XML_CHAR.search(v)
            if m:
                raise InputError(
                    f"{p}: character U+{ord(m.group()):04X} at position {m.start()} cannot "
                    "be written to XML (XML 1.0 allows no NUL, no control characters other "
                    "than tab/newline/carriage return, no lone surrogates)"
                )
        elif isinstance(v, dict):
            stack.extend((x, f"{p}.{k}") for k, x in reversed(list(v.items())))
        elif isinstance(v, list):
            stack.extend((x, f"{p}[{i}]") for i, x in reversed(list(enumerate(v))))


def _type(v: Any) -> str:
    return {dict: "object", list: "array", str: "string", bool: "boolean"}.get(
        type(v),
        "null" if v is None else "number" if isinstance(v, (int, float)) else type(v).__name__,
    )


def _obj(v: Any, path: str) -> dict:
    if not isinstance(v, dict):
        raise InputError(f"{path}: expected an object, got {_type(v)}")
    return v


def _str(d: dict, key: str, path: str, *, required: bool = False) -> str | None:
    v = d.get(key)
    if v is None or v == "":
        if required:
            raise InputError(f"{path}.{key}: required string is missing")
        return None
    if not isinstance(v, str):
        raise InputError(f"{path}.{key}: expected a string, got {_type(v)}")
    return v


def _items(d: dict, plural: str, singular: str, path: str) -> list[tuple[Any, str]]:
    """Accept ``plural`` (array, or a single value) or ``singular``; return (value, path)."""
    if d.get(plural) is not None:
        v = d[plural]
        if isinstance(v, list):
            return [(x, f"{path}.{plural}[{i}]") for i, x in enumerate(v)]
        return [(v, f"{path}.{plural}")]
    if d.get(singular) is not None:
        return [(d[singular], f"{path}.{singular}")]
    return []


def _strs(d: dict, plural: str, singular: str, path: str) -> list[str]:
    out = []
    for v, p in _items(d, plural, singular, path):
        if not isinstance(v, str):
            raise InputError(f"{p}: expected a string, got {_type(v)}")
        out.append(v)
    return out


def _date(d: dict, key: str, path: str) -> date:
    s = _str(d, key, path, required=True)
    try:
        return date.fromisoformat(s)
    except ValueError:
        raise InputError(f"{path}.{key}: '{s}' is not a date (YYYY-MM-DD)") from None


def _decimal(d: dict, key: str, path: str) -> Decimal:
    v = d.get(key)
    if v is None or v == "":
        raise InputError(f"{path}.{key}: required number is missing")
    if isinstance(v, bool) or not isinstance(v, (int, float, str)):
        raise InputError(f"{path}.{key}: expected a number, got {_type(v)}")
    try:
        result = Decimal(str(v).strip())
    except InvalidOperation:
        raise InputError(f"{path}.{key}: '{v}' is not a number") from None
    if not result.is_finite():
        raise InputError(f"{path}.{key}: '{v}' is not a finite number")
    if result and result.adjusted() >= MAX_INTEGER_DIGITS:
        raise InputError(
            f"{path}.{key}: number has more than {MAX_INTEGER_DIGITS} integer digits "
            "(carfkit limit)"
        )
    return result


def _int(d: dict, key: str, path: str) -> int | None:
    v = d.get(key)
    if v is None or v == "":
        return None
    if isinstance(v, bool) or not isinstance(v, (int, str)):
        raise InputError(f"{path}.{key}: expected an integer, got {_type(v)}")
    try:
        return int(str(v).strip())
    except ValueError:
        raise InputError(f"{path}.{key}: '{v}' is not an integer") from None


def _kwargs(
    v: Any,
    path: str,
    required: tuple[str, ...],
    strings: tuple[str, ...],
    lists: tuple[str, ...] = (),
) -> dict:
    d = _obj(v, path)
    unknown = set(d) - set(required) - set(strings) - set(lists)
    if unknown:
        raise InputError(f"{path}: unknown key(s) {sorted(unknown)}")
    out: dict[str, Any] = {}
    for k in required:
        out[k] = _str(d, k, path, required=True)
    for k in strings:
        if (s := _str(d, k, path)) is not None:
            out[k] = s
    for k in lists:
        if d.get(k) is not None:
            out[k] = _strs(d, k, k, path)
    return out


def _tin(v: Any, path: str) -> TIN:
    if isinstance(v, str):
        return TIN.notin() if v == "NOTIN" else TIN(v)
    d = _obj(v, path)
    unknown = d.get("unknown")
    if unknown is not None and not isinstance(unknown, bool):
        raise InputError(f"{path}.unknown: expected a boolean, got {_type(unknown)}")
    return TIN(_str(d, "value", path, required=True), _str(d, "issued_by", path), unknown)


def _ident(v: Any, path: str) -> IdentificationNumber:
    if isinstance(v, str):
        return IdentificationNumber(v)
    d = _obj(v, path)
    return IdentificationNumber(
        _str(d, "value", path, required=True), _str(d, "issued_by", path), _str(d, "in_type", path)
    )


ADDRESS_KEYS = (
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
)


def _address(v: Any, path: str) -> Address:
    return Address(**_kwargs(v, path, ("country_code", "city"), ADDRESS_KEYS))


def _name(v: Any, path: str) -> PersonName:
    d = dict(_obj(v, path))
    types_raw = d.pop("middle_name_types", None)
    kwargs = _kwargs(
        d,
        path,
        ("first_name", "last_name"),
        (
            "preceding_title",
            "name_prefix",
            "general_suffix",
            "name_type",
            "first_name_type",
            "last_name_type",
            "name_prefix_type",
        ),
        ("middle_names", "titles", "generation_identifiers", "suffixes"),
    )
    if types_raw is not None:
        if not isinstance(types_raw, list):
            raise InputError(f"{path}.middle_name_types: expected an array, got {_type(types_raw)}")
        for i, t in enumerate(types_raw):
            if t is not None and not isinstance(t, str):
                raise InputError(
                    f"{path}.middle_name_types[{i}]: expected a string or null, got {_type(t)}"
                )
        if len(types_raw) > len(kwargs.get("middle_names", [])):
            raise InputError(f"{path}.middle_name_types: more entries than middle_names")
        kwargs["middle_name_types"] = list(types_raw)
    return PersonName(**kwargs)


def _org_name(v: Any, path: str) -> str | OrganisationName:
    if isinstance(v, str):
        return v
    d = _kwargs(v, path, ("value",), ("name_type",))
    return OrganisationName(d["value"], d.get("name_type"))


def _person(v: Any, path: str) -> Person:
    d = _obj(v, path)
    names = [_name(n, p) for n, p in _items(d, "names", "name", path)]
    if not names and d.get("first_name") is not None:
        names = [
            PersonName(
                _str(d, "first_name", path, required=True),
                _str(d, "last_name", path, required=True),
            )
        ]
    bp = d.get("birth_place")
    return Person(
        res_country_codes=_strs(d, "res_country_codes", "res_country_code", path),
        tins=[_tin(t, p) for t, p in _items(d, "tins", "tin", path)],
        names=names,
        addresses=[_address(a, p) for a, p in _items(d, "addresses", "address", path)],
        birth_date=_date(d, "birth_date", path),
        birth_place=BirthPlace(
            **_kwargs(
                bp,
                f"{path}.birth_place",
                ("city",),
                ("country_code", "former_country_name", "city_subentity"),
            )
        )
        if bp is not None
        else None,
        iins=[_ident(i, p) for i, p in _items(d, "iins", "iin", path)],
    )


def _organisation(v: Any, path: str) -> Organisation:
    d = _obj(v, path)
    return Organisation(
        res_country_codes=_strs(d, "res_country_codes", "res_country_code", path),
        tins=[_tin(t, p) for t, p in _items(d, "tins", "tin", path)],
        names=[_org_name(n, p) for n, p in _items(d, "names", "name", path)],
        addresses=[_address(a, p) for a, p in _items(d, "addresses", "address", path)],
        ins=[_ident(i, p) for i, p in _items(d, "ins", "in", path)],
        iins=[_ident(i, p) for i, p in _items(d, "iins", "iin", path)],
    )


def _party(d: dict, where: str) -> Party:
    if d.get("individual") is not None:
        return _person(d["individual"], f"{where}.individual")
    if d.get("entity") is not None:
        return _organisation(d["entity"], f"{where}.entity")
    raise InputError(f"{where}: needs 'individual' or 'entity'")


def _transaction(v: Any, where: str) -> Transaction:
    d = _obj(v, where)
    cat = d.get("category")
    if cat not in CATEGORIES:
        raise InputError(f"{where}.category: must be one of {', '.join(CATEGORIES)}")
    return Transaction(
        crypto_asset=_str(d, "crypto_asset", where, required=True),
        category=cat,
        amount=_decimal(d, "amount", where),
        currency=_str(d, "currency", where, required=True),
        units=_decimal(d, "units", where),
        number_of_transactions=_int(d, "number_of_transactions", where),
        exchange_type=_str(d, "exchange_type", where),
        transfer_type=_str(d, "transfer_type", where),
        alt_valuation=_str(d, "alt_valuation", where),
    )


def read_transactions_csv(path: str | Path) -> list[dict]:
    """Read the transactions CSV (UTF-8, optional BOM). Raises InputError or OSError."""
    raw = Path(path).read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        line = raw[: exc.start].count(b"\n") + 1
        raise InputError(
            f"{path}: line {line}: byte 0x{raw[exc.start]:02X} is not UTF-8; save the file "
            "as UTF-8 (in Excel: 'CSV UTF-8')"
        ) from None
    reader = csv.DictReader(io.StringIO(text, newline=""))
    try:
        missing = {"user_ref", "crypto_asset", "category", "amount", "currency", "units"}
        missing -= set(reader.fieldnames or [])
        if missing:
            raise InputError(f"{path}: missing CSV columns {sorted(missing)}")
        rows = []
        for row in reader:
            # Python >= 3.11 csv accepts NUL; check every row on every version.
            check_xml_chars(dict(row), f"{path}:{reader.line_num}")
            rows.append(dict(row))
        return rows
    except csv.Error as exc:
        raise InputError(f"{path}: line {reader.line_num}: {exc}") from None


def _array(d: dict, key: str, path: str) -> list[tuple[Any, str]]:
    v = d.get(key)
    if v is None:
        return []
    if not isinstance(v, list):
        raise InputError(f"{path}.{key}: expected an array, got {_type(v)}")
    return [(x, f"{path}.{key}[{i}]") for i, x in enumerate(v)]


#: Lexical form of xsd:dateTime (XML Schema Part 2, 3.2.7.1) with a four-digit year.
_XSD_DATETIME = re.compile(r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(\.\d+)?(Z|[+-](\d{2}):(\d{2}))?")


def is_xsd_datetime(text: str) -> bool:
    """True if ``text`` is an xsd:dateTime value (4-digit year, no 24:00:00)."""
    m = _XSD_DATETIME.fullmatch(text)
    if m is None:
        return False
    try:
        datetime.strptime(m.group(1), "%Y-%m-%dT%H:%M:%S")
    except ValueError:
        return False
    if m.group(4) is not None:
        hh, mm = int(m.group(4)), int(m.group(5))
        if mm > 59 or hh > 14 or (hh == 14 and mm):
            return False
    return True


def message_from_dict(
    data: dict, *, transactions_csv: str | Path | None = None, now: datetime | None = None
) -> CARFMessage:
    """Convert the documented JSON layout into a :class:`CARFMessage`.

    Raises :class:`InputError` with the JSON path of the first problem.
    """
    data = _obj(data, "$")
    check_xml_chars(data, "$")
    m = _obj(data.get("message"), "$.message")
    tc = _str(m, "transmitting_country", "$.message", required=True)
    rc = _str(m, "receiving_country", "$.message", required=True)
    rp = _date(m, "reporting_period", "$.message")
    mti = _str(m, "message_type_indic", "$.message") or "CARF701"
    default_indic = "OECD11" if m.get("test") is True else "OECD1"
    ts_text = _str(m, "timestamp", "$.message")
    ts: datetime | str
    if not ts_text:
        ts = now or datetime.now()
    elif is_xsd_datetime(ts_text):
        # Kept as written: fraction digits and the UTC offset ("Z", "+05:00") stay
        # exactly as in the input, so to-json -> build reproduces the Timestamp.
        ts = ts_text
    else:
        try:
            # Other ISO forms Python accepts (e.g. a space instead of "T"); the
            # builder writes them as yyyy-MM-DDThh:mm:ss[.nnn] plus any UTC offset.
            # Python 3.10's fromisoformat does not accept a trailing "Z" (UTC).
            ts = datetime.fromisoformat(
                ts_text[:-1] + "+00:00" if ts_text.endswith("Z") else ts_text
            )
        except ValueError:
            raise InputError(
                f"$.message.timestamp: '{ts_text}' is not an ISO date-time "
                "(expected yyyy-MM-DDThh:mm:ss[.fff][Z|+hh:mm|-hh:mm])"
            ) from None
    spec = MessageSpec(
        transmitting_country=tc,
        receiving_country=rc,
        message_ref_id=_str(m, "message_ref_id", "$.message")
        or new_message_ref_id(tc, rp.year, rc),
        message_type_indic=mti,
        reporting_period=rp,
        timestamp=ts,
        sending_entity_in=_str(m, "sending_entity_in", "$.message"),
        warning=_str(m, "warning", "$.message"),
        contact=_str(m, "contact", "$.message"),
    )

    def docspec(d: dict, path: str) -> DocSpec:
        return DocSpec(
            _str(d, "doc_type_indic", path) or default_indic,
            _str(d, "doc_ref_id", path) or new_doc_ref_id(tc, rp.year),
            _str(d, "corr_doc_ref_id", path),
        )

    by_ref: dict[str, CryptoUser] = {}
    explicit: set[str] = set()
    if data.get("bodies") is not None:
        if data.get("rcasp") is not None or data.get("users") is not None:
            raise InputError("$: use either 'bodies' or 'rcasp'/'users', not both")
        bodies = [
            _body(_obj(bv, where), where, docspec, by_ref, explicit)
            for bv, where in _array(data, "bodies", "$")
        ]
    elif data.get("rcasp") is None:  # international nil report (CARF703) without CARFBody
        if data.get("users"):
            raise InputError("$.users: users need an 'rcasp'")
        bodies = []
    else:
        bodies = [_body(data, "$", docspec, by_ref, explicit)]
    if transactions_csv:
        for k, row in enumerate(read_transactions_csv(transactions_csv), start=2):
            user = by_ref.get(row["user_ref"])
            if user is None:
                raise InputError(f"{transactions_csv}:{k}: unknown user_ref '{row['user_ref']}'")
            user.transactions.append(_transaction(row, f"{transactions_csv}:{k}"))
    version: str | None = "1.5"
    if "version" in m:  # null = no version attribute on CARF_OECD
        version = m["version"]
        if version is not None and not isinstance(version, str):
            raise InputError(f"$.message.version: expected a string or null, got {_type(version)}")
    return CARFMessage(spec, bodies, version=version)


def _body(
    data: dict,
    path: str,
    docspec: Callable[[dict, str], DocSpec],
    by_ref: dict[str, CryptoUser],
    explicit: set[str],
) -> CARFBody:
    """One CARFBody: ``rcasp`` + ``users`` of ``data`` (top level or a ``bodies[]`` item)."""
    where_r = "$.rcasp" if path == "$" else f"{path}.rcasp"
    r = _obj(data.get("rcasp"), where_r)
    on = r.get("other_nexus")
    if on is not None:
        on = _obj(on, f"{where_r}.other_nexus")
        on = (
            _str(on, "nexus", f"{where_r}.other_nexus", required=True),
            _str(on, "res_country_code", f"{where_r}.other_nexus", required=True),
        )
    rcasp = RCASP(
        party=_party(r, where_r),
        doc_spec=docspec(r, where_r),
        nexus=_str(r, "nexus", where_r),
        other_nexus=on,
    )
    users: list[CryptoUser] = []
    for i, (uv, where) in enumerate(_array(data, "users", path)):
        u = _obj(uv, where)
        cps = []
        for cv, cpath in _array(u, "controlling_persons", where):
            cp = _obj(cv, cpath)
            types = _strs(cp, "types", "type", cpath)
            cps.append(
                ControllingPerson(_person(cp.get("individual"), f"{cpath}.individual"), types)
            )
        user = CryptoUser(
            party=_party(u, where),
            doc_spec=docspec(u, where),
            transactions=[_transaction(t, p) for t, p in _array(u, "transactions", where)],
            controlling_persons=cps,
        )
        users.append(user)
        ref = u.get("ref")
        if ref is None:
            # Top-level users without ref: the array index. An explicit ref of another
            # user with the same text takes precedence (documented in input-format.md).
            if path == "$":
                by_ref.setdefault(str(i), user)
            continue
        if isinstance(ref, (dict, list, bool)):
            raise InputError(f"{where}.ref: expected a string, got {_type(ref)}")
        if str(ref) in explicit:
            raise InputError(f"{where}.ref: duplicate ref '{ref}'")
        explicit.add(str(ref))
        by_ref[str(ref)] = user
    return CARFBody(rcasp, users)


def load_input(path: str | Path, *, transactions_csv: str | Path | None = None) -> CARFMessage:
    """Load the JSON input file. Raises InputError (bad content) or OSError (file access).

    The file must be UTF-8 (RFC 8259, section 8.1); a byte order mark and UTF-16/32
    with a BOM (as written by Windows PowerShell 5 ``>``) are accepted too.
    """
    raw = Path(path).read_bytes()
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise InputError(f"{path}: invalid JSON: {exc}") from None
    except UnicodeDecodeError as exc:
        raise InputError(
            f"{path}: byte 0x{exc.object[exc.start]:02X} at offset {exc.start} is not "
            f"{exc.encoding.upper()}; save the file as UTF-8 (RFC 8259, section 8.1)"
        ) from None
    except RecursionError:
        raise InputError(f"{path}: invalid JSON: arrays/objects nested too deeply") from None
    except ValueError as exc:  # e.g. an integer literal longer than Python's digit limit
        raise InputError(f"{path}: invalid JSON: {exc}") from None
    return message_from_dict(data, transactions_csv=transactions_csv)
