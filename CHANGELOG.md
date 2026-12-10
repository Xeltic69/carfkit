# Changelog

All notable changes are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow SemVer.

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
