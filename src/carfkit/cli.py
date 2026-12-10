"""Command line interface: ``carfkit validate | build | to-json | new-correction | ...``."""

from __future__ import annotations

import argparse
import glob
import json
import os
import sys
from pathlib import Path

from lxml import etree

from . import __version__
from .builder import to_xml
from .correction import CorrectionError, new_correction
from .export import message_to_dict, write_transactions_csv
from .formats import to_github_annotations, to_sarif
from .history import History, HistoryError
from .inputs import InputError, input_schema, load_input, schema_url
from .models import CARFMessage
from .parse import ParseError, parse_xml
from .rules import RULES
from .schema import (
    OFFICIAL_PAGE_URL,
    SchemaError,
    default_schema_dir,
    fetch_schema,
    install_from_path,
    verify_dir,
)
from .validate import Report, validate

ISSUES_URL = "https://github.com/Xeltic69/carfkit/issues"
DISCLAIMER = "carfkit is not tax or legal advice; national authorities may add rules."


def _print_summary(report: Report, out) -> None:
    status = "VALID" if report.ok else "INVALID"
    print(
        f"{report.source}: {status} ({len(report.errors)} errors, {len(report.warnings)} warnings)",
        file=out,
    )


def _print_report(report: Report, out) -> None:
    _print_summary(report, out)
    for f in report.findings:
        loc = f.path or ""
        if f.line:
            loc += f" (line {f.line})"
        code = f" [OECD {f.oecd_code}]" if f.oecd_code else ""
        print(f"  {f.severity.upper():7} {f.rule_id}{code} {loc}", file=out)
        print(f"          {f.message}", file=out)


class UsageError(Exception):
    """Bad arguments or unreadable input files (exit code 2)."""


def _require_files(paths: list[str]) -> None:
    for p in paths:
        if Path(p).is_dir():
            raise UsageError(f"expected a file, got a directory: {p}")
        if not Path(p).is_file():
            raise UsageError(f"file not found: {p}")


# Directories that are never searched when a directory argument is expanded
# (name match, case-insensitive); hidden directories (".git", ".venv", ...) are skipped too.
_SKIP_DIRS = {"node_modules", "venv", "env", "__pycache__", "site-packages"}


def _xml_files_below(root: Path) -> list[str]:
    found: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(
            d for d in dirnames if not d.startswith(".") and d.lower() not in _SKIP_DIRS
        )
        found.extend(os.path.join(dirpath, f) for f in filenames if f.lower().endswith(".xml"))
    return sorted(found)


def _expand_inputs(patterns: list[str]) -> list[str]:
    """Expand directories (all ``*.xml``/``*.XML`` below them) and wildcard patterns.

    The shell does not expand wildcards on Windows (cmd, PowerShell) and does not
    when a pattern is quoted, e.g. in CI configuration or pre-commit. Hidden
    directories, ``node_modules``, virtualenvs and similar are not searched.
    The result keeps the order of the arguments and has no duplicates.
    """
    out: list[str] = []
    for pat in patterns:
        path = Path(pat)
        if path.is_dir():
            found = _xml_files_below(path)
            if not found:
                raise UsageError(f"no .xml files in directory: {pat}")
            out.extend(found)
        elif not path.exists() and any(c in pat for c in "*?["):
            found = sorted(p for p in glob.glob(pat, recursive=True) if Path(p).is_file())
            if not found:
                raise UsageError(f"no files match: {pat}")
            out.extend(found)
        else:
            out.append(pat)
    seen: set[str] = set()
    unique: list[str] = []
    for p in out:
        key = os.path.normcase(os.path.abspath(p))
        if key not in seen:
            seen.add(key)
            unique.append(p)
    return unique


