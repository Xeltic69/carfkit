"""Validate a CARF XML message: XSD (CARF v1.5) plus business rules."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from lxml import etree

from .history import History
from .models import NS_CARF
from .rules import Context, Finding, run_rules, xpath_of
from .schema import load_schema


@dataclass
class Report:
    source: str
    findings: list[Finding] = field(default_factory=list)
    xsd_checked: bool = False

    @property
    def errors(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == "error"]

    @property
    def warnings(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == "warning"]

    @property
    def ok(self) -> bool:
        return not self.errors

    def to_dict(self) -> dict:
        return {
            "source": self.source,
            "valid": self.ok,
            "xsd_checked": self.xsd_checked,
            "errors": len(self.errors),
            "warnings": len(self.warnings),
            "findings": [f.to_dict() for f in self.findings],
        }


_PARSER = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=True)


def _xsd_findings(tree: etree._ElementTree, schema: etree.XMLSchema) -> list[Finding]:
    out = []
    schema.validate(tree)
    for entry in schema.error_log:
        path = entry.path
        try:
            nodes = tree.xpath(entry.path) if entry.path else []
            if nodes and isinstance(nodes[0], etree._Element):
                path = xpath_of(nodes[0])
        except etree.XPathError:
            pass
        out.append(
            Finding(
                rule_id="XSD",
                severity="error",
                message=entry.message,
                path=path,
                line=entry.line,
                oecd_code="50007",
                reference="CARFXML_v1.5.xsd; SM II.7 (Failed Schema Validation)",
            )
        )
    return out


def validate(
    source: str | Path | bytes,
    *,
    context: str = "domestic",
    environment: str | None = None,
    history: History | None = None,
    schema: etree.XMLSchema | None = None,
    xsd: bool = True,
    schema_dir: Path | None = None,
) -> Report:
    """Validate ``source`` (path or XML bytes).

    ``context``: "domestic" (RCASP -> its tax administration, the default) or
    "exchange" (competent authority to competent authority; enables the
    data-sorting rules that compare residence with ReceivingCountry).
    ``environment``: None, "production" or "test" (checks OECD10-13 usage).
    ``history``: earlier messages for cross-message correction rules.
    """
    name = "<bytes>" if isinstance(source, bytes) else str(source)
    report = Report(source=name)
    try:
        if isinstance(source, bytes):
            tree = etree.ElementTree(etree.fromstring(source, _PARSER))
        else:
            tree = etree.parse(str(source), _PARSER)
    except etree.XMLSyntaxError as exc:
        report.findings.append(
            Finding(
                "XML", "error", f"not well-formed XML: {exc}", line=exc.lineno, oecd_code="50007"
            )
        )
        return report
    root_name = f"{{{NS_CARF}}}CARF_OECD"
    if tree.getroot().tag != root_name:
        # One finding for a wrong root: the XSD would only add "No matching global
        # declaration" for the same cause, and without the XSD (--no-xsd) no rule
        # would match the document at all.
        report.findings.append(
            Finding(
                "XML",
                "error",
                f"root element is {tree.getroot().tag!s}, expected {root_name}",
                path=xpath_of(tree.getroot()),
                line=tree.getroot().sourceline,
                oecd_code="50007",
            )
        )
        return report
    for ent in tree.getroot().iter(etree.Entity):
        # Not expanded (resolve_entities=False); libxml2's XSD validator cannot handle
        # the unresolved reference ("Internal error in XML Schema validation").
        parent = ent.getparent()
        report.findings.append(
            Finding(
                "XML",
                "error",
                f"entity reference {ent.text} is not supported (DTD entities are not "
                "expanded); write the text itself",
                path=xpath_of(parent) if parent is not None else None,
                line=ent.sourceline,
                oecd_code="50007",
            )
        )
        return report
    if xsd:
        report.findings.extend(_xsd_findings(tree, schema or load_schema(schema_dir)))
        report.xsd_checked = True
    ctx = Context(tree.getroot(), context=context, environment=environment, history=history)
    report.findings.extend(run_rules(ctx))
    return report
