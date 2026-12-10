"""Serialise :mod:`carfkit.models` objects to CARF XML v1.5."""

from __future__ import annotations

from datetime import date, datetime
from decimal import ROUND_HALF_UP, Context, Decimal

from lxml import etree

from .models import (
    NS_CARF,
    NS_STF,
    Address,
    CARFBody,
    CARFMessage,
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
)

NSMAP = {None: NS_CARF, "stf": NS_STF}
TWO_DP = Decimal("0.01")
SIX_DP = Decimal("0.000001")


def _c(parent: etree._Element, tag: str, text: str | None = None, **attrs: str) -> etree._Element:
    el = etree.SubElement(parent, f"{{{NS_CARF}}}{tag}", {k: v for k, v in attrs.items() if v})
    if text is not None:
        el.text = text
    return el


def _opt(parent: etree._Element, tag: str, text: str | None) -> None:
    if text:
        _c(parent, tag, text)


def _precision(d: Decimal, places: int) -> Context:
    """A context precise enough to quantize ``d`` to ``places`` fraction digits.

    The default context (28 digits) raises InvalidOperation for larger amounts,
    and the schema's xsd:decimal amounts have no digit limit.
    """
    return Context(prec=max(28, d.adjusted() + places + 2))


def format_amount(value: Decimal | float | int | str) -> str:
    """Amounts carry exactly two fractional digits (user guide, Amount). Rounds half-up."""
    d = Decimal(str(value))
    return str(d.quantize(TWO_DP, rounding=ROUND_HALF_UP, context=_precision(d, 2)))


def format_units(value: Decimal | float | int | str) -> str:
    """Units are reported up to the sixth decimal place (user guide, NumberofUnits)."""
    d = Decimal(str(value))
    exponent = d.as_tuple().exponent
    if isinstance(exponent, int) and exponent < -6:
        d = d.quantize(SIX_DP, rounding=ROUND_HALF_UP, context=_precision(d, 6))
    return format(d, "f")


def _bool(value: bool) -> str:
    return "true" if value else "false"


def _tin(parent: etree._Element, tins: list) -> None:
    for tin in tins:
        attrs = {"issuedBy": tin.issued_by or ""}
        if tin.unknown is not None:
            attrs["unknown"] = _bool(tin.unknown)
        _c(parent, "TIN", tin.value, **attrs)


def _ins(parent: etree._Element, tag: str, ins: list[IdentificationNumber]) -> None:
    for item in ins:
        attrs = {"issuedBy": item.issued_by or ""}
        if tag == "IN":
            attrs["INType"] = item.in_type or ""
        _c(parent, tag, item.value, **attrs)


def _address(parent: etree._Element, addr: Address) -> None:
    el = _c(parent, "Address", legalAddressType=addr.legal_address_type or "")
    _c(el, "CountryCode", addr.country_code)
    fix = _c(el, "AddressFix")
    for tag, value in (
        ("Street", addr.street),
        ("BuildingIdentifier", addr.building_identifier),
        ("SuiteIdentifier", addr.suite_identifier),
        ("FloorIdentifier", addr.floor_identifier),
        ("DistrictName", addr.district_name),
        ("POB", addr.pob),
        ("PostCode", addr.post_code),
    ):
        _opt(fix, tag, value)
    _c(fix, "City", addr.city)
    _opt(fix, "CountrySubentity", addr.country_subentity)
    _opt(el, "AdditionalAddressInfo", addr.additional_address_info)


def _name(parent: etree._Element, name: PersonName) -> None:
    el = _c(parent, "Name", nameType=name.name_type or "")
    _opt(el, "PrecedingTitle", name.preceding_title)
    for t in name.titles:
        _c(el, "Title", t)
    _c(el, "FirstName", name.first_name, xnlNameType=name.first_name_type or "")
    types = name.middle_name_types
    for i, m in enumerate(name.middle_names):
        _c(el, "MiddleName", m, xnlNameType=(types[i] if i < len(types) else None) or "")
    if name.name_prefix:
        _c(el, "NamePrefix", name.name_prefix, xnlNameType=name.name_prefix_type or "")
    _c(el, "LastName", name.last_name, xnlNameType=name.last_name_type or "")
    for g in name.generation_identifiers:
        _c(el, "GenerationIdentifier", g)
    for s in name.suffixes:
        _c(el, "Suffix", s)
    _opt(el, "GeneralSuffix", name.general_suffix)


def _person(parent: etree._Element, tag: str, p: Person) -> None:
    el = _c(parent, tag)
    for cc in p.res_country_codes:
        _c(el, "ResCountryCode", cc)
    _tin(el, p.tins)
    _ins(el, "IIN", p.iins)
    for n in p.names:
        _name(el, n)
    for a in p.addresses:
        _address(el, a)
    bi = _c(el, "BirthInfo")
    _c(bi, "BirthDate", _date(p.birth_date))
    if p.birth_place:
        bp = _c(bi, "BirthPlace")
        _c(bp, "City", p.birth_place.city)
        _opt(bp, "CitySubentity", p.birth_place.city_subentity)
        ci = _c(bp, "CountryInfo")
        if p.birth_place.country_code:
            _c(ci, "CountryCode", p.birth_place.country_code)
        else:
            _c(ci, "FormerCountryName", p.birth_place.former_country_name or "")


def _organisation(parent: etree._Element, tag: str, o: Organisation) -> None:
    el = _c(parent, tag)
    for cc in o.res_country_codes:
        _c(el, "ResCountryCode", cc)
    _tin(el, o.tins)
    _ins(el, "IN", o.ins)
    _ins(el, "IIN", o.iins)
    for n in o.names:
        if isinstance(n, OrganisationName):
            _c(el, "Name", n.value, nameType=n.name_type or "")
        else:
            _c(el, "Name", n)
    for a in o.addresses:
        _address(el, a)


