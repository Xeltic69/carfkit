"""Regenerate tests/vectors/*.xml and tests/vectors/manifest.json.

Each vector is a CARF XML file plus validation options and the exact set of rule IDs
that must be reported. The files are plain data so other implementations can reuse
them. Run: python scripts/make_vectors.py
"""

from __future__ import annotations

import copy
import json
import re
from collections.abc import Callable
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from lxml import etree

from carfkit import (
    RCASP,
    TIN,
    Address,
    CARFBody,
    CARFMessage,
    ControllingPerson,
    CryptoUser,
    DocSpec,
    MessageSpec,
    Organisation,
    Person,
    PersonName,
    Transaction,
    new_correction,
    to_xml,
)
from carfkit.models import NS_CARF, NS_STF

OUT = Path(__file__).resolve().parent.parent / "tests" / "vectors"
C = f"{{{NS_CARF}}}"
S = f"{{{NS_STF}}}"
TS = datetime(2027, 3, 1, 12, 0, 0)


def person(cc: str, first: str, last: str, tin: str, born: str) -> Person:
    return Person(
        res_country_codes=[cc],
        tins=[TIN(tin, cc)],
        names=[PersonName(first, last)],
        addresses=[Address(cc, "Testcity", street="Teststreet 1", post_code="12345")],
        birth_date=date.fromisoformat(born),
    )


def base_message(receiving: str = "DE", user_cc: str = "DE", year: int = 2026) -> CARFMessage:
    tc = "DE"
    rcasp = RCASP(
        party=Organisation(
            res_country_codes=["DE"],
            tins=[TIN("DE111111111", "DE")],
            names=["Test RCASP GmbH"],
            addresses=[Address("DE", "Berlin", street="Teststrasse 1", post_code="10115")],
        ),
        doc_spec=DocSpec("OECD1", f"{tc}{year}R1"),
        nexus="CARF906",
    )
    u1 = CryptoUser(
        party=person(user_cc, "Erika", "Muster", "11111111111", "1980-02-03"),
        doc_spec=DocSpec("OECD1", f"{tc}{year}U1"),
        transactions=[
            Transaction("Bitcoin", "CryptoFiatIn", Decimal("1000.00"), "EUR", Decimal("0.02"), 2),
            Transaction("Bitcoin", "CryptoFiatOut", Decimal("500.00"), "EUR", Decimal("0.01"), 1),
        ],
    )
    u2 = CryptoUser(
        party=Organisation(
            res_country_codes=[user_cc],
            tins=[TIN("ENT222", user_cc)],
            names=["Test Holding"],
            addresses=[Address(user_cc, "Testcity")],
        ),
        doc_spec=DocSpec("OECD1", f"{tc}{year}U2"),
        transactions=[
            Transaction(
                "Ether",
                "CryptoTransferIn",
                Decimal("10.00"),
                "EUR",
                Decimal("0.005"),
                1,
                transfer_type="CARF502",
            )
        ],
        controlling_persons=[
            ControllingPerson(
                person(user_cc, "Max", "Muster", "33333333333", "1970-01-01"), ["CARF801"]
            )
        ],
    )
    spec = MessageSpec(
        tc, receiving, f"{tc}{year}{receiving}MSG1", "CARF701", date(year, 12, 31), TS
    )
    return CARFMessage(spec, [CARFBody(rcasp, [u1, u2])])


def root_of(msg: CARFMessage) -> etree._Element:
    return etree.fromstring(to_xml(msg))


def _ns(path: str) -> str:
    return re.sub(r"(?<![\w])s:", S, re.sub(r"(?<![\w])c:", C, path))


def f(root: etree._Element, path: str) -> etree._Element:
    el = root.find(_ns(path))
    assert el is not None, path
    return el


def all_(root: etree._Element, path: str) -> list[etree._Element]:
    return root.findall(_ns(path))


def set_text(root, path, value):
    f(root, path).text = value


def docspec(el, indic, ref, corr=None):
    ds = el.find(C + "DocSpec")
    for ch in list(ds):
        ds.remove(ch)
    etree.SubElement(ds, S + "DocTypeIndic").text = indic
    etree.SubElement(ds, S + "DocRefId").text = ref
    if corr:
        etree.SubElement(ds, S + "CorrDocRefId").text = corr


BODY = "c:CARFBody"
RC = f"{BODY}/c:RCASP"
U1 = f"{BODY}/c:CryptoUsers[1]"
U2 = f"{BODY}/c:CryptoUsers[2]"
U1P = f"{U1}/c:UserID/c:Individual"
TX1 = f"{U1}/c:RelevantTransactions[1]/c:CryptoFiatIn"

