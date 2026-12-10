"""Business rules for CARF XML v1.5 that the XSD cannot express.

Sources (cited per rule in ``reference``):

* UG  = OECD, "Crypto-Asset Reporting Framework XML Schema: User Guide for Tax
  Administrations", July 2025 (schema v1.5). Sections: I Message Header, II
  Organisation Party Type, III Person Party Type, IV CARF Body, Corrections.
* SM  = OECD, "Crypto-Asset Reporting Framework Status Message XML Schema: User Guide
  for Tax Administrations", June 2025. Sections II (file errors 5xxxx) and III
  (record errors 6xxxx/8xxxx). ``oecd_code`` is the matching status-message code.

Rules marked ``lint`` are carfkit sanity checks that are not stated in the OECD texts;
they are warnings only.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING

from lxml import etree

from .models import NS_CARF, NS_STF

if TYPE_CHECKING:
    from .history import History

C = f"{{{NS_CARF}}}"
S = f"{{{NS_STF}}}"

NEW = {"OECD1", "OECD11"}
CORR = {"OECD2", "OECD12"}
DELETE = {"OECD3", "OECD13"}
RESEND = {"OECD0", "OECD10"}
TEST = {"OECD10", "OECD11", "OECD12", "OECD13"}


def base_indic(value: str) -> str:
    """Map test DocTypeIndic codes (OECD10-13) to their production equivalent."""
    return {"OECD10": "OECD0", "OECD11": "OECD1", "OECD12": "OECD2", "OECD13": "OECD3"}.get(
        value, value
    )


@dataclass(frozen=True)
class Rule:
    id: str
    title: str
    severity: str  # "error" | "warning"
    reference: str
    oecd_code: str | None = None
    scope: str = "all"  # "all" | "exchange" (CA-to-CA messages only)
    # Severity used in the domestic context (RCASP -> its tax administration) when it
    # differs; e.g. identifier composition rules are stated for CA-to-CA exchanges.
    domestic_severity: str | None = None
    needs_history: bool = False
    lint: bool = False


@dataclass
class Finding:
    rule_id: str
    severity: str
    message: str
    path: str | None = None
    line: int | None = None
    oecd_code: str | None = None
    reference: str | None = None

    def to_dict(self) -> dict:
        return {k: v for k, v in self.__dict__.items() if v is not None}


def _positions(parent: etree._Element) -> dict[etree._Element, tuple[int, int]]:
    totals = Counter(c.tag for c in parent)
    seen: Counter = Counter()
    out = {}
    for c in parent:
        seen[c.tag] += 1
        out[c] = (seen[c.tag], totals[c.tag])
    return out


def xpath_of(el: etree._Element, cache: dict | None = None) -> str:
    """Readable XPath using local names, with [n] only where siblings repeat.

    Pass the same ``cache`` dict for many elements of one document to keep this linear.
    """
    parts = []
    node: etree._Element | None = el
    while node is not None and isinstance(node.tag, str):
        name = etree.QName(node).localname
        parent = node.getparent()
        if parent is not None:
            if cache is None:
                pos, total = _positions(parent)[node]
            else:
                if parent not in cache:
                    cache[parent] = _positions(parent)
                pos, total = cache[parent][node]
            if total > 1:
                name += f"[{pos}]"
        parts.append(name)
        node = parent
    return "/" + "/".join(reversed(parts))


@dataclass
class Record:
    """A correctable element (RCASP or CryptoUsers) and its DocSpec."""

    kind: str  # "RCASP" | "CryptoUsers"
    element: etree._Element
    body_index: int
    doc_type_indic: str
    doc_ref_id: str
    corr_doc_ref_id: str | None
    docspec: etree._Element | None


@dataclass
class Context:
    root: etree._Element
    context: str = "domestic"  # "domestic" | "exchange"
    environment: str | None = None  # None | "production" | "test"
    history: History | None = None
    records: list[Record] = field(default_factory=list)

    def __post_init__(self) -> None:
        ms = self.root.find(C + "MessageSpec")
        self.ms = ms
        self.transmitting = _text(ms, "TransmittingCountry")
        self.receiving = _text(ms, "ReceivingCountry")
        self.message_ref_id = _text(ms, "MessageRefId")
        self.message_type_indic = _text(ms, "MessageTypeIndic")
        self.reporting_period_text = _text(ms, "ReportingPeriod")
        try:
            self.reporting_period: date | None = date.fromisoformat(self.reporting_period_text)
        except ValueError:
            self.reporting_period = None
        self.bodies = self.root.findall(C + "CARFBody")
        for i, body in enumerate(self.bodies):
            for kind in ("RCASP", "CryptoUsers"):
                for el in body.findall(C + kind):
                    ds = el.find(C + "DocSpec")
                    self.records.append(
                        Record(
                            kind=kind,
                            element=el,
                            body_index=i,
                            doc_type_indic=_text(ds, S + "DocTypeIndic", ns=False),
                            doc_ref_id=_text(ds, S + "DocRefId", ns=False),
                            corr_doc_ref_id=_text(ds, S + "CorrDocRefId", ns=False) or None,
                            docspec=ds,
                        )
                    )

    @property
    def year(self) -> str:
        return self.reporting_period_text[:4]


def _text(el: etree._Element | None, tag: str, *, ns: bool = True) -> str:
    if el is None:
        return ""
    found = el.find((C + tag) if ns else tag)
    return (found.text or "").strip() if found is not None else ""


Hit = tuple[etree._Element | None, str]
Check = Callable[[Context], Iterator[Hit]]
RULES: list[tuple[Rule, Check]] = []


def rule(**kwargs) -> Callable[[Check], Check]:
    def deco(fn: Check) -> Check:
        RULES.append((Rule(**kwargs), fn))
        return fn

    return deco


def _persons(ctx: Context) -> Iterator[tuple[str, etree._Element]]:
    """Yield (role, PersonParty element) for every individual in the message."""
    for body in ctx.bodies:
        ind = body.find(f"{C}RCASP/{C}RCASP_ID/{C}Individual")
        if ind is not None:
            yield "rcasp", ind
        for cu in body.findall(C + "CryptoUsers"):
            ind = cu.find(f"{C}UserID/{C}Individual")
            if ind is not None:
                yield "user", ind
            for cp in cu.findall(f"{C}ControllingPerson/{C}Individual"):
                yield "cp", cp


def _parties(ctx: Context) -> Iterator[etree._Element]:
    for body in ctx.bodies:
        for path in (f"{C}RCASP/{C}RCASP_ID/*", f"{C}CryptoUsers/{C}UserID/*"):
            yield from body.findall(path)
        yield from body.findall(f"{C}CryptoUsers/{C}ControllingPerson/{C}Individual")


# --------------------------------------------------------------------------- message


MSG_REF_RE = re.compile(r"^([A-Z]{2})(\d{4})([A-Z]{2})(.+)$")


@rule(
    id="MSG-001",
    title="MessageRefId must start with sending country, reporting year, receiving country",
    severity="error",
    domestic_severity="warning",
    oecd_code="50008",
    reference=(
        "UG I MessageRefID; UG Corrections 'Uniqueness of MessageRefID and DocRefID'; SM II.8"
    ),
)
def _msg_ref_format(ctx: Context) -> Iterator[Hit]:
    expected = f"{ctx.transmitting}{ctx.year}{ctx.receiving}"
    ref = ctx.message_ref_id
    if not ref.startswith(expected) or len(ref) <= len(expected):
        yield (
            ctx.ms.find(C + "MessageRefId") if ctx.ms is not None else None,
            f"MessageRefId '{ref}' should start with '{expected}' followed by a unique identifier",
        )


@rule(
    id="MSG-002",
    title="MessageRefId must not have been used by an earlier message",
    severity="error",
    oecd_code="50009",
    reference="UG Corrections 'Uniqueness of MessageRefID and DocRefID'; SM II.9",
    needs_history=True,
)
def _msg_ref_reused(ctx: Context) -> Iterator[Hit]:
    if ctx.history and ctx.message_ref_id in ctx.history.message_ref_ids:
        yield (
            ctx.ms.find(C + "MessageRefId"),
            f"MessageRefId '{ctx.message_ref_id}' was already used",
        )


@rule(
    id="MSG-003",
    title="CARFBody can be omitted only for nil reports (CARF703)",
    severity="error",
    oecd_code="80015",
    reference="UG I MessageTypeIndic; SM IIIb",
)
def _body_missing(ctx: Context) -> Iterator[Hit]:
    if not ctx.bodies and ctx.message_type_indic in ("CARF701", "CARF702"):
        yield ctx.root, f"MessageTypeIndic {ctx.message_type_indic} requires a CARFBody"


@rule(
    id="MSG-004",
    title="A nil report (CARF703) must not contain CryptoUsers",
    severity="error",
    reference="UG I MessageTypeIndic (CARF703 cases a and b)",
)
def _nil_with_users(ctx: Context) -> Iterator[Hit]:
    if ctx.message_type_indic == "CARF703":
        for r in ctx.records:
            if r.kind == "CryptoUsers":
                yield r.element, "CARF703 (no data to report) message contains CryptoUsers"


@rule(
    id="MSG-005",
    title="ReportingPeriod should be the last day of the reporting period (normally 31 December)",
    severity="warning",
    reference="UG I ReportingPeriod",
)
def _reporting_period(ctx: Context) -> Iterator[Hit]:
    rp = ctx.reporting_period
    if rp and (rp.month, rp.day) != (12, 31):
        yield (
            ctx.ms.find(C + "ReportingPeriod"),
            f"ReportingPeriod {rp.isoformat()} is not a 31 December date; "
            "check this is the last day of the reporting period",
        )


@rule(
    id="MSG-006",
    title="Test (OECD10-13) and production (OECD0-3) records must not be mixed; "
    "environment must match",
    severity="error",
    oecd_code="50010/50011",
    reference="UG Corrections DocTypeIndic; SM II.10, II.11",
)
def _test_mix(ctx: Context) -> Iterator[Hit]:
    test = [r for r in ctx.records if r.doc_type_indic in TEST]
    prod = [r for r in ctx.records if r.doc_type_indic and r.doc_type_indic not in TEST]
    if test and prod:
        yield test[0].docspec, "message mixes test (OECD10-13) and production DocTypeIndic values"
    elif test and ctx.environment == "production":
        yield test[0].docspec, "test data (OECD10-13) in a production submission (50010)"
    elif prod and ctx.environment == "test":
        yield prod[0].docspec, "production data (OECD0-3) in a test submission (50011)"


@rule(
    id="MSG-007",
    title="New-data messages (CARF701) need CryptoUsers unless the RCASP reports OtherNexus",
    severity="error",
    oecd_code="60011",
    reference="UG IV Crypto Users; SM IIIa",
)
def _new_without_users(ctx: Context) -> Iterator[Hit]:
    if ctx.message_type_indic != "CARF701":
        return
    for body in ctx.bodies:
        if body.find(C + "CryptoUsers") is None and body.find(f"{C}RCASP/{C}OtherNexus") is None:
            yield body, "CARF701 CARFBody has no CryptoUsers and the RCASP has no OtherNexus"


# --------------------------------------------------------------------------- DocSpec


@rule(
    id="DOC-001",
    title="DocRefId must be unique within the message",
    severity="error",
    oecd_code="80000",
    reference="UG Corrections DocRefID; SM IIIb",
)
def _docref_unique(ctx: Context) -> Iterator[Hit]:
    counts = Counter(r.doc_ref_id for r in ctx.records if r.doc_ref_id)
    seen: set[str] = set()
    for r in ctx.records:
        if counts[r.doc_ref_id] > 1 and r.doc_ref_id in seen:
            yield r.docspec, f"DocRefId '{r.doc_ref_id}' is used more than once in this message"
        seen.add(r.doc_ref_id)


@rule(
    id="DOC-002",
    title="DocRefId must not have been used in an earlier message",
    severity="error",
    oecd_code="80000",
    reference="UG Corrections 'Uniqueness of MessageRefID and DocRefID'; SM IIIb",
    needs_history=True,
)
def _docref_reused(ctx: Context) -> Iterator[Hit]:
    if not ctx.history:
        return
    for r in ctx.records:
        if base_indic(r.doc_type_indic) == "OECD0":
            continue  # a resend repeats the DocRefId of the record already sent
        if r.doc_ref_id in ctx.history.records:
            yield r.docspec, f"DocRefId '{r.doc_ref_id}' was already used in an earlier message"


@rule(
    id="DOC-003",
    title="DocRefId must start with sending country and reporting year, then a unique id",
    severity="error",
    domestic_severity="warning",
    oecd_code="80001",
    reference="UG Corrections 'Uniqueness of MessageRefID and DocRefID'; SM IIIb",
)
def _docref_format(ctx: Context) -> Iterator[Hit]:
    prefix = f"{ctx.transmitting}{ctx.year}"
    for r in ctx.records:
        if not r.doc_ref_id.startswith(prefix) or len(r.doc_ref_id) <= len(prefix):
            yield (
                r.docspec,
                f"DocRefId '{r.doc_ref_id}' should start with '{prefix}' followed by a unique id",
            )


@rule(
    id="DOC-004",
    title="New data (OECD1) must not carry a CorrDocRefId",
    severity="error",
    oecd_code="80004",
    reference="UG Corrections CorrDocRefID; SM IIIb",
)
def _corr_on_new(ctx: Context) -> Iterator[Hit]:
    for r in ctx.records:
        if r.doc_type_indic in NEW and r.corr_doc_ref_id:
            yield r.docspec, f"{r.doc_type_indic} record has CorrDocRefId '{r.corr_doc_ref_id}'"


@rule(
    id="DOC-005",
    title="Corrections (OECD2) and deletions (OECD3) must carry a CorrDocRefId",
    severity="error",
    oecd_code="80005",
    reference="UG Corrections CorrDocRefID; SM IIIb",
)
def _corr_missing(ctx: Context) -> Iterator[Hit]:
    for r in ctx.records:
        if r.doc_type_indic in CORR | DELETE and not r.corr_doc_ref_id:
            yield r.docspec, f"{r.doc_type_indic} record has no CorrDocRefId"


@rule(
    id="DOC-006",
    title="CorrMessageRefId is forbidden in DocSpec",
    severity="error",
    oecd_code="80006",
    reference="SM IIIb",
)
def _corr_msg_ref(ctx: Context) -> Iterator[Hit]:
    for r in ctx.records:
        if r.docspec is not None:
            el = r.docspec.find(S + "CorrMessageRefId")
            if el is not None:
                yield el, "CorrMessageRefId must not be used"


@rule(
    id="DOC-007",
    title="The resend option (OECD0) may only be used for the RCASP element",
    severity="error",
    oecd_code="80008",
    reference="UG Corrections DocTypeIndic; SM IIIb",
)
def _resend_users(ctx: Context) -> Iterator[Hit]:
    for r in ctx.records:
        if r.kind == "CryptoUsers" and r.doc_type_indic in RESEND:
            yield r.docspec, f"CryptoUsers record uses resend DocTypeIndic {r.doc_type_indic}"


@rule(
    id="DOC-008",
    title="DocTypeIndic must fit MessageTypeIndic; new and corrected records must not be mixed",
    severity="error",
    oecd_code="80010",
    reference="UG I MessageTypeIndic; UG Corrections DocTypeIndic; SM IIIb",
)
def _indic_consistency(ctx: Context) -> Iterator[Hit]:
    mti = ctx.message_type_indic
    kinds = {base_indic(r.doc_type_indic) for r in ctx.records}
    if "OECD1" in kinds and kinds & {"OECD2", "OECD3"}:
        yield ctx.root, "message mixes new records (OECD1) with corrections/deletions (OECD2/3)"
        return
    for r in ctx.records:
        b = base_indic(r.doc_type_indic)
        if mti == "CARF701" and b in ("OECD2", "OECD3"):
            yield r.docspec, f"CARF701 (new information) message contains {r.doc_type_indic}"
        elif mti == "CARF702" and b == "OECD1":
            yield r.docspec, f"CARF702 (corrections) message contains new data {r.doc_type_indic}"
        elif mti == "CARF703" and b in ("OECD2", "OECD3"):
            yield r.docspec, f"CARF703 (nil report) message contains {r.doc_type_indic}"


# Permitted (RCASP, CryptoUsers) DocTypeIndic combinations in a correction message
# (UG Corrections, table "Combinations of DocTypeIndic for the correctable elements").
# None = CARFBody without CryptoUsers.
ALLOWED_CORRECTION_COMBOS = {
    ("OECD2", None),
    ("OECD2", "OECD2"),
    ("OECD2", "OECD3"),
    ("OECD3", None),
    ("OECD3", "OECD3"),
    ("OECD0", "OECD2"),
    ("OECD0", "OECD3"),
}


@rule(
    id="DOC-009",
    title="RCASP/CryptoUsers DocTypeIndic combination not permitted in a correction message",
    severity="error",
    reference="UG Corrections, table 'Combinations of DocTypeIndic for the correctable elements'",
)
def _correction_combo(ctx: Context) -> Iterator[Hit]:
    if ctx.message_type_indic != "CARF702":
        return
    for i, body in enumerate(ctx.bodies):
        rcasp = [r for r in ctx.records if r.body_index == i and r.kind == "RCASP"]
        users = [r for r in ctx.records if r.body_index == i and r.kind == "CryptoUsers"]
        if not rcasp:
            continue
        rc = base_indic(rcasp[0].doc_type_indic)
        user_kinds = {base_indic(u.doc_type_indic) for u in users} or {None}
        for uk in sorted(user_kinds, key=str):
            if (rc, uk) not in ALLOWED_CORRECTION_COMBOS:
                yield (
                    body,
                    f"RCASP {rc} with CryptoUsers {uk or '(none)'} is not a permitted combination",
                )


@rule(
    id="DOC-010",
    title="An RCASP cannot be deleted without deleting all its CryptoUsers",
    severity="error",
    oecd_code="80009",
    reference="UG Corrections DocTypeIndic; SM IIIb",
)
def _rcasp_delete(ctx: Context) -> Iterator[Hit]:
    for i, _body in enumerate(ctx.bodies):
        rcasp = [r for r in ctx.records if r.body_index == i and r.kind == "RCASP"]
        if not rcasp or rcasp[0].doc_type_indic not in DELETE:
            continue
        users = [r for r in ctx.records if r.body_index == i and r.kind == "CryptoUsers"]
        for u in users:
            if u.doc_type_indic not in DELETE:
                yield u.docspec, "RCASP is deleted but this CryptoUsers record is not"
        if ctx.history:
            deleted_here = {u.corr_doc_ref_id for u in users if u.doc_type_indic in DELETE}
            target = rcasp[0].corr_doc_ref_id or ""
            for ref in ctx.history.live_users_of(target):
                if ref not in deleted_here:
                    yield (
                        rcasp[0].docspec,
                        f"CryptoUsers record '{ref}' of this RCASP is still live",
                    )


@rule(
    id="DOC-011",
    title="The same record cannot be corrected or deleted twice in one message",
    severity="error",
    oecd_code="80011",
    reference="SM IIIb",
)
def _corr_twice(ctx: Context) -> Iterator[Hit]:
    seen: set[str] = set()
    for r in ctx.records:
        if r.corr_doc_ref_id and r.doc_type_indic in CORR | DELETE:
            if r.corr_doc_ref_id in seen:
                yield r.docspec, f"CorrDocRefId '{r.corr_doc_ref_id}' is referenced twice"
            seen.add(r.corr_doc_ref_id)


@rule(
    id="DOC-012",
    title="CorrDocRefId refers to an unknown record",
    severity="error",
    oecd_code="80002",
    reference="UG Corrections CorrDocRefID; SM IIIb",
    needs_history=True,
)
def _corr_unknown(ctx: Context) -> Iterator[Hit]:
    if not ctx.history:
        return
    for r in ctx.records:
        if r.corr_doc_ref_id and r.corr_doc_ref_id not in ctx.history.records:
            yield r.docspec, f"CorrDocRefId '{r.corr_doc_ref_id}' is not in the prior messages"


@rule(
    id="DOC-013",
    title="CorrDocRefId must refer to the latest version of the record",
    severity="error",
    oecd_code="80003",
    reference="UG Corrections CorrDocRefID ('must always refer to the latest reference'); SM IIIb",
    needs_history=True,
)
def _corr_stale(ctx: Context) -> Iterator[Hit]:
    if not ctx.history:
        return
    for r in ctx.records:
        rec = ctx.history.records.get(r.corr_doc_ref_id or "")
        if rec and rec.status != "live":
            yield r.docspec, f"CorrDocRefId '{r.corr_doc_ref_id}' is no longer valid ({rec.status})"


@rule(
    id="DOC-014",
    title="A corrected or resent record must belong to the same ReportingPeriod",
    severity="error",
    oecd_code="80012",
    reference="SM IIIb ('A message must not contain data for two different Reporting Periods')",
    needs_history=True,
)
def _corr_period(ctx: Context) -> Iterator[Hit]:
    if not ctx.history:
        return
    for r in ctx.records:
        ref = r.corr_doc_ref_id if r.doc_type_indic not in RESEND else r.doc_ref_id
        rec = ctx.history.records.get(ref or "")
        if rec and rec.reporting_period != ctx.reporting_period_text:
            yield (
                r.docspec,
                f"record '{ref}' belongs to ReportingPeriod {rec.reporting_period}, "
                f"not {ctx.reporting_period_text}",
            )


@rule(
    id="DOC-015",
    title="Resend (OECD0) must use the DocRefId of an RCASP that was already sent and is valid",
    severity="error",
    oecd_code="80013/80014",
    reference="UG Corrections DocTypeIndic; SM IIIb",
    needs_history=True,
)
def _resend_known(ctx: Context) -> Iterator[Hit]:
    if not ctx.history:
        return
    for r in ctx.records:
        if r.doc_type_indic not in RESEND:
            continue
        rec = ctx.history.records.get(r.doc_ref_id)
        if rec is None:
            yield r.docspec, f"resent DocRefId '{r.doc_ref_id}' is unknown (80013)"
        elif rec.status != "live":
            yield r.docspec, f"resent DocRefId '{r.doc_ref_id}' is no longer valid (80014)"


# --------------------------------------------------------------------------- parties


@rule(
    id="PTY-001",
    title="A TIN flagged unknown must have the value NOTIN",
    severity="error",
    oecd_code="60008",
    reference="UG II TIN; SM IIIa",
)
def _tin_unknown_value(ctx: Context) -> Iterator[Hit]:
    for party in _parties(ctx):
        for tin in party.findall(C + "TIN"):
            if tin.get("unknown") in ("true", "1") and (tin.text or "").strip() != "NOTIN":
                yield tin, f"TIN flagged unknown has value '{tin.text}' instead of 'NOTIN'"


@rule(
    id="PTY-002",
    title='TIN value NOTIN requires unknown="true"',
    severity="error",
    reference="UG II TIN, UG III TIN Type",
)
def _notin_flag(ctx: Context) -> Iterator[Hit]:
    for party in _parties(ctx):
        for tin in party.findall(C + "TIN"):
            if (tin.text or "").strip() == "NOTIN" and tin.get("unknown") not in ("true", "1"):
                yield tin, "TIN 'NOTIN' must have the attribute unknown=\"true\""


@rule(
    id="PTY-003",
    title="When more than one TIN is provided, none may be flagged unknown",
    severity="error",
    reference="UG II TIN, UG III TIN Type",
)
def _multi_tin_unknown(ctx: Context) -> Iterator[Hit]:
    for party in _parties(ctx):
        tins = party.findall(C + "TIN")
        if len(tins) > 1:
            for tin in tins:
                if tin.get("unknown") in ("true", "1"):
                    yield tin, "TIN flagged unknown although several TINs are provided"


@rule(
    id="PTY-004",
    title="TIN issuedBy should be provided unless the TIN is flagged unknown",
    severity="warning",
    reference="UG II TIN issuedBy",
)
def _tin_issued_by(ctx: Context) -> Iterator[Hit]:
    for party in _parties(ctx):
        for tin in party.findall(C + "TIN"):
            if tin.get("unknown") not in ("true", "1") and not tin.get("issuedBy"):
                yield tin, "TIN has no issuedBy attribute"


@rule(
    id="PTY-005",
    title="Nationality is not to be provided under CARF",
    severity="error",
    reference="UG III Nationality",
)
def _nationality(ctx: Context) -> Iterator[Hit]:
    for _role, person in _persons(ctx):
        for el in person.findall(C + "Nationality"):
            yield el, "Nationality must not be reported in a CARF message"


@rule(
    id="PTY-006",
    title="BirthDate must be between 1900-01-01 and the end of the ReportingPeriod",
    severity="error",
    oecd_code="60007",
    reference="UG III Birth Info; SM IIIa",
)
def _birth_range(ctx: Context) -> Iterator[Hit]:
    for _role, person in _persons(ctx):
        el = person.find(f"{C}BirthInfo/{C}BirthDate")
        if el is None:
            continue
        try:
            bd = date.fromisoformat((el.text or "").strip())
        except ValueError:
            continue  # reported by the XSD
        if bd < date(1900, 1, 1) or (ctx.reporting_period and bd > ctx.reporting_period):
            yield (
                el,
                f"BirthDate {bd.isoformat()} is outside 1900-01-01..{ctx.reporting_period_text}",
            )


@rule(
    id="PTY-007",
    title="An individual RCASP must have BirthDate 1900-01-01",
    severity="error",
    oecd_code="60009",
    reference="UG III Birth Info (BirthDate default for individual RCASPs); SM IIIa",
)
def _rcasp_birth(ctx: Context) -> Iterator[Hit]:
    for role, person in _persons(ctx):
        if role != "rcasp":
            continue
        el = person.find(f"{C}BirthInfo/{C}BirthDate")
        if el is not None and (el.text or "").strip() != "1900-01-01":
            yield el, f"individual RCASP BirthDate is '{el.text}', expected 1900-01-01"


@rule(
    id="PTY-008",
    title="ControllingPerson must be omitted when the Crypto-Asset User is an individual",
    severity="error",
    oecd_code="60002",
    reference="UG IV Controlling Person; SM IIIa",
)
def _cp_for_individual(ctx: Context) -> Iterator[Hit]:
    for body in ctx.bodies:
        for cu in body.findall(C + "CryptoUsers"):
            if cu.find(f"{C}UserID/{C}Individual") is not None:
                for cp in cu.findall(C + "ControllingPerson"):
                    yield cp, "individual Crypto-Asset User has a ControllingPerson"


def _res_codes(el: etree._Element) -> set[str]:
    return {(c.text or "").strip() for c in el.findall(C + "ResCountryCode")}


@rule(
    id="PTY-009",
    title="Individual users and controlling persons: a ResCountryCode must match ReceivingCountry",
    severity="error",
    oecd_code="60003",
    reference="SM IIIa (verify data sorting)",
    scope="exchange",
)
def _person_sorting(ctx: Context) -> Iterator[Hit]:
    for role, person in _persons(ctx):
        if role in ("user", "cp") and ctx.receiving not in _res_codes(person):
            yield person, f"no ResCountryCode equals ReceivingCountry '{ctx.receiving}'"


@rule(
    id="PTY-010",
    title="Entity users: entity or a controlling person must be resident in ReceivingCountry",
    severity="error",
    oecd_code="60004",
    reference="SM IIIa (verify data sorting); UG IV Controlling Person",
    scope="exchange",
)
def _entity_sorting(ctx: Context) -> Iterator[Hit]:
    for body in ctx.bodies:
        for cu in body.findall(C + "CryptoUsers"):
            ent = cu.find(f"{C}UserID/{C}Entity")
            if ent is None:
                continue
            codes = _res_codes(ent)
            for cp in cu.findall(f"{C}ControllingPerson/{C}Individual"):
                codes |= _res_codes(cp)
            if ctx.receiving not in codes:
                yield (
                    ent,
                    (
                        "neither the entity nor a controlling person is resident in "
                        f"ReceivingCountry '{ctx.receiving}'"
                    ),
                )


@rule(
    id="PTY-011",
    title="RCASP ResCountryCode must match TransmittingCountry",
    severity="error",
    oecd_code="60005",
    reference="UG II/III ResCountryCode (RCASP nexus jurisdiction); SM IIIa",
)
def _rcasp_country(ctx: Context) -> Iterator[Hit]:
    for body in ctx.bodies:
        for party in body.findall(f"{C}RCASP/{C}RCASP_ID/*"):
            if ctx.transmitting not in _res_codes(party):
                yield party, f"RCASP ResCountryCode does not include '{ctx.transmitting}'"


# --------------------------------------------------------------------------- RCASP


@rule(
    id="RCP-001",
    title="RCASP Nexus must be provided",
    severity="error",
    reference="UG IV Nexus ('One of the seven following values must be selected')",
)
def _nexus_missing(ctx: Context) -> Iterator[Hit]:
    for body in ctx.bodies:
        rc = body.find(C + "RCASP")
        if rc is not None and rc.find(C + "Nexus") is None:
            yield rc, "RCASP has no Nexus"


@rule(
    id="RCP-002",
    title="OtherNexus ResCountryCode must match ReceivingCountry",
    severity="error",
    oecd_code="60006",
    reference="SM IIIa",
    scope="exchange",
)
def _other_nexus_country(ctx: Context) -> Iterator[Hit]:
    for body in ctx.bodies:
        on = body.find(f"{C}RCASP/{C}OtherNexus")
        if on is not None and on.get("ResCountryCode") != ctx.receiving:
            yield on, f"OtherNexus ResCountryCode '{on.get('ResCountryCode')}' != '{ctx.receiving}'"


def _nexus_rank(code: str | None) -> int | None:
    m = re.fullmatch(r"CARF9(\d\d)", code or "")
    return int(m.group(1)) if m else None


@rule(
    id="RCP-003",
    title="OtherNexus must be equal or inferior to Nexus, or CARF906",
    severity="error",
    oecd_code="60010",
    reference="SM IIIa (Value of Other Nexus); UG IV Other Nexus",
)
def _other_nexus_value(ctx: Context) -> Iterator[Hit]:
    for body in ctx.bodies:
        rc = body.find(C + "RCASP")
        on = rc.find(C + "OtherNexus") if rc is not None else None
        if on is None:
            continue
        other, nexus = on.get("Nexus"), _text(rc, "Nexus")
        o, n = _nexus_rank(other), _nexus_rank(nexus)
        if other == "CARF906" or o is None or n is None:
            continue
        # Assumption: "equal or inferior" compares the code numbers (CARF901 strongest).
        if o < n:
            yield on, f"OtherNexus {other} is stronger than Nexus {nexus}"


# --------------------------------------------------------------------------- transactions


def _tx_entries(ctx: Context) -> Iterator[tuple[etree._Element, str, etree._Element]]:
    """Yield (CryptoUsers, CryptoAsset, category element)."""
    for body in ctx.bodies:
        for cu in body.findall(C + "CryptoUsers"):
            for rt in cu.findall(C + "RelevantTransactions"):
                asset = _text(rt, "CryptoAsset")
                for child in rt:
                    if etree.QName(child).localname != "CryptoAsset":
                        yield cu, asset, child


def _dec(el: etree._Element | None) -> Decimal | None:
    if el is None:
        return None
    try:
        value = Decimal((el.text or "").strip())
    except InvalidOperation:
        return None
    # NaN/Infinity parse as Decimal but cannot be compared; the XSD rejects them.
    return value if value.is_finite() else None


@rule(
    id="TRX-001",
    title="Amount must be greater than or equal to zero",
    severity="error",
    oecd_code="60001",
    reference="SM IIIa (Amount)",
)
def _amount_negative(ctx: Context) -> Iterator[Hit]:
    for _cu, _asset, tx in _tx_entries(ctx):
        el = tx.find(C + "Amount")
        v = _dec(el)
        if v is not None and v < 0:
            yield el, f"Amount {el.text} is negative"


@rule(
    id="TRX-002",
    title="Amount must have exactly two fractional digits (e.g. 1000.00)",
    severity="error",
    reference="UG IV Relevant Transactions, Amount",
)
def _amount_2dp(ctx: Context) -> Iterator[Hit]:
    for _cu, _asset, tx in _tx_entries(ctx):
        el = tx.find(C + "Amount")
        if el is not None and not re.fullmatch(r"[+-]?\d+\.\d{2}", (el.text or "").strip()):
            yield el, f"Amount '{el.text}' must be written with two decimals"


@rule(
    id="TRX-003",
    title="NumberofUnits should have at most six decimal places",
    severity="warning",
    reference="UG IV Relevant Transactions, NumberofUnits",
)
def _units_6dp(ctx: Context) -> Iterator[Hit]:
    for _cu, _asset, tx in _tx_entries(ctx):
        el = tx.find(C + "NumberofUnits")
        v = _dec(el)
        exp = v.as_tuple().exponent if v is not None else 0
        if isinstance(exp, int) and exp < -6:
            yield el, f"NumberofUnits '{el.text}' has more than six decimal places"


@rule(
    id="TRX-004",
    title="NumberofTransactions and NumberofUnits should not be negative",
    severity="warning",
    reference="carfkit lint (aggregate counts; not stated in UG)",
    lint=True,
)
def _negative_counts(ctx: Context) -> Iterator[Hit]:
    for _cu, _asset, tx in _tx_entries(ctx):
        for tag in ("NumberofTransactions", "NumberofUnits"):
            el = tx.find(C + tag)
            v = _dec(el)
            if v is not None and v < 0:
                yield el, f"{tag} {el.text} is negative"


@rule(
    id="TRX-005",
    title="Same asset/category/type reported twice for one user (should be one aggregate)",
    severity="warning",
    reference=(
        "carfkit lint; UG IV Relevant Transactions (aggregate values per Relevant Crypto-Asset)"
    ),
    lint=True,
)
def _duplicate_aggregate(ctx: Context) -> Iterator[Hit]:
    for body in ctx.bodies:
        for cu in body.findall(C + "CryptoUsers"):
            seen: set[tuple] = set()
            for rt in cu.findall(C + "RelevantTransactions"):
                asset = _text(rt, "CryptoAsset")
                for tx in rt:
                    name = etree.QName(tx).localname
                    if name == "CryptoAsset":
                        continue
                    amount = tx.find(C + "Amount")
                    key = (
                        asset,
                        name,
                        _text(tx, "ExchangeType"),
                        _text(tx, "TransferType"),
                        amount.get("currCode") if amount is not None else "",
                    )
                    if key in seen:
                        yield tx, f"{name} for '{asset}' appears more than once for this user"
                    seen.add(key)


@rule(
    id="TRX-006",
    title="Zero NumberofTransactions with non-zero Amount or units",
    severity="warning",
    reference="carfkit lint (aggregate consistency; not stated in UG)",
    lint=True,
)
def _zero_count(ctx: Context) -> Iterator[Hit]:
    for _cu, _asset, tx in _tx_entries(ctx):
        n = _dec(tx.find(C + "NumberofTransactions"))
        if n is None or n != 0:
            continue
        amt, units = _dec(tx.find(C + "Amount")), _dec(tx.find(C + "NumberofUnits"))
        if (amt or 0) != 0 or (units or 0) != 0:
            yield tx, "NumberofTransactions is 0 but Amount/NumberofUnits are not"


def run_rules(ctx: Context) -> list[Finding]:
    findings: list[Finding] = []
    cache: dict = {}
    for r, fn in RULES:
        severity = r.severity
        if ctx.context == "domestic" and r.domestic_severity:
            severity = r.domestic_severity
        if r.scope == "exchange" and ctx.context != "exchange":
            continue
        if r.needs_history and ctx.history is None:
            continue
        try:
            for el, msg in fn(ctx):
                findings.append(
                    Finding(
                        rule_id=r.id,
                        severity=severity,
                        message=msg,
                        path=xpath_of(el, cache) if el is not None else None,
                        line=el.sourceline if el is not None else None,
                        oecd_code=r.oecd_code,
                        reference=r.reference,
                    )
                )
        except Exception as exc:  # noqa: BLE001 - a broken document must not crash validation
            findings.append(
                Finding(
                    r.id, "warning", f"rule could not be evaluated: {exc!r}", reference=r.reference
                )
            )
    return findings
