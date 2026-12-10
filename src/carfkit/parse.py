"""Parse CARF XML v1.5 into :mod:`carfkit.models` objects (the inverse of the builder).

``parse_xml`` maps every element and attribute of ``CARFXML_v1.5.xsd`` that the models
represent. Content the models do not carry is reported, never silently lost: each
dropped element or attribute is added to the ``notes`` list (XPath + reason). The
only such content in a schema-valid file is ``Nationality`` and ``CorrMessageRefId``,
which the user guide says are not to be provided under CARF (rules PTY-005, DOC-006),
and a ``RelevantTransactions`` element without any transaction category. In
schema-invalid input, extra copies of a maxOccurs=1 element and the second branch of
an Individual/Entity choice are dropped with a note, and so are attributes the
XSD does not declare on an element, elements in the wrong namespace (only the
``DocSpec`` children are in the ``stf`` namespace) and child elements inside a
text-only element (their text is not part of the value). A missing ``currCode``,
entity references (``&name;``, not expanded) and numbers or dates outside the
``xsd:decimal`` / ``xsd:integer`` / ``xsd:date`` lexical forms (``1.5E2``)
raise :class:`ParseError`. Processing instructions are ignored; the text around
them is kept (``Ber<?pi?>lin`` reads as ``Berlin``).

Values are kept as written where the models allow it (``Timestamp`` stays a string,
amounts and units are :class:`~decimal.Decimal`). Re-serialising with
:func:`carfkit.to_xml` gives the same message, except that amounts are written with
two decimals and several ``RelevantTransactions`` elements of the same crypto-asset
and category are merged into one (both allowed by the XSD and the user guide).
"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

from lxml import etree

from .models import (
    CATEGORIES,
    MAX_INTEGER_DIGITS,
    NS_CARF,
    NS_STF,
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
)
from .rules import xpath_of

C = f"{{{NS_CARF}}}"
S = f"{{{NS_STF}}}"
XSI = "{http://www.w3.org/2001/XMLSchema-instance}"

#: Elements the user guide says are not to be provided; dropped with a note.
_NOT_PROVIDED = {
    C + "Nationality": "not to be provided under CARF (rule PTY-005)",
    S + "CorrMessageRefId": "not to be used in CARF (rule DOC-006)",
}


#: Elements of the ``stf`` namespace (``oecdcarftypes_v5.0.xsd``, ``DocSpec_Type``);
#: every other element is in the CARF namespace.
_STF_NAMES = frozenset({"DocTypeIndic", "DocRefId", "CorrDocRefId", "CorrMessageRefId"})

#: Attributes declared on text-only elements in ``CARFXML_v1.5.xsd`` (by local name;
#: ``Name`` here is the organisation name, a person ``Name`` is not text-only).
_LEAF_ATTRS: dict[str, tuple[str, ...]] = {
    "TIN": ("issuedBy", "unknown"),
    "IN": ("issuedBy", "INType"),
    "IIN": ("issuedBy",),
    "FirstName": ("xnlNameType",),
    "MiddleName": ("xnlNameType",),
    "NamePrefix": ("xnlNameType",),
    "LastName": ("xnlNameType",),
    "Name": ("nameType",),
    "Amount": ("currCode",),
}

# Lexical spaces (XML Schema 1.1 Part 2, 3.3.3 decimal, 3.4.13 integer, 3.3.9 date);
# Python's Decimal()/int()/date.fromisoformat() also accept exponents, "_" and other
# forms the schema rejects. Leading/trailing whitespace is collapsed before matching.
_DECIMAL = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)")
_INTEGER = re.compile(r"[+-]?[0-9]+")
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


class ParseError(ValueError):
    """The XML cannot be mapped to the models; the message starts with the XPath."""


class _Parser:
    def __init__(self, notes: list[str]) -> None:
        self.notes = notes
        self._cache: dict = {}

    # -- helpers -----------------------------------------------------------------
    def where(self, el: etree._Element) -> str:
        return xpath_of(el, self._cache)

    def children(
        self, el: etree._Element, known: tuple[str, ...], attrs: tuple[str, ...] = ()
    ) -> dict[str, list[etree._Element]]:
        """Child elements by local name; unknown children/attributes go to ``notes``."""
        out: dict[str, list[etree._Element]] = {k: [] for k in known}
        for child in el.iterchildren(etree.Element):
            q = etree.QName(child)
            expected = NS_STF if q.localname in _STF_NAMES else NS_CARF
            if q.namespace == expected and q.localname in out:
                out[q.localname].append(child)
            elif q.localname in out and q.namespace != expected:
                self.notes.append(
                    f"{self.where(child)}: dropped element {q.localname}: in namespace "
                    f"{q.namespace or '(none)'}, expected {expected}"
                )
            else:
                reason = _NOT_PROVIDED.get(child.tag, "not part of the carfkit model")
                self.notes.append(f"{self.where(child)}: dropped element {q.localname}: {reason}")
        self.check_attrs(el, attrs)
        return out

    def check_attrs(self, el: etree._Element, attrs: tuple[str, ...]) -> None:
        """Note attributes the XSD does not declare on ``el`` (``xsi:*`` is allowed)."""
        for name in el.attrib:
            if name not in attrs and not name.startswith(XSI):
                self.notes.append(f"{self.where(el)}: dropped attribute {name}")

    def first(self, kids: dict, name: str) -> etree._Element | None:
        """The only allowed ``name`` child (maxOccurs=1); extra copies go to ``notes``."""
        found = kids[name]
        for extra in found[1:]:
            self.notes.append(
                f"{self.where(extra)}: dropped element {name}: only one is allowed "
                "(maxOccurs=1), the first is kept"
            )
        return found[0] if found else None

    def one(self, kids: dict, name: str, parent: etree._Element) -> etree._Element:
        found = self.first(kids, name)
        if found is None:
            raise ParseError(f"{self.where(parent)}: missing {name}")
        return found

    def text(self, el: etree._Element) -> str:
        """The text of a text-only element, with undeclared attributes and children noted.

        Text after a processing instruction (or comment) is part of the value; a child
        element is not allowed in a simple-typed element and is dropped with a note,
        the text around it is kept.
        """
        self.check_attrs(el, _LEAF_ATTRS.get(etree.QName(el).localname, ()))
        parts = [el.text or ""]
        for child in el:
            if isinstance(child.tag, str):
                self.notes.append(
                    f"{self.where(child)}: dropped element {etree.QName(child).localname}: "
                    f"{etree.QName(el).localname} has text content only"
                )
            parts.append(child.tail or "")
        return "".join(parts)

    def opt_text(self, kids: dict, name: str) -> str | None:
        el = self.first(kids, name)
        return None if el is None else self.text(el)

    def req_text(self, kids: dict, name: str, parent: etree._Element) -> str:
        return self.text(self.one(kids, name, parent))

    def date(self, el: etree._Element) -> date:
        raw = self.text(el).strip()
        try:
            if not _DATE.fullmatch(raw):
                raise ValueError(raw)
            return date.fromisoformat(raw)
        except ValueError:
            raise ParseError(f"{self.where(el)}: '{raw}' is not a date (YYYY-MM-DD)") from None

    def decimal(self, el: etree._Element) -> Decimal:
        raw = self.text(el).strip()
        if not _DECIMAL.fullmatch(raw):
            raise ParseError(
                f"{self.where(el)}: '{raw}' is not an xsd:decimal number "
                "(digits with an optional sign and '.', no exponent)"
            )
        try:
            value = Decimal(raw)
        except InvalidOperation:  # pragma: no cover - excluded by the pattern
            raise ParseError(f"{self.where(el)}: '{raw}' is not a decimal number") from None
        if value and value.adjusted() >= MAX_INTEGER_DIGITS:
            raise ParseError(
                f"{self.where(el)}: number has more than {MAX_INTEGER_DIGITS} integer digits "
                "(carfkit limit)"
            )
        return value

    def integer(self, el: etree._Element) -> int:
        raw = self.text(el).strip()
        if not _INTEGER.fullmatch(raw):
            raise ParseError(f"{self.where(el)}: '{raw}' is not an integer")
        return int(raw)

    # -- parties -----------------------------------------------------------------
    def tins(self, els: list[etree._Element]) -> list[TIN]:
        out = []
        for el in els:
            value = self.text(el)
            unknown = el.get("unknown")
            if unknown is not None and unknown.strip() not in ("true", "false", "1", "0"):
                raise ParseError(f"{self.where(el)}: unknown='{unknown}' is not a boolean")
            out.append(
                TIN(
                    value,
                    el.get("issuedBy"),
                    None if unknown is None else unknown.strip() in ("true", "1"),
                )
            )
        return out

    def idents(self, els: list[etree._Element], with_type: bool) -> list[IdentificationNumber]:
        out = []
        for el in els:
            out.append(
                IdentificationNumber(
                    self.text(el), el.get("issuedBy"), el.get("INType") if with_type else None
                )
            )
        return out

    def address(self, el: etree._Element) -> Address:
        k = self.children(
            el, ("CountryCode", "AddressFix", "AdditionalAddressInfo"), ("legalAddressType",)
        )
        fix_el = self.one(k, "AddressFix", el)
        f = self.children(
            fix_el,
            (
                "Street",
                "BuildingIdentifier",
                "SuiteIdentifier",
                "FloorIdentifier",
                "DistrictName",
                "POB",
                "PostCode",
                "City",
                "CountrySubentity",
            ),
        )
        return Address(
            country_code=self.req_text(k, "CountryCode", el),
            city=self.req_text(f, "City", fix_el),
            street=self.opt_text(f, "Street"),
            building_identifier=self.opt_text(f, "BuildingIdentifier"),
            suite_identifier=self.opt_text(f, "SuiteIdentifier"),
            floor_identifier=self.opt_text(f, "FloorIdentifier"),
            district_name=self.opt_text(f, "DistrictName"),
            pob=self.opt_text(f, "POB"),
            post_code=self.opt_text(f, "PostCode"),
            country_subentity=self.opt_text(f, "CountrySubentity"),
            additional_address_info=self.opt_text(k, "AdditionalAddressInfo"),
            legal_address_type=el.get("legalAddressType"),
        )

    def person_name(self, el: etree._Element) -> PersonName:
        k = self.children(
            el,
            (
                "PrecedingTitle",
                "Title",
                "FirstName",
                "MiddleName",
                "NamePrefix",
                "LastName",
                "GenerationIdentifier",
                "Suffix",
                "GeneralSuffix",
            ),
            ("nameType",),
        )
        first = self.one(k, "FirstName", el)
        last = self.one(k, "LastName", el)
        prefix = self.first(k, "NamePrefix")
        middle_types = [m.get("xnlNameType") for m in k["MiddleName"]]
        return PersonName(
            first_name=self.text(first),
            last_name=self.text(last),
            middle_names=[self.text(m) for m in k["MiddleName"]],
            preceding_title=self.opt_text(k, "PrecedingTitle"),
            titles=[self.text(t) for t in k["Title"]],
            name_prefix=self.text(prefix) if prefix is not None else None,
            generation_identifiers=[self.text(g) for g in k["GenerationIdentifier"]],
            suffixes=[self.text(s) for s in k["Suffix"]],
            general_suffix=self.opt_text(k, "GeneralSuffix"),
            name_type=el.get("nameType"),
            first_name_type=first.get("xnlNameType"),
            last_name_type=last.get("xnlNameType"),
            name_prefix_type=prefix.get("xnlNameType") if prefix is not None else None,
            middle_name_types=middle_types if any(t is not None for t in middle_types) else [],
        )

    def person(self, el: etree._Element) -> Person:
        k = self.children(el, ("ResCountryCode", "TIN", "IIN", "Name", "Address", "BirthInfo"))
        bi = self.one(k, "BirthInfo", el)
        b = self.children(bi, ("BirthDate", "BirthPlace"))
        place = None
        bp_el = self.first(b, "BirthPlace")
        if bp_el is not None:
            bp = self.children(bp_el, ("City", "CitySubentity", "CountryInfo"))
            ci_el = self.first(bp, "CountryInfo")
            ci = (
                self.children(ci_el, ("CountryCode", "FormerCountryName"))
                if ci_el is not None
                else {"CountryCode": [], "FormerCountryName": []}
            )
            place = BirthPlace(
                city=self.req_text(bp, "City", bp_el),
                country_code=self.opt_text(ci, "CountryCode"),
                former_country_name=self.opt_text(ci, "FormerCountryName"),
                city_subentity=self.opt_text(bp, "CitySubentity"),
            )
        return Person(
            res_country_codes=[self.text(e) for e in k["ResCountryCode"]],
            tins=self.tins(k["TIN"]),
            names=[self.person_name(n) for n in k["Name"]],
            addresses=[self.address(a) for a in k["Address"]],
            birth_date=self.date(self.one(b, "BirthDate", bi)),
            birth_place=place,
            iins=self.idents(k["IIN"], with_type=False),
        )

    def organisation(self, el: etree._Element) -> Organisation:
        k = self.children(el, ("ResCountryCode", "TIN", "IN", "IIN", "Name", "Address"))
        names: list[str | OrganisationName] = []
        for n in k["Name"]:
            nt = n.get("nameType")
            names.append(OrganisationName(self.text(n), nt) if nt else self.text(n))
        return Organisation(
            res_country_codes=[self.text(e) for e in k["ResCountryCode"]],
            tins=self.tins(k["TIN"]),
            names=names,
            addresses=[self.address(a) for a in k["Address"]],
            ins=self.idents(k["IN"], with_type=True),
            iins=self.idents(k["IIN"], with_type=False),
        )

    def party(self, el: etree._Element) -> Party:
        k = self.children(el, ("Individual", "Entity"))
        if k["Individual"] and k["Entity"]:
            # xsd:choice: exactly one of them. Keep the first in document order.
            keep, drop = (
                ("Individual", "Entity")
                if el.index(k["Individual"][0]) < el.index(k["Entity"][0])
                else ("Entity", "Individual")
            )
            for d in k[drop]:
                self.notes.append(
                    f"{self.where(d)}: dropped element {drop}: {etree.QName(el).localname} "
                    f"allows either Individual or Entity, the first ({keep}) is kept"
                )
            k[drop] = []
        if k["Individual"]:
            return self.person(self.one(k, "Individual", el))
        if k["Entity"]:
            return self.organisation(self.one(k, "Entity", el))
        raise ParseError(f"{self.where(el)}: needs Individual or Entity")

    # -- records -----------------------------------------------------------------
    def docspec(self, el: etree._Element) -> DocSpec:
        k = self.children(el, ("DocTypeIndic", "DocRefId", "CorrDocRefId"))
        return DocSpec(
            self.req_text(k, "DocTypeIndic", el),
            self.req_text(k, "DocRefId", el),
            self.opt_text(k, "CorrDocRefId"),
        )

    def rcasp(self, el: etree._Element) -> RCASP:
        k = self.children(el, ("RCASP_ID", "Nexus", "OtherNexus", "DocSpec"))
        other = None
        on = self.first(k, "OtherNexus")
        if on is not None:
            self.children(on, (), ("Nexus", "ResCountryCode"))
            if on.get("Nexus") is None or on.get("ResCountryCode") is None:
                raise ParseError(f"{self.where(on)}: needs Nexus and ResCountryCode attributes")
            other = (on.get("Nexus"), on.get("ResCountryCode"))
        return RCASP(
            party=self.party(self.one(k, "RCASP_ID", el)),
            doc_spec=self.docspec(self.one(k, "DocSpec", el)),
            nexus=self.opt_text(k, "Nexus"),
            other_nexus=other,
        )

    def transaction(self, asset: str, el: etree._Element) -> Transaction:
        k = self.children(
            el,
            (
                "ExchangeType",
                "TransferType",
                "NumberofTransactions",
                "Amount",
                "NumberofUnits",
                "AltValuation",
            ),
        )
        amount = self.one(k, "Amount", el)
        currency = amount.get("currCode")
        if currency is None:
            raise ParseError(f"{self.where(amount)}: missing currCode attribute")
        count = self.first(k, "NumberofTransactions")
        return Transaction(
            crypto_asset=asset,
            category=etree.QName(el).localname,  # type: ignore[arg-type]
            amount=self.decimal(amount),
            currency=currency,
            units=self.decimal(self.one(k, "NumberofUnits", el)),
            number_of_transactions=self.integer(count) if count is not None else None,
            exchange_type=self.opt_text(k, "ExchangeType"),
            transfer_type=self.opt_text(k, "TransferType"),
            alt_valuation=self.opt_text(k, "AltValuation"),
        )

    def user(self, el: etree._Element) -> CryptoUser:
        k = self.children(el, ("UserID", "ControllingPerson", "RelevantTransactions", "DocSpec"))
        cps = []
        for cp in k["ControllingPerson"]:
            c = self.children(cp, ("Individual", "CtrlgPersonType"))
            cps.append(
                ControllingPerson(
                    self.person(self.one(c, "Individual", cp)),
                    [self.text(t) for t in c["CtrlgPersonType"]],
                )
            )
        txs = []
        for rt in k["RelevantTransactions"]:
            r = self.children(rt, ("CryptoAsset", *CATEGORIES))
            asset = self.req_text(r, "CryptoAsset", rt)
            items = [t for cat in CATEGORIES for t in r[cat]]
            if not items:
                self.notes.append(
                    f"{self.where(rt)}: dropped RelevantTransactions for '{asset}' "
                    "without a transaction category"
                )
            # keep document order across categories
            items.sort(key=lambda e: rt.index(e))
            txs.extend(self.transaction(asset, t) for t in items)
        return CryptoUser(
            party=self.party(self.one(k, "UserID", el)),
            doc_spec=self.docspec(self.one(k, "DocSpec", el)),
            transactions=txs,
            controlling_persons=cps,
        )

    def message(self, root: etree._Element) -> CARFMessage:
        if root.tag != C + "CARF_OECD":
            raise ParseError(
                f"/{etree.QName(root).localname}: root element is not CARF_OECD in the "
                f"namespace {NS_CARF}"
            )
        k = self.children(root, ("MessageSpec", "CARFBody"), ("version",))
        ms_el = self.one(k, "MessageSpec", root)
        m = self.children(
            ms_el,
            (
                "SendingEntityIN",
                "TransmittingCountry",
                "ReceivingCountry",
                "MessageType",
                "Warning",
                "Contact",
                "MessageRefId",
                "MessageTypeIndic",
                "ReportingPeriod",
                "Timestamp",
            ),
        )
        spec = MessageSpec(
            transmitting_country=self.req_text(m, "TransmittingCountry", ms_el),
            receiving_country=self.req_text(m, "ReceivingCountry", ms_el),
            message_ref_id=self.req_text(m, "MessageRefId", ms_el),
            message_type_indic=self.req_text(m, "MessageTypeIndic", ms_el),
            reporting_period=self.date(self.one(m, "ReportingPeriod", ms_el)),
            timestamp=self.req_text(m, "Timestamp", ms_el).strip(),
            sending_entity_in=self.opt_text(m, "SendingEntityIN"),
            warning=self.opt_text(m, "Warning"),
            contact=self.opt_text(m, "Contact"),
            message_type=self.opt_text(m, "MessageType") or "CARF",
        )
        bodies = []
        for body in k["CARFBody"]:
            b = self.children(body, ("RCASP", "CryptoUsers"))
            bodies.append(
                CARFBody(
                    self.rcasp(self.one(b, "RCASP", body)),
                    [self.user(u) for u in b["CryptoUsers"]],
                )
            )
        return CARFMessage(spec, bodies, version=root.get("version"))


def from_element(root: etree._Element, notes: list[str] | None = None) -> CARFMessage:
    """Map a parsed ``CARF_OECD`` element to a :class:`CARFMessage`.

    Dropped content is appended to ``notes`` (if given). Raises :class:`ParseError`
    when a required element is missing or a value cannot be converted.
    """
    reject_entity_references(root)
    return _Parser(notes if notes is not None else []).message(root)


def reject_entity_references(root: etree._Element) -> None:
    """Raise :class:`ParseError` for an entity reference (``&name;`` from a DTD).

    carfkit parses with ``resolve_entities=False`` (no DTD expansion), so the
    referenced text would otherwise be missing from the element value.
    """
    for ent in root.iter(etree.Entity):
        parent = ent.getparent()
        where = xpath_of(parent) if parent is not None else "/"
        raise ParseError(
            f"{where}: entity reference {ent.text} is not supported (carfkit does not "
            "expand DTD entities); write the text itself"
        )


def parse_xml(source: str | Path | bytes, notes: list[str] | None = None) -> CARFMessage:
    """Parse a CARF XML file (path) or document (bytes) into a :class:`CARFMessage`.

    Raises ``lxml.etree.XMLSyntaxError`` for malformed XML, :class:`ParseError` for
    XML that does not map onto the models, and ``OSError`` for file access errors.
    """
    parser = etree.XMLParser(resolve_entities=False, no_network=True, remove_comments=True)
    if isinstance(source, bytes):
        root = etree.fromstring(source, parser)
    else:
        root = etree.parse(str(source), parser).getroot()
    return from_element(root, notes)