VECTORS: list[dict] = []


def add(name: str, root: etree._Element, expected: list[str], **options) -> None:
    etree.indent(root, space="  ")
    data = etree.tostring(root, xml_declaration=True, encoding="UTF-8", pretty_print=True)
    (OUT / f"{name}.xml").write_bytes(data)
    VECTORS.append({"file": f"{name}.xml", "expected": sorted(set(expected)), **options})


def mutate(name: str, expected: list[str], fn: Callable[[etree._Element], None], base=None, **opt):
    root = copy.deepcopy(base if base is not None else BASE)
    fn(root)
    add(name, root, expected, **opt)


def correction_root(prior: etree._Element) -> etree._Element:
    """Start a CARF702 message from ``prior``: RCASP resent, users kept."""
    root = copy.deepcopy(prior)
    set_text(root, "c:MessageSpec/c:MessageTypeIndic", "CARF702")
    set_text(root, "c:MessageSpec/c:MessageRefId", "DE2026DEMSG2")
    docspec(f(root, RC), "OECD0", "DE2026R1")
    return root


OUT.mkdir(parents=True, exist_ok=True)
for old in OUT.glob("*.xml"):
    old.unlink()

BASE = root_of(base_message())
add("valid_base_domestic", copy.deepcopy(BASE), [])
EXCH = root_of(base_message(receiving="FR", user_cc="FR"))
add("valid_base_exchange", copy.deepcopy(EXCH), [], context="exchange")


# valid nil reports
def _nil_domestic(r):
    set_text(r, "c:MessageSpec/c:MessageTypeIndic", "CARF703")
    for u in all_(r, f"{BODY}/c:CryptoUsers"):
        u.getparent().remove(u)


mutate("valid_nil_domestic", [], _nil_domestic)


def _nil_exchange(r):
    set_text(r, "c:MessageSpec/c:MessageTypeIndic", "CARF703")
    r.remove(f(r, BODY))


mutate("valid_nil_exchange", [], _nil_exchange, base=EXCH, context="exchange")

# valid correction and deletion generated with carfkit.new_correction
prior = OUT / "valid_base_domestic.xml"
corr = etree.fromstring(
    new_correction(
        prior,
        ["DE2026U1"],
        message_ref_id="DE2026DEMSG2",
        timestamp=TS,
        id_factory=iter(["DE2026U1C1"]).__next__,
    )
)
add("valid_correction_user", corr, [], prior=["valid_base_domestic.xml"])
dele = etree.fromstring(
    new_correction(
        prior,
        ["DE2026R1"],
        delete=True,
        message_ref_id="DE2026DEMSG3",
        timestamp=TS,
        id_factory=iter(["DE2026R1D", "DE2026U1D", "DE2026U2D"]).__next__,
    )
)
add("valid_delete_rcasp_and_users", dele, [], prior=["valid_base_domestic.xml"])
test_root = copy.deepcopy(BASE)
for ds in all_(test_root, ".//s:DocTypeIndic"):
    ds.text = "OECD11"
add("valid_test_data", test_root, [], environment="test")

# ---------------------------------------------------------------- XSD
mutate("xsd_bad_country", ["XSD"], lambda r: set_text(r, f"{U1P}/c:ResCountryCode", "XX"))
mutate("xsd_bad_currency", ["XSD"], lambda r: f(r, f"{TX1}/c:Amount").set("currCode", "EUX"))


def _two_categories(r):
    rt1, rt2 = all_(r, f"{U1}/c:RelevantTransactions")
    rt1.append(rt2.find(C + "CryptoFiatOut"))
    rt2.getparent().remove(rt2)


mutate("xsd_two_categories_in_one_relevanttransactions", ["XSD"], _two_categories)
mutate(
    "xsd_missing_city",
    ["XSD"],
    lambda r: f(r, f"{U1P}/c:Address/c:AddressFix").remove(
        f(r, f"{U1P}/c:Address/c:AddressFix/c:City")
    ),
)

# ---------------------------------------------------------------- message
mutate(
    "MSG-001_messagerefid_format",
    ["MSG-001"],
    lambda r: set_text(r, "c:MessageSpec/c:MessageRefId", "MSG-0001"),
)


def _reuse_msgref(r):
    for i, ds in enumerate(all_(r, ".//c:DocSpec/s:DocRefId")):
        ds.text = f"DE2026NEW{i}"