def _cmd_validate(args: argparse.Namespace) -> int:
    args.files = _expand_inputs(args.files)
    args.prior = _expand_inputs(args.prior)
    _require_files(args.prior + args.files)
    history = History.from_files([Path(p) for p in args.prior]) if args.prior else None
    reports = [
        validate(
            Path(f),
            context=args.context,
            environment=args.env,
            history=history,
            xsd=not args.no_xsd,
            schema_dir=args.schema_dir,
        )
        for f in args.files
    ]
    fmt = "json" if args.json else (args.format or "text")
    if fmt == "json":
        payload = [r.to_dict() for r in reports]
        print(json.dumps(payload[0] if len(payload) == 1 else payload, indent=2))
    elif fmt == "sarif":
        print(to_sarif(reports))
    elif fmt == "github":
        annotations = to_github_annotations(reports)
        if annotations:
            print(annotations)
        for r in reports:
            _print_summary(r, sys.stdout)
    else:
        for r in reports:
            _print_report(r, sys.stdout)
    failed = any(not r.ok or (args.strict and r.warnings) for r in reports)
    return 1 if failed else 0


def _cmd_build(args: argparse.Namespace) -> int:
    _require_files([args.input] + ([args.transactions] if args.transactions else []))
    msg = load_input(args.input, transactions_csv=args.transactions)
    xml = to_xml(msg)
    if args.output == "-":
        sys.stdout.buffer.write(xml)
    else:
        Path(args.output).write_bytes(xml)
    if args.no_validate:
        return 0
    report = validate(xml, context=args.context, xsd=True, schema_dir=args.schema_dir)
    report.source = args.output
    _print_report(report, sys.stderr)
    return 0 if report.ok else 1


def _write_json(msg, output: str, transactions: str | None) -> None:
    """Write ``msg`` in the JSON input layout (+ optional transactions CSV)."""
    if transactions:
        rows = write_transactions_csv(msg, transactions)
        print(f"wrote {transactions}: {rows} transaction row(s)", file=sys.stderr)
    # "$schema" lets editors (VS Code, JetBrains) complete and check the file.
    data = {"$schema": schema_url(__version__)}
    data.update(message_to_dict(msg, inline_transactions=not transactions))
    text = json.dumps(data, indent=2, ensure_ascii=False)
    if output == "-":
        sys.stdout.write(text + "\n")
    else:
        with open(output, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text + "\n")


def _parse_with_notes(source: str | bytes) -> CARFMessage:
    """parse_xml() that prints content the model does not carry as ``note:`` lines."""
    notes: list[str] = []
    msg = parse_xml(source, notes)
    for note in notes:
        print(f"note: {note}", file=sys.stderr)
    return msg


def _cmd_to_json(args: argparse.Namespace) -> int:
    _require_files([args.input])
    msg = _parse_with_notes(args.input)
    _write_json(msg, args.output, args.transactions)
    if args.output != "-":
        print(f"wrote {args.output}; rebuild with: carfkit build {args.output}", file=sys.stderr)
    return 0


def _cmd_correction(args: argparse.Namespace) -> int:
    _require_files([args.prior])
    xml = new_correction(args.prior, args.doc_ref_id, delete=args.delete)
    if args.json:
        _write_json(_parse_with_notes(xml), args.output, None)
        if args.output != "-":
            print(f"wrote {args.output}: edit it, then carfkit build it", file=sys.stderr)
        return 0
    if args.output == "-":
        sys.stdout.buffer.write(xml)
    else:
        Path(args.output).write_bytes(xml)
        action = (
            "deletion" if args.delete else "correction (edit the copied records before sending)"
        )
        print(f"wrote {args.output}: {action}", file=sys.stderr)
    return 0


def _cmd_schema(args: argparse.Namespace) -> int:
    target = Path(args.schema_dir) if args.schema_dir else default_schema_dir()
    try:
        if args.action == "fetch":
            path = fetch_schema(target, use_mirrors=not args.official_only)
            print(f"CARF XML Schema v1.5 verified and stored in {path}")
        elif args.action == "install":
            if not args.path:
                print("error: schema install needs a ZIP file or directory", file=sys.stderr)
                return 2
            path = install_from_path(Path(args.path), target)
            print(f"CARF XML Schema v1.5 verified and stored in {path}")
        else:
            problems = verify_dir(target)
            print(f"schema dir: {target}")
            print(
                "status: OK (SHA-256 verified)"
                if not problems
                else "status: " + "; ".join(problems)
            )
            print(f"official source: {OFFICIAL_PAGE_URL}")
            # Exit 3 like every other command when the XSD is not available.
            return 3 if problems else 0
    except SchemaError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 3
    return 0


