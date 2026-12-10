# Business rules

Generated from `carfkit.rules` (`python scripts/make_rules_doc.py`; also `carfkit rules`).

UG = OECD CARF XML Schema User Guide (July 2025, v1.5). SM = OECD CARF Status Message
XML Schema User Guide (June 2025). *OECD code* = matching status-message error code.
Scope `exchange` = only with `--context exchange`. *History* = needs `--prior` files.
MSG-001/DOC-003: the OECD identifier composition is stated for exchanges between tax
administrations, so carfkit reports it as a warning in the default domestic context.
`lint` rules are carfkit sanity checks not stated in the OECD texts (warnings only).

Schema validation findings use the ID `XSD` (OECD 50007); malformed XML uses `XML`.

| ID | Severity | OECD code | Scope | History | Rule | Reference |
|---|---|---|---|---|---|---|
| MSG-001 | error (warning in domestic context) | 50008 | all |  | MessageRefId must start with sending country, reporting year, receiving country | UG I MessageRefID; UG Corrections 'Uniqueness of MessageRefID and DocRefID'; SM II.8 |
| MSG-002 | error | 50009 | all | yes | MessageRefId must not have been used by an earlier message | UG Corrections 'Uniqueness of MessageRefID and DocRefID'; SM II.9 |
| MSG-003 | error | 80015 | all |  | CARFBody can be omitted only for nil reports (CARF703) | UG I MessageTypeIndic; SM IIIb |
| MSG-004 | error |  | all |  | A nil report (CARF703) must not contain CryptoUsers | UG I MessageTypeIndic (CARF703 cases a and b) |
| MSG-005 | warning |  | all |  | ReportingPeriod should be the last day of the reporting period (normally 31 December) | UG I ReportingPeriod |
| MSG-006 | error | 50010/50011 | all |  | Test (OECD10-13) and production (OECD0-3) records must not be mixed; environment must match | UG Corrections DocTypeIndic; SM II.10, II.11 |
| MSG-007 | error | 60011 | all |  | New-data messages (CARF701) need CryptoUsers unless the RCASP reports OtherNexus | UG IV Crypto Users; SM IIIa |
| DOC-001 | error | 80000 | all |  | DocRefId must be unique within the message | UG Corrections DocRefID; SM IIIb |
| DOC-002 | error | 80000 | all | yes | DocRefId must not have been used in an earlier message | UG Corrections 'Uniqueness of MessageRefID and DocRefID'; SM IIIb |
| DOC-003 | error (warning in domestic context) | 80001 | all |  | DocRefId must start with sending country and reporting year, then a unique id | UG Corrections 'Uniqueness of MessageRefID and DocRefID'; SM IIIb |
| DOC-004 | error | 80004 | all |  | New data (OECD1) must not carry a CorrDocRefId | UG Corrections CorrDocRefID; SM IIIb |
| DOC-005 | error | 80005 | all |  | Corrections (OECD2) and deletions (OECD3) must carry a CorrDocRefId | UG Corrections CorrDocRefID; SM IIIb |
| DOC-006 | error | 80006 | all |  | CorrMessageRefId is forbidden in DocSpec | SM IIIb |
| DOC-007 | error | 80008 | all |  | The resend option (OECD0) may only be used for the RCASP element | UG Corrections DocTypeIndic; SM IIIb |
| DOC-008 | error | 80010 | all |  | DocTypeIndic must fit MessageTypeIndic; new and corrected records must not be mixed | UG I MessageTypeIndic; UG Corrections DocTypeIndic; SM IIIb |
| DOC-009 | error |  | all |  | RCASP/CryptoUsers DocTypeIndic combination not permitted in a correction message | UG Corrections, table 'Combinations of DocTypeIndic for the correctable elements' |
| DOC-010 | error | 80009 | all |  | An RCASP cannot be deleted without deleting all its CryptoUsers | UG Corrections DocTypeIndic; SM IIIb |
| DOC-011 | error | 80011 | all |  | The same record cannot be corrected or deleted twice in one message | SM IIIb |
| DOC-012 | error | 80002 | all | yes | CorrDocRefId refers to an unknown record | UG Corrections CorrDocRefID; SM IIIb |
| DOC-013 | error | 80003 | all | yes | CorrDocRefId must refer to the latest version of the record | UG Corrections CorrDocRefID ('must always refer to the latest reference'); SM IIIb |
| DOC-014 | error | 80012 | all | yes | A corrected or resent record must belong to the same ReportingPeriod | SM IIIb ('A message must not contain data for two different Reporting Periods') |
| DOC-015 | error | 80013/80014 | all | yes | Resend (OECD0) must use the DocRefId of an RCASP that was already sent and is valid | UG Corrections DocTypeIndic; SM IIIb |
| PTY-001 | error | 60008 | all |  | A TIN flagged unknown must have the value NOTIN | UG II TIN; SM IIIa |
| PTY-002 | error |  | all |  | TIN value NOTIN requires unknown="true" | UG II TIN, UG III TIN Type |
| PTY-003 | error |  | all |  | When more than one TIN is provided, none may be flagged unknown | UG II TIN, UG III TIN Type |
| PTY-004 | warning |  | all |  | TIN issuedBy should be provided unless the TIN is flagged unknown | UG II TIN issuedBy |
| PTY-005 | error |  | all |  | Nationality is not to be provided under CARF | UG III Nationality |
| PTY-006 | error | 60007 | all |  | BirthDate must be between 1900-01-01 and the end of the ReportingPeriod | UG III Birth Info; SM IIIa |
| PTY-007 | error | 60009 | all |  | An individual RCASP must have BirthDate 1900-01-01 | UG III Birth Info (BirthDate default for individual RCASPs); SM IIIa |
| PTY-008 | error | 60002 | all |  | ControllingPerson must be omitted when the Crypto-Asset User is an individual | UG IV Controlling Person; SM IIIa |
| PTY-009 | error | 60003 | exchange |  | Individual users and controlling persons: a ResCountryCode must match ReceivingCountry | SM IIIa (verify data sorting) |
| PTY-010 | error | 60004 | exchange |  | Entity users: entity or a controlling person must be resident in ReceivingCountry | SM IIIa (verify data sorting); UG IV Controlling Person |
| PTY-011 | error | 60005 | all |  | RCASP ResCountryCode must match TransmittingCountry | UG II/III ResCountryCode (RCASP nexus jurisdiction); SM IIIa |
| RCP-001 | error |  | all |  | RCASP Nexus must be provided | UG IV Nexus ('One of the seven following values must be selected') |
| RCP-002 | error | 60006 | exchange |  | OtherNexus ResCountryCode must match ReceivingCountry | SM IIIa |
| RCP-003 | error | 60010 | all |  | OtherNexus must be equal or inferior to Nexus, or CARF906 | SM IIIa (Value of Other Nexus); UG IV Other Nexus |
| TRX-001 | error | 60001 | all |  | Amount must be greater than or equal to zero | SM IIIa (Amount) |
| TRX-002 | error |  | all |  | Amount must have exactly two fractional digits (e.g. 1000.00) | UG IV Relevant Transactions, Amount |
| TRX-003 | warning |  | all |  | NumberofUnits should have at most six decimal places | UG IV Relevant Transactions, NumberofUnits |
| TRX-004 | warning (lint) |  | all |  | NumberofTransactions and NumberofUnits should not be negative | carfkit lint (aggregate counts; not stated in UG) |
| TRX-005 | warning (lint) |  | all |  | Same asset/category/type reported twice for one user (should be one aggregate) | carfkit lint; UG IV Relevant Transactions (aggregate values per Relevant Crypto-Asset) |
| TRX-006 | warning (lint) |  | all |  | Zero NumberofTransactions with non-zero Amount or units | carfkit lint (aggregate consistency; not stated in UG) |