mutate("MSG-002_messagerefid_reused", ["MSG-002"], _reuse_msgref, prior=["valid_base_domestic.xml"])
mutate("MSG-003_body_missing", ["MSG-003"], lambda r: r.remove(f(r, BODY)))


def _nil_with_users(r):
    set_text(r, "c:MessageSpec/c:MessageTypeIndic", "CARF703")


mutate("MSG-004_nil_with_users", ["MSG-004"], _nil_with_users)
mutate(
    "MSG-005_reporting_period_not_year_end",
    ["MSG-005"],
    lambda r: set_text(r, "c:MessageSpec/c:ReportingPeriod", "2026-06-30"),
)
mutate(
    "MSG-006_test_and_production_mixed",
    ["MSG-006"],
    lambda r: set_text(r, f"{U1}/c:DocSpec/s:DocTypeIndic", "OECD11"),
)
add(
    "MSG-006_test_data_in_production",
    copy.deepcopy(test_root),
    ["MSG-006"],
    environment="production",
)


def _no_users(r):
    for u in all_(r, f"{BODY}/c:CryptoUsers"):
        u.getparent().remove(u)


mutate("MSG-007_new_message_without_users", ["MSG-007"], _no_users)

# ---------------------------------------------------------------- DocSpec
mutate(
    "DOC-001_docrefid_duplicate",
    ["DOC-001"],
    lambda r: set_text(r, f"{U2}/c:DocSpec/s:DocRefId", "DE2026U1"),
)


def _reuse_docref(r):
    set_text(r, "c:MessageSpec/c:MessageRefId", "DE2026DEMSG9")
    set_text(r, f"{U2}/c:DocSpec/s:DocRefId", "DE2026U2X")
    set_text(r, f"{RC}/c:DocSpec/s:DocRefId", "DE2026R1X")


mutate("DOC-002_docrefid_reused", ["DOC-002"], _reuse_docref, prior=["valid_base_domestic.xml"])
mutate(
    "DOC-003_docrefid_format",
    ["DOC-003"],
    lambda r: set_text(r, f"{U1}/c:DocSpec/s:DocRefId", "FR2026U1"),
)
mutate(
    "DOC-004_corrdocrefid_on_new",
    ["DOC-004"],
    lambda r: docspec(f(r, U1), "OECD1", "DE2026U1", "DE2025OLD"),
)


def _missing_corr(r):
    r2 = correction_root(r)
    docspec(f(r2, U1), "OECD2", "DE2026U1C")
    f(r2, BODY).remove(f(r2, U2))
    r.clear()
    r.extend(list(r2))


mutate("DOC-005_missing_corrdocrefid", ["DOC-005"], _missing_corr)


def _corr_msg_ref(r):
    etree.SubElement(f(r, f"{U1}/c:DocSpec"), S + "CorrMessageRefId").text = "DE2025DEOLD"
    ds = f(r, f"{U1}/c:DocSpec")
    corr_msg = ds.find(S + "CorrMessageRefId")
    ds.remove(corr_msg)
    ds.insert(2, corr_msg)  # XSD order: DocTypeIndic, DocRefId, CorrMessageRefId, CorrDocRefId


mutate("DOC-006_corrmessagerefid_in_docspec", ["DOC-006"], _corr_msg_ref)


def _resend_user(r):
    r2 = correction_root(r)
    docspec(f(r2, U1), "OECD0", "DE2026U1")
    f(r2, BODY).remove(f(r2, U2))
    r.clear()
    r.extend(list(r2))


mutate("DOC-007_resend_on_cryptousers", ["DOC-007", "DOC-009"], _resend_user)
mutate(
    "DOC-008_new_message_with_correction",
    ["DOC-008"],
    lambda r: docspec(f(r, U1), "OECD2", "DE2026U1C", "DE2026U0"),
)


def _resend_alone(r):
    r2 = correction_root(r)
    for u in all_(r2, f"{BODY}/c:CryptoUsers"):
        u.getparent().remove(u)
    r.clear()
    r.extend(list(r2))


mutate("DOC-009_resend_rcasp_without_users", ["DOC-009"], _resend_alone)


def _delete_rcasp_keep_user(r):
    r2 = correction_root(r)
    docspec(f(r2, RC), "OECD3", "DE2026R1D", "DE2026R1")
    docspec(f(r2, U1), "OECD2", "DE2026U1C", "DE2026U1")
    f(r2, BODY).remove(f(r2, U2))
    r.clear()
    r.extend(list(r2))


