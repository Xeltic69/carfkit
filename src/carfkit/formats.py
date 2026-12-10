"""Machine formats for validation reports: GitHub Actions annotations and SARIF 2.1.0."""

from __future__ import annotations

import json
import os
from pathlib import Path, PurePosixPath
from urllib.parse import quote

from . import __version__
from .rules import RULES
from .validate import Report

SARIF_SCHEMA = "https://json.schemastore.org/sarif-2.1.0.json"
INFORMATION_URI = "https://github.com/Xeltic69/carfkit"


def _escape_data(text: str) -> str:
    # GitHub workflow-command escaping of the message part.
    return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def _escape_property(text: str) -> str:
    return _escape_data(text).replace(":", "%3A").replace(",", "%2C")


def _workspace_path(source: str) -> str:
    """Forward-slash path, relative to the current directory where possible.

    GitHub (annotations and code scanning) resolves ``file`` / ``artifactLocation.uri``
    against the repository workspace, so an absolute path inside the current
    directory is made relative. Paths elsewhere stay absolute.
    """
    if source.startswith("<"):  # "<bytes>"
        return source
    path = Path(source.replace("\\", "/"))
    if path.is_absolute():
        try:
            path = path.resolve().relative_to(Path(os.getcwd()).resolve())
        except (ValueError, OSError):
            return path.as_posix()
    return path.as_posix()


def _artifact_uri(source: str) -> str:
    """SARIF ``artifactLocation.uri``: a percent-encoded URI reference (RFC 3986).

    Relative to the current directory when possible, otherwise a ``file:`` URI
    (so ``C:`` is never mistaken for a URI scheme).
    """
    rel = _workspace_path(source)
    if source.startswith("<"):
        return quote(rel)
    if Path(rel).is_absolute() or PurePosixPath(rel).is_absolute() or ":" in rel.split("/")[0]:
        try:
            return Path(source).resolve().as_uri()
        except (ValueError, OSError):
            return quote(rel)
    return quote(rel, safe="/")


def to_github_annotations(reports: list[Report]) -> str:
    """One ``::error``/``::warning`` workflow command per finding (shown inline in CI)."""
    lines = []
    for report in reports:
        for f in report.findings:
            props = [f"file={_escape_property(_workspace_path(report.source))}"]
            if f.line:
                props.append(f"line={f.line}")
            title = f.rule_id + (f" [OECD {f.oecd_code}]" if f.oecd_code else "")
            props.append(f"title={_escape_property(title)}")
            text = f.message + (f" ({f.path})" if f.path else "")
            lines.append(f"::{f.severity} {','.join(props)}::{_escape_data(text)}")
    return "\n".join(lines)


def to_sarif(reports: list[Report]) -> str:
    """SARIF 2.1.0 log (for GitHub code scanning and other SARIF consumers)."""
    rules = [
        {
            "id": r.id,
            "name": r.id,
            "shortDescription": {"text": r.title},
            "helpUri": INFORMATION_URI + "/blob/main/docs/rules.md",
            "properties": {"reference": r.reference, "oecdCode": r.oecd_code},
        }
        for r, _ in RULES
    ]
    rules.insert(
        0,
        {
            "id": "XSD",
            "name": "XSD",
            "shortDescription": {"text": "Schema validation against CARFXML_v1.5.xsd"},
        },
    )
    rules.insert(
        0,
        {
            "id": "XML",
            "name": "XML",
            "shortDescription": {
                "text": "Not well-formed XML, or the root element is not CARF_OECD"
            },
        },
    )
    results = []
    for report in reports:
        for f in report.findings:
            location: dict = {"artifactLocation": {"uri": _artifact_uri(report.source)}}
            if f.line:
                location = {"physicalLocation": {**location, "region": {"startLine": f.line}}}
            else:
                location = {"physicalLocation": location}
            if f.path:
                location["logicalLocations"] = [{"fullyQualifiedName": f.path}]
            results.append(
                {
                    "ruleId": f.rule_id,
                    "level": "error" if f.severity == "error" else "warning",
                    "message": {"text": f.message},
                    "locations": [location],
                }
            )
    log = {
        "$schema": SARIF_SCHEMA,
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "carfkit",
                        "version": __version__,
                        "informationUri": INFORMATION_URI,
                        "rules": rules,
                    }
                },
                "results": results,
            }
        ],
    }
    return json.dumps(log, indent=2)
