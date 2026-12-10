"""State of previously sent records, rebuilt from earlier CARF messages.

Pass the earlier messages (oldest first) to :class:`History` to enable the
cross-message rules: MessageRefId/DocRefId reuse, unknown or stale CorrDocRefId,
resend checks and RCASP deletion with live CryptoUsers.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from lxml import etree

from .models import NS_CARF
from .rules import CORR, DELETE, NEW, RESEND, Context

# Same safety settings as validate/parse: no DTD entity expansion, no network access.
_PARSER = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=True)


class HistoryError(ValueError):
    """An earlier (``--prior``) message cannot be used: not well-formed, not CARF, ..."""


def check_prior_root(root: etree._Element, source: str = "prior message") -> None:
    """Raise :class:`HistoryError` unless ``root`` can serve as an earlier CARF message.

    A wrong file passed as history (a CRS/FATCA report, any other XML) would otherwise
    give an empty history, and the cross-message rules would pass without checking.
    """
    expected = f"{{{NS_CARF}}}CARF_OECD"
    if root.tag != expected:
        raise HistoryError(f"{source}: root element is {root.tag!s}, expected {expected}")
    for ent in root.iter(etree.Entity):
        raise HistoryError(
            f"{source}: entity reference {ent.text} (line {ent.sourceline}) is not supported "
            "(DTD entities are not expanded); write the text itself"
        )
    if not root.findtext(f"{{{NS_CARF}}}MessageSpec/{{{NS_CARF}}}MessageRefId", "").strip():
        raise HistoryError(f"{source}: MessageSpec/MessageRefId is missing or empty")


@dataclass
class HistRecord:
    doc_ref_id: str
    kind: str
    status: str  # "live" | "superseded" | "deleted"
    reporting_period: str
    message_ref_id: str
    rcasp_key: str  # DocRefId of the first version of the RCASP this record belongs to


@dataclass
class History:
    message_ref_ids: set[str] = field(default_factory=set)
    records: dict[str, HistRecord] = field(default_factory=dict)

    @classmethod
    def from_files(cls, paths: list[Path]) -> History:
        """Rebuild the state from earlier message files, oldest first.

        Raises :class:`HistoryError` for a file that is not well-formed XML or not a
        usable CARF message, and ``OSError`` for file access errors.
        """
        hist = cls()
        for p in paths:
            try:
                root = etree.parse(str(p), _PARSER).getroot()
            except etree.XMLSyntaxError as exc:
                raise HistoryError(f"prior message {p}: not well-formed XML: {exc.msg}") from exc
            check_prior_root(root, f"prior message {p}")
            hist.add(root)
        return hist

    def _key(self, doc_ref_id: str) -> str:
        rec = self.records.get(doc_ref_id)
        return rec.rcasp_key if rec else doc_ref_id

    def add(self, root: etree._Element) -> None:
        """Apply one earlier message to the state."""
        ctx = Context(root)
        self.message_ref_ids.add(ctx.message_ref_id)
        rcasp_key_by_body: dict[int, str] = {}
        for r in ctx.records:
            if r.kind != "RCASP":
                continue
            if r.doc_type_indic in RESEND:
                key = self._key(r.doc_ref_id)
            elif r.doc_type_indic in CORR | DELETE and r.corr_doc_ref_id:
                key = self._key(r.corr_doc_ref_id)
            else:
                key = r.doc_ref_id
            rcasp_key_by_body[r.body_index] = key
        for r in ctx.records:
            if r.doc_type_indic in RESEND:
                continue
            target = self.records.get(r.corr_doc_ref_id or "")
            if r.kind == "RCASP":
                key = rcasp_key_by_body.get(r.body_index, r.doc_ref_id)
            elif target is not None:
                key = target.rcasp_key
            else:
                key = rcasp_key_by_body.get(r.body_index, "")
            status = "live"
            if r.doc_type_indic in CORR and target:
                target.status = "superseded"
            elif r.doc_type_indic in DELETE:
                if target:
                    target.status = "deleted"
                status = "deleted"
            elif r.doc_type_indic not in NEW | CORR:
                continue
            self.records[r.doc_ref_id] = HistRecord(
                r.doc_ref_id, r.kind, status, ctx.reporting_period_text, ctx.message_ref_id, key
            )

    def live_users_of(self, rcasp_doc_ref_id: str) -> list[str]:
        """DocRefIds of live CryptoUsers records belonging to the given RCASP record."""
        key = self._key(rcasp_doc_ref_id)
        return [
            r.doc_ref_id
            for r in self.records.values()
            if r.kind == "CryptoUsers" and r.status == "live" and r.rcasp_key == key
        ]