mutate("DOC-010_delete_rcasp_correct_user", ["DOC-009", "DOC-010"], _delete_rcasp_keep_user)


def _delete_rcasp_only(r):
    r2 = correction_root(r)
    docspec(f(r2, RC), "OECD3", "DE2026R1D", "DE2026R1")
    for u in all_(r2, f"{BODY}/c:CryptoUsers"):
        u.getparent().remove(u)
    r.clear()
    r.extend(list(r2))


mutate(
    "DOC-010_delete_rcasp_users_still_live",
    ["DOC-010"],
    _delete_rcasp_only,
    prior=["valid_base_domestic.xml"],
)


def _corr_twice(r):
    r2 = correction_root(r)
    docspec(f(r2, U1), "OECD2", "DE2026U1C", "DE2026U1")
    docspec(f(r2, U2), "OECD2", "DE2026U2C", "DE2026U1")
    r.clear()
    r.extend(list(r2))


mutate("DOC-011_same_record_corrected_twice", ["DOC-011"], _corr_twice)


def _corr_unknown(r):
    r2 = correction_root(r)
    docspec(f(r2, U1), "OECD2", "DE2026U1C", "DE2026NOPE")
    f(r2, BODY).remove(f(r2, U2))
    r.clear()
    r.extend(list(r2))


mutate(
    "DOC-012_corrdocrefid_unknown", ["DOC-012"], _corr_unknown, prior=["valid_base_domestic.xml"]
)


def _corr_stale(r):
    r2 = correction_root(r)
    set_text(r2, "c:MessageSpec/c:MessageRefId", "DE2026DEMSG7")
    docspec(f(r2, U1), "OECD2", "DE2026U1C2", "DE2026U1")
    f(r2, BODY).remove(f(r2, U2))
    r.clear()
    r.extend(list(r2))


mutate(
    "DOC-013_corrdocrefid_superseded",
    ["DOC-013"],
    _corr_stale,
    prior=["valid_base_domestic.xml", "valid_correction_user.xml"],
)


def _corr_period(r):
    r2 = correction_root(r)
    set_text(r2, "c:MessageSpec/c:ReportingPeriod", "2027-12-31")
    set_text(r2, "c:MessageSpec/c:MessageRefId", "DE2027DEMSG2")
    docspec(f(r2, RC), "OECD2", "DE2027R1C", "DE2026R1")
    for u in all_(r2, f"{BODY}/c:CryptoUsers"):
        u.getparent().remove(u)
    r.clear()
    r.extend(list(r2))


mutate(
    "DOC-014_corrected_record_other_period",
    ["DOC-014"],
    _corr_period,
    prior=["valid_base_domestic.xml"],
)


def _resend_unknown(r):
    r2 = correction_root(r)
    docspec(f(r2, RC), "OECD0", "DE2026R9")
    docspec(f(r2, U1), "OECD2", "DE2026U1C", "DE2026U1")
    f(r2, BODY).remove(f(r2, U2))
    r.clear()
    r.extend(list(r2))


mutate(
    "DOC-015_resend_unknown_docrefid",
    ["DOC-015"],
    _resend_unknown,
    prior=["valid_base_domestic.xml"],
)

# ---------------------------------------------------------------- parties
mutate(
    "PTY-001_unknown_tin_not_notin",
    ["PTY-001"],
    lambda r: f(r, f"{U1P}/c:TIN").set("unknown", "true"),
)
mutate("PTY-002_notin_without_unknown", ["PTY-002"], lambda r: set_text(r, f"{U1P}/c:TIN", "NOTIN"))


def _two_tins(r):
    tin = f(r, f"{U1P}/c:TIN")
    extra = etree.Element(C + "TIN", unknown="true")
    extra.text = "NOTIN"
    tin.addnext(extra)


mutate("PTY-003_unknown_tin_among_several", ["PTY-003"], _two_tins)
mutate(
    "PTY-004_tin_without_issuedby",
    ["PTY-004"],
    lambda r: f(r, f"{U1P}/c:TIN").attrib.pop("issuedBy"),
)


def _nationality(r):
    nat = etree.Element(C + "Nationality")
    nat.text = "DE"
    f(r, f"{U1P}/c:BirthInfo").addprevious(nat)


mutate("PTY-005_nationality_present", ["PTY-005"], _nationality)
mutate(
    "PTY-006_birthdate_before_1900",
    ["PTY-006"],
    lambda r: set_text(r, f"{U1P}/c:BirthInfo/c:BirthDate", "1899-12-31"),
)


