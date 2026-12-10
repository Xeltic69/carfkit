"""Create a correction (CARF702) message for records of a previously sent message.

Implements the correction mechanics of the user guide (section "Corrections"):

* each corrected/deleted record gets a new DocRefId and CorrDocRefId = the old DocRefId
  (OECD2 = corrected data, OECD3 = deletion; OECD12/OECD13 for test data);
* if only CryptoUsers are corrected, the RCASP is resent unchanged with OECD0 and its
  existing DocRefId (the RCASP element is mandatory);
* deleting an RCASP also deletes all CryptoUsers of that CARFBody (an RCASP cannot be
  deleted while related CryptoUsers remain).

The corrected records are copied unchanged: edit their content (for corrections)
before sending. Always start from the latest message that contains the records, so the
CorrDocRefId refers to the latest version.
"""

from __future__ import annotations

import copy
from datetime import datetime
from pathlib import Path

from lxml import etree

from .builder import _timestamp
from .models import NS_CARF, NS_STF, new_doc_ref_id, new_message_ref_id
from .rules import TEST, Context

C = f"{{{NS_CARF}}}"
S = f"{{{NS_STF}}}"


class CorrectionError(ValueError):
    """The prior message or the requested DocRefIds do not allow a correction."""


# Same safety settings as validate/parse: no DTD entity expansion, no network access.
_PARSER = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=True)

_INVALID_PRIOR = "; the prior message is not a valid CARF message (run 'carfkit validate' on it)"


def _check_prior(root: etree._Element, ctx: Context) -> None:
    """Raise :class:`CorrectionError` for a prior message the correction cannot be built from."""
    if root.tag != C + "CARF_OECD":
        raise CorrectionError(
            f"root element is {root.tag}, expected CARF_OECD in namespace {NS_CARF}"
            + _INVALID_PRIOR
        )
    for ent in root.iter(etree.Entity):
        raise CorrectionError(
            f"entity reference {ent.text} is not supported (carfkit does not expand DTD "
            "entities); write the text itself"
        )
    if ctx.ms is None:
        raise CorrectionError("MessageSpec is missing" + _INVALID_PRIOR)
    for name in ("MessageRefId", "MessageTypeIndic", "Timestamp"):
        if ctx.ms.find(C + name) is None:
            raise CorrectionError(f"MessageSpec/{name} is missing" + _INVALID_PRIOR)


def _set_docspec(el: etree._Element, indic: str, doc_ref_id: str, corr: str | None) -> None:
    ds = el.find(C + "DocSpec")
    if ds is None:  # only reached for records whose DocRefId was found, i.e. with a DocSpec
        raise CorrectionError(f"{etree.QName(el).localname} has no DocSpec" + _INVALID_PRIOR)
    for child in list(ds):
        ds.remove(child)
    etree.SubElement(ds, S + "DocTypeIndic").text = indic
    etree.SubElement(ds, S + "DocRefId").text = doc_ref_id
    if corr:
        etree.SubElement(ds, S + "CorrDocRefId").text = corr


def new_correction(
    prior: str | Path | bytes,
    doc_ref_ids: list[str],
    *,
    delete: bool = False,
    message_ref_id: str | None = None,
    timestamp: datetime | None = None,
    id_factory=None,
) -> bytes:
    """Return XML bytes of a CARF702 message correcting/deleting ``doc_ref_ids``."""
    if isinstance(prior, bytes):
        root = etree.fromstring(prior, _PARSER)
    else:
        root = etree.parse(str(prior), _PARSER).getroot()
    ctx = Context(root)
    _check_prior(root, ctx)
    targets = set(doc_ref_ids)
    if not targets:
        raise CorrectionError("no DocRefId given")
    if any(not t.strip() for t in targets):
        raise CorrectionError("a DocRefId to correct is empty")
    found = {r.doc_ref_id for r in ctx.records} & targets
    missing = targets - found
    if missing:
        raise CorrectionError(f"DocRefId(s) not found in the prior message: {sorted(missing)}")
    year = int(ctx.year) if ctx.year.isdigit() else datetime.now().year
    make_id = id_factory or (lambda: new_doc_ref_id(ctx.transmitting, year))
    test = any(r.doc_type_indic in TEST for r in ctx.records)
    corr, dele, resend = ("OECD12", "OECD13", "OECD10") if test else ("OECD2", "OECD3", "OECD0")

    out = etree.Element(root.tag, nsmap=root.nsmap)
    for k, v in root.attrib.items():
        out.set(k, v)
    ms = copy.deepcopy(ctx.ms)
    ms.find(C + "MessageRefId").text = message_ref_id or new_message_ref_id(
        ctx.transmitting, year, ctx.receiving
    )
    ms.find(C + "MessageTypeIndic").text = "CARF702"
    ms.find(C + "Timestamp").text = _timestamp(timestamp or datetime.now())
    out.append(ms)

    for i, _body in enumerate(ctx.bodies):
        recs = [r for r in ctx.records if r.body_index == i]
        rcasp = next((r for r in recs if r.kind == "RCASP"), None)
        users = [r for r in recs if r.kind == "CryptoUsers"]
        rcasp_targeted = rcasp is not None and rcasp.doc_ref_id in targets
        user_targets = [u for u in users if u.doc_ref_id in targets]
        if rcasp_targeted and delete:
            user_targets = users  # deleting an RCASP requires deleting its CryptoUsers
        if not rcasp_targeted and not user_targets:
            continue
        new_body = etree.SubElement(out, C + "CARFBody")
        if rcasp is not None:
            el = copy.deepcopy(rcasp.element)
            if rcasp_targeted:
                _set_docspec(el, dele if delete else corr, make_id(), rcasp.doc_ref_id)
            elif not rcasp.doc_ref_id:
                raise CorrectionError(
                    f"the RCASP in CARFBody {i + 1} has no DocSpec/DocRefId, so it cannot be "
                    "resent with the corrected CryptoUsers" + _INVALID_PRIOR
                )
            else:
                _set_docspec(el, resend, rcasp.doc_ref_id, None)
            new_body.append(el)
        for u in user_targets:
            el = copy.deepcopy(u.element)
            _set_docspec(el, dele if delete else corr, make_id(), u.doc_ref_id)
            new_body.append(el)
    etree.indent(out, space="  ")
    return etree.tostring(out, xml_declaration=True, encoding="UTF-8", pretty_print=True)