def _party(parent: etree._Element, party: Party) -> None:
    if isinstance(party, Person):
        _person(parent, "Individual", party)
    else:
        _organisation(parent, "Entity", party)


def _docspec(parent: etree._Element, ds: DocSpec) -> None:
    el = _c(parent, "DocSpec")
    etree.SubElement(el, f"{{{NS_STF}}}DocTypeIndic").text = ds.doc_type_indic
    etree.SubElement(el, f"{{{NS_STF}}}DocRefId").text = ds.doc_ref_id
    if ds.corr_doc_ref_id:
        etree.SubElement(el, f"{{{NS_STF}}}CorrDocRefId").text = ds.corr_doc_ref_id


def _transaction(parent: etree._Element, t: Transaction) -> None:
    el = _c(parent, t.category)
    if t.category in ("CryptoToCryptoIn", "CryptoToCryptoOut", "CryptoFiatIn", "CryptoFiatOut"):
        _opt(el, "ExchangeType", t.exchange_type)
    if t.category in ("CryptoTransferIn", "CryptoTransferOut"):
        _c(el, "TransferType", t.transfer_type or "")
    if t.category != "TransferWallet":
        _c(el, "NumberofTransactions", str(t.number_of_transactions or 0))
    _c(el, "Amount", format_amount(t.amount), currCode=t.currency)
    _c(el, "NumberofUnits", format_units(t.units))
    if t.category in ("CryptoTransferIn", "CryptoTransferOut", "TransferWallet"):
        _opt(el, "AltValuation", t.alt_valuation)


def group_transactions(txs: list[Transaction]) -> list[tuple[str, list[Transaction]]]:
    """Group by (crypto-asset, category), keeping first-seen order.

    In CARFXML_v1.5.xsd, RelevantTransactions holds one CryptoAsset followed by an
    ``xsd:choice`` of the categories, so one RelevantTransactions element can carry
    only one category (repeatable). Different categories of the same asset need
    separate RelevantTransactions elements.
    """
    groups: dict[tuple[str, str], list[Transaction]] = {}
    for t in txs:
        groups.setdefault((t.crypto_asset, t.category), []).append(t)
    return [(asset, items) for (asset, _cat), items in groups.items()]


def _user(parent: etree._Element, u: CryptoUser) -> None:
    el = _c(parent, "CryptoUsers")
    _party(_c(el, "UserID"), u.party)
    for cp in u.controlling_persons:
        cpe = _c(el, "ControllingPerson")
        _person(cpe, "Individual", cp.individual)
        for t in cp.types:
            _c(cpe, "CtrlgPersonType", t)
    for asset, items in group_transactions(u.transactions):
        rt = _c(el, "RelevantTransactions")
        _c(rt, "CryptoAsset", asset)
        for t in items:
            _transaction(rt, t)
    _docspec(el, u.doc_spec)


def _date(d: date | str) -> str:
    return d if isinstance(d, str) else d.isoformat()


def _message_spec(parent: etree._Element, ms: MessageSpec) -> None:
    el = _c(parent, "MessageSpec")
    _opt(el, "SendingEntityIN", ms.sending_entity_in)
    _c(el, "TransmittingCountry", ms.transmitting_country)
    _c(el, "ReceivingCountry", ms.receiving_country)
    _c(el, "MessageType", ms.message_type)
    _opt(el, "Warning", ms.warning)
    _opt(el, "Contact", ms.contact)
    _c(el, "MessageRefId", ms.message_ref_id)
    _c(el, "MessageTypeIndic", ms.message_type_indic)
    _c(el, "ReportingPeriod", _date(ms.reporting_period))
    ts = ms.timestamp
    _c(el, "Timestamp", ts if isinstance(ts, str) else _timestamp(ts))


def _timestamp(ts: datetime) -> str:
    # User guide format yyyy-MM-DD'T'hh:mm:ss[.nnn] (milliseconds on 3 digits). An
    # aware datetime keeps its UTC offset ("Z" or +hh:mm, both valid xsd:dateTime)
    # so the written instant is the same; a naive one is written without offset.
    base = ts.replace(tzinfo=None).strftime("%Y-%m-%dT%H:%M:%S")
    if ts.microsecond:
        base += f".{ts.microsecond // 1000:03d}"
    off = ts.utcoffset()
    if off is not None:
        if not off:
            return base + "Z"
        secs = int(off.total_seconds())
        sign = "+" if secs >= 0 else "-"
        hh, rest = divmod(abs(secs), 3600)
        base += f"{sign}{hh:02d}:{rest // 60:02d}"
    return base


def _body(parent: etree._Element, body: CARFBody) -> None:
    el = _c(parent, "CARFBody")
    r = body.rcasp
    rc = _c(el, "RCASP")
    _party(_c(rc, "RCASP_ID"), r.party)
    _opt(rc, "Nexus", r.nexus)
    if r.other_nexus:
        _c(rc, "OtherNexus", Nexus=r.other_nexus[0], ResCountryCode=r.other_nexus[1])
    _docspec(rc, r.doc_spec)
    for u in body.users:
        _user(el, u)


def to_element(msg: CARFMessage) -> etree._Element:
    root = etree.Element(f"{{{NS_CARF}}}CARF_OECD", nsmap=NSMAP)
    if msg.version:
        root.set("version", msg.version)
    _message_spec(root, msg.message_spec)
    for body in msg.bodies:
        _body(root, body)
    return root


def to_xml(msg: CARFMessage, *, pretty: bool = True) -> bytes:
    """Return the message as UTF-8 XML bytes with an XML declaration."""
    return etree.tostring(
        to_element(msg), xml_declaration=True, encoding="UTF-8", pretty_print=pretty
    )
