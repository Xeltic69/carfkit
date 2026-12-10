"""Regenerate docs/rules.md from carfkit.rules.RULES. Run: python scripts/make_rules_doc.py"""

from pathlib import Path

from carfkit.rules import RULES

lines = [
    "# Business rules",
    "",
    "Generated from `carfkit.rules` (`python scripts/make_rules_doc.py`; also `carfkit rules`).",
    "",
    "UG = OECD CARF XML Schema User Guide (July 2025, v1.5). SM = OECD CARF Status Message",
    "XML Schema User Guide (June 2025). *OECD code* = matching status-message error code.",
    "Scope `exchange` = only with `--context exchange`. *History* = needs `--prior` files.",
    "MSG-001/DOC-003: the OECD identifier composition is stated for exchanges between tax",
    "administrations, so carfkit reports it as a warning in the default domestic context.",
    "`lint` rules are carfkit sanity checks not stated in the OECD texts (warnings only).",
    "",
    "Schema validation findings use the ID `XSD` (OECD 50007); malformed XML uses `XML`.",
    "",
    "| ID | Severity | OECD code | Scope | History | Rule | Reference |",
    "|---|---|---|---|---|---|---|",
]
for r, _ in RULES:
    sev = r.severity + (" (lint)" if r.lint else "")
    if r.domestic_severity:
        sev += f" ({r.domestic_severity} in domestic context)"
    hist = "yes" if r.needs_history else ""
    lines.append(
        f"| {r.id} | {sev} | {r.oecd_code or ''} | {r.scope} | {hist} | {r.title} | {r.reference} |"
    )
out = Path(__file__).resolve().parent.parent / "docs" / "rules.md"
out.write_text("\n".join(lines) + "\n", encoding="utf-8")
print(f"wrote {out}")