def _cmd_rules(args: argparse.Namespace) -> int:
    rows = [r.__dict__ for r, _ in RULES]
    if args.json:
        print(json.dumps(rows, indent=2))
        return 0
    for r, _ in RULES:
        flags = []
        if r.oecd_code:
            flags.append(f"OECD {r.oecd_code}")
        if r.scope != "all":
            flags.append(f"{r.scope} only")
        if r.needs_history:
            flags.append("needs --prior")
        if r.domestic_severity:
            flags.append(f"{r.domestic_severity} in domestic context")
        extra = f" ({', '.join(flags)})" if flags else ""
        print(f"{r.id} [{r.severity}]{extra}: {r.title}\n    ref: {r.reference}")
    return 0


def _cmd_input_schema(args: argparse.Namespace) -> int:
    text = json.dumps(input_schema(), indent=2, ensure_ascii=False) + "\n"
    if args.output == "-":
        sys.stdout.write(text)
    else:
        with open(args.output, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        print(f"wrote {args.output}", file=sys.stderr)
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="carfkit",
        description="Build and validate OECD CARF (DAC8) XML v1.5 files. " + DISCLAIMER,
        epilog="exit codes: 0 = OK (valid), 1 = validation errors (or warnings with --strict), "
        "2 = usage, input or file errors, 3 = CARF XSD not available, "
        "4 = internal error (a bug in carfkit; please report it)",
    )
    p.add_argument("--version", action="version", version=f"carfkit {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    v = sub.add_parser("validate", help="validate CARF XML files (XSD + business rules)")
    v.add_argument(
        "files",
        nargs="+",
        help="CARF XML file(s); directories (all *.xml below) and wildcards are expanded",
    )
    fmt_group = v.add_mutually_exclusive_group()
    fmt_group.add_argument("--json", action="store_true", help="same as --format json")
    fmt_group.add_argument(
        "--format",
        choices=("text", "json", "github", "sarif"),
        default=None,  # None (not "text") so that an explicit "--format text" conflicts with --json
        help="output: text (default), json, github (GitHub Actions annotations), "
        "sarif (SARIF 2.1.0, e.g. for code scanning)",
    )
    v.add_argument(
        "--context",
        choices=("domestic", "exchange"),
        default="domestic",
        help="domestic = RCASP report to its tax administration (default); "
        "exchange = competent-authority exchange (adds data-sorting rules)",
    )
    v.add_argument("--env", choices=("production", "test"), help="check OECD10-13 test codes")
    v.add_argument(
        "--prior",
        action="append",
        default=[],
        metavar="FILE",
        help="earlier message(s), oldest first (wildcards allowed); enables "
        "cross-message correction rules",
    )
    v.add_argument("--no-xsd", action="store_true", help="skip XSD validation")
    v.add_argument("--strict", action="store_true", help="exit 1 on warnings too")
    v.add_argument("--schema-dir", help="directory with the verified CARF XSD files")
    v.set_defaults(func=_cmd_validate)

    b = sub.add_parser("build", help="build CARF XML from the JSON (+CSV) input layout")
    b.add_argument("input", help="input JSON file (see docs/input-format.md)")
    b.add_argument("-o", "--output", required=True, help="output XML file or - for stdout")
    b.add_argument("--transactions", help="optional transactions CSV")
    b.add_argument("--context", choices=("domestic", "exchange"), default="domestic")
    b.add_argument("--no-validate", action="store_true", help="do not validate the result")
    b.add_argument("--schema-dir", help="directory with the verified CARF XSD files")
    b.set_defaults(func=_cmd_build)

    j = sub.add_parser(
        "to-json",
        help="convert CARF XML into the editable JSON (+CSV) input layout of 'build'",
        description="Convert a CARF XML message into the JSON input layout "
        "(docs/input-format.md). 'carfkit build' turns it back into the same XML. "
        "Content outside the layout (Nationality, CorrMessageRefId) is reported on stderr.",
    )
    j.add_argument("input", help="CARF XML file")
    j.add_argument("-o", "--output", required=True, help="output JSON file or - for stdout")
    j.add_argument("--transactions", help="write transactions to this CSV instead of inline")
    j.set_defaults(func=_cmd_to_json)

    c = sub.add_parser(
        "new-correction", help="create a CARF702 correction/deletion of records in a prior message"
    )
    c.add_argument("prior", help="latest message that contains the records")
    c.add_argument("--doc-ref-id", action="append", required=True, help="DocRefId to correct")
    c.add_argument("--delete", action="store_true", help="delete (OECD3) instead of correct")
    c.add_argument("-o", "--output", required=True, help="output file or - for stdout")
    c.add_argument(
        "--json", action="store_true", help="write the JSON input layout instead of XML, to edit"
    )
    c.set_defaults(func=_cmd_correction)

    s = sub.add_parser("schema", help="download/install/check the official CARF XSD v1.5")
    s.add_argument("action", choices=("fetch", "install", "info"))
    s.add_argument("path", nargs="?", help="ZIP or directory for 'install'")
    s.add_argument("--schema-dir", help="target directory (default: user cache)")
    s.add_argument("--official-only", action="store_true", help="do not use mirrors")
    s.set_defaults(func=_cmd_schema)

    i = sub.add_parser(
        "input-schema",
        help="print the JSON Schema of the build input (for editors and pre-checks)",
        description="JSON Schema (draft 2020-12) of the JSON input layout of 'carfkit build'. "
        'Add "$schema": "<URL or path>" to an input file for completion in VS Code / '
        "JetBrains; 'carfkit to-json' writes it.",
    )
    i.add_argument("-o", "--output", default="-", help="output file (default: stdout)")
    i.set_defaults(func=_cmd_input_schema)

    r = sub.add_parser("rules", help="list business rules with IDs and references")
    r.add_argument("--json", action="store_true")
    r.set_defaults(func=_cmd_rules)
    return p


def _make_output_safe() -> None:
    """Never crash with UnicodeEncodeError on a console/pipe whose encoding (e.g. cp1252)
    cannot represent the message text: unencodable characters become backslash escapes."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(errors="backslashreplace")
            except (OSError, ValueError):  # pragma: no cover - closed/odd streams
                pass


def main(argv: list[str] | None = None) -> int:
    _make_output_safe()
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except SchemaError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 3
    except InputError as exc:
        print(f"error: invalid input: {exc}", file=sys.stderr)
        return 2
    except (UsageError, CorrectionError, ParseError, HistoryError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except etree.XMLSyntaxError as exc:
        hint = ""
        if "Excessive depth" in str(exc):
            # libxml2's default limit; a CARF message is nested about 10 levels deep.
            hint = " (elements are nested more than 256 levels deep; this is not a CARF message)"
        print(f"error: cannot parse XML: {exc}{hint}", file=sys.stderr)
        return 2
    except OSError as exc:
        where = f"{exc.filename}: " if exc.filename else ""
        print(f"error: {where}{exc.strerror or exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 130
    except Exception as exc:  # last resort, so a crash never looks like exit 1
        if os.environ.get("CARFKIT_DEBUG"):
            raise
        print(
            f"internal error: {type(exc).__name__}: {exc}\n"
            f"This is a bug in carfkit {__version__}. Please report it with the command and, "
            f"if possible, a minimal input: {ISSUES_URL} (set CARFKIT_DEBUG=1 for the traceback)",
            file=sys.stderr,
        )
        return 4


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
