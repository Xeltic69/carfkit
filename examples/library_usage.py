"""Build a minimal CARF message with the typed models, validate it, then create a correction."""

from datetime import date, datetime
from decimal import Decimal

from lxml import etree

import carfkit as ck

YEAR, CC = 2026, "DE"

rcasp = ck.RCASP(
    party=ck.Organisation(
        res_country_codes=[CC],
        tins=[ck.TIN("1234567890123", CC)],
        names=["Example Crypto Exchange GmbH"],
        addresses=[ck.Address(CC, "Berlin", street="Beispielstrasse 1", post_code="10115")],
    ),
    doc_spec=ck.DocSpec("OECD1", ck.new_doc_ref_id(CC, YEAR)),
    nexus="CARF906",
)
user = ck.CryptoUser(
    party=ck.Person(
        res_country_codes=["DE"],
        tins=[ck.TIN("12345678901", "DE")],
        names=[ck.PersonName("Anna", "Beispiel")],
        addresses=[ck.Address("DE", "Muenchen")],
        birth_date=date(1985, 4, 12),
    ),
    doc_spec=ck.DocSpec("OECD1", ck.new_doc_ref_id(CC, YEAR)),
    transactions=[
        ck.Transaction("Bitcoin", "CryptoFiatIn", Decimal("48250"), "EUR", Decimal("0.81"), 12),
        ck.Transaction(
            "Ether",
            "CryptoTransferIn",
            Decimal("410.37"),
            "EUR",
            Decimal("0.143"),
            52,
            transfer_type="CARF502",
        ),
    ],
)
msg = ck.CARFMessage(
    ck.MessageSpec(
        CC, CC, ck.new_message_ref_id(CC, YEAR, CC), "CARF701", date(YEAR, 12, 31), datetime.now()
    ),
    [ck.CARFBody(rcasp, [user])],
)

xml = ck.to_xml(msg)
report = ck.validate(xml)
print("valid:", report.ok, [f.to_dict() for f in report.findings])

# Correct the user record later: new DocRefId, CorrDocRefId = old one, RCASP resent (OECD0).
correction = ck.new_correction(xml, [user.doc_spec.doc_ref_id])
history = ck.History()
history.add(etree.fromstring(xml))
print("correction valid:", ck.validate(correction, history=history).ok)

# Edit the corrected record through the model: parse the correction, change a value,
# serialise again. Dropped content (if any) is listed in `notes`.
notes: list[str] = []
parsed = ck.parse_xml(correction, notes)
parsed.bodies[0].users[0].transactions[0].amount = Decimal("1500.00")
edited = ck.to_xml(parsed)
print("edited correction valid:", ck.validate(edited, history=history).ok, notes)