def _individual_rcasp(r, born="1900-01-01"):
    rid = f(r, f"{RC}/c:RCASP_ID")
    rid.remove(rid[0])
    p = etree.fromstring(
        to_xml(
            CARFMessage(
                MessageSpec("DE", "DE", "X", "CARF701", date(2026, 12, 31), TS),
                [
                    CARFBody(
                        RCASP(
                            person("DE", "Ina", "Solo", "44444444444", born), DocSpec("OECD1", "X")
                        )
                    )
                ],
            )
        )
    ).find(f"{C}CARFBody/{C}RCASP/{C}RCASP_ID/{C}Individual")
    rid.append(p)


mutate("valid_individual_rcasp", [], _individual_rcasp)
mutate(
    "PTY-007_individual_rcasp_birthdate", ["PTY-007"], lambda r: _individual_rcasp(r, "1980-05-05")
)


def _cp_individual(r):
    cp = copy.deepcopy(f(r, f"{U2}/c:ControllingPerson"))
    f(r, f"{U1}/c:UserID").addnext(cp)


mutate("PTY-008_controlling_person_for_individual", ["PTY-008"], _cp_individual)
mutate(
    "PTY-009_individual_not_resident_in_receiving",
    ["PTY-009"],
    lambda r: set_text(r, f"{U1P}/c:ResCountryCode", "IT"),
    base=EXCH,
    context="exchange",
)


def _entity_sorting(r):
    set_text(r, f"{U2}/c:UserID/c:Entity/c:ResCountryCode", "IT")
    set_text(r, f"{U2}/c:ControllingPerson/c:Individual/c:ResCountryCode", "IT")


mutate(
    "PTY-010_entity_and_cp_not_resident_in_receiving",
    ["PTY-009", "PTY-010"],
    _entity_sorting,
    base=EXCH,
    context="exchange",
)
mutate(
    "PTY-011_rcasp_country_not_transmitting",
    ["PTY-011"],
    lambda r: set_text(r, f"{RC}/c:RCASP_ID/c:Entity/c:ResCountryCode", "AT"),
)

# ---------------------------------------------------------------- RCASP
mutate("RCP-001_nexus_missing", ["RCP-001"], lambda r: f(r, RC).remove(f(r, f"{RC}/c:Nexus")))


def _other_nexus(nexus, other, country):
    def fn(r):
        set_text(r, f"{RC}/c:Nexus", nexus)
        f(r, f"{RC}/c:Nexus").addnext(
            etree.Element(C + "OtherNexus", Nexus=other, ResCountryCode=country)
        )

    return fn


mutate(
    "valid_other_nexus", [], _other_nexus("CARF901", "CARF904", "FR"), base=EXCH, context="exchange"
)
mutate(
    "RCP-002_other_nexus_country",
    ["RCP-002"],
    _other_nexus("CARF901", "CARF904", "IT"),
    base=EXCH,
    context="exchange",
)
mutate(
    "RCP-003_other_nexus_stronger",
    ["RCP-003"],
    _other_nexus("CARF904", "CARF901", "FR"),
    base=EXCH,
    context="exchange",
)

# ---------------------------------------------------------------- transactions
mutate("TRX-001_negative_amount", ["TRX-001"], lambda r: set_text(r, f"{TX1}/c:Amount", "-5.00"))
mutate(
    "TRX-002_amount_not_two_decimals",
    ["TRX-002"],
    lambda r: set_text(r, f"{TX1}/c:Amount", "100.5"),
)
mutate(
    "TRX-003_units_more_than_six_decimals",
    ["TRX-003"],
    lambda r: set_text(r, f"{TX1}/c:NumberofUnits", "0.1234567"),
)
mutate(
    "TRX-004_negative_count",
    ["TRX-004"],
    lambda r: set_text(r, f"{TX1}/c:NumberofTransactions", "-1"),
)


def _dup(r):
    rt = f(r, f"{U1}/c:RelevantTransactions[1]")
    rt.addnext(copy.deepcopy(rt))


mutate("TRX-005_duplicate_aggregate", ["TRX-005"], _dup)
mutate(
    "TRX-006_zero_count_nonzero_amount",
    ["TRX-006"],
    lambda r: set_text(r, f"{TX1}/c:NumberofTransactions", "0"),
)

(OUT / "manifest.json").write_text(
    json.dumps({"vectors": VECTORS}, indent=2) + "\n", encoding="utf-8"
)
print(f"wrote {len(VECTORS)} vectors to {OUT}")
