# Changelog

All notable changes are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow SemVer.

## [0.2.1] - 2026-12-10

### Fixed
- SARIF `artifactLocation.uri` is now a percent-encoded URI reference, relative to
  the current directory (`file:` URI outside it) instead of a raw, possibly
  absolute Windows path; the `file=` of `--format github` is workspace-relative.
- A wrong-root document with the XSD enabled produced two findings for one cause
  (XSD "no matching global declaration" plus the root-element error); it is now one.
- Directory arguments: overlapping inputs are de-duplicated, `*.XML` is found on
  case-sensitive file systems, hidden directories (`.venv`, `.git`), `node_modules`,
  `venv` and `site-packages` are not searched, and `--prior` expands wildcards and
  directories too.
- `--json` combined with `--format` is now an argument error (exit 2) instead of
  silently overriding the format.
- Text, github and sarif output no longer crash with `UnicodeEncodeError` when stdout
  is not UTF-8 (e.g. cp1252 on Windows); unencodable characters are backslash-escaped.
  (Pre-existing since 0.1.0.)

### Documentation
- Note on GitHub's limit of displayed annotations per step/job and on path handling.

## [0.2.0] - 2026-12-10

### Added
- `carfkit validate --format {text,json,github,sarif}`: GitHub Actions annotations
  and SARIF 2.1.0 output (`--json` still works).
- `carfkit validate` accepts directories (all `*.xml` below) and wildcard patterns,
  also where the shell does not expand them (Windows, quoted CI patterns).
- GitHub Action (`action.yml`, composite) and pre-commit hook
  (`.pre-commit-hooks.yaml`); see `docs/integrations.md`.
- Seeded mutation-fuzz tests for the validator.

### Fixed
- `NaN`, `sNaN` and `Infinity` in `Amount`/`NumberofUnits`/`NumberofTransactions`
  made rules TRX-001, TRX-004 (and others) fail with `InvalidOperation`; the
  XSD still reports them, the business rules now skip non-finite values.
- A well-formed XML file whose root element is not `CARF_OECD` in the CARF
  namespace (HTML, other schemas) passed with `--no-xsd`; it is now an `XML` error.

## [0.1.1] - 2026-12-10

### Fixed
- `carfkit build` no longer crashes on wrong JSON types or structure (lxml
  TypeError, KeyError): input is type-checked and errors name the field path
  (e.g. `$.message.transmitting_country: expected a string, got number`) or the
  CSV line; exit code 2. Invalid JSON and non-numeric CSV amounts are reported too.
- `carfkit validate nofile.xml` (and missing `--prior`, build input or correction
  files, unparsable prior XML) print a clean error and exit 2 instead of a
  traceback with exit 1. Exit codes are documented (0 OK, 1 invalid, 2 usage/IO,
  3 schema unavailable).

### Changed
- MSG-001 (MessageRefId composition) and DOC-003 (DocRefId composition) are
  warnings in the default domestic context and stay errors with
  `--context exchange`, because the user guide states them for exchanges between
  tax administrations.

## [0.1.0] - 2026-12-10

### Added
- Typed models and XML builder for OECD CARF XML Schema v1.5 (CARF / EU DAC8).
- JSON + CSV input layout and `carfkit build`.
- Validation: official XSD (downloaded on first use, SHA-256 pinned) plus 42
  business rules with stable IDs, OECD status-message codes, user-guide
  references and XPath locations; human and JSON output.
- Cross-message checks with `--prior` (DocRefId/MessageRefId reuse, unknown or
  stale CorrDocRefId, resend, RCASP deletion).
- `carfkit new-correction` for corrections/deletions of earlier records.
- 57 golden test vectors with a manifest, realistic example report.
