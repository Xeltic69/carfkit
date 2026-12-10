# Changelog

All notable changes are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow SemVer.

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
