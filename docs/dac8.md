# Does EU DAC8 use the OECD CARF XML Schema?

**Short answer (as researched on 2026-12-10): yes.** DAC8 reporting uses the OECD
CARF XML Schema v1.5 directly; the EU-specific elements are built into the OECD
schema itself. Member states may add stricter national checks or schemas on top.

Evidence:

1. **The OECD schema carries the EU elements.** The OECD *CARF XML Schema User
   Guide for Tax Administrations* (July 2025, v1.5) marks elements as
   "[EU-Specific]": the `IIN` (Individual Identification Number) element in
   Organisation and Person Party types, and the Nexus values `CARF906`
   ("Authorisation": reporting in the EU Member State where the RCASP is
   authorised under Regulation (EU) 2023/1114, MiCA) and `CARF907` ("Remote
   Services": non-authorised RCASP reporting in the Member State of single
   registration). There is no separate EU namespace.
   Source: <https://www.oecd.org/en/publications/crypto-asset-reporting-framework-xml-schema-july-2025_6e60235b-en.html>
   (PDF: <https://www.oecd.org/content/dam/oecd/en/publications/reports/2025/07/crypto-asset-reporting-framework-xml-schema-july-2025_d1f81247/6e60235b-en.pdf>), sections II, III and IV (Nexus).
2. **France (DGFiP)**, "Cahier des charges CARF/DAC8" v1.1: a CARF/DAC8 file must
   comply with the OECD user guide and with DGFiP-specific management rules; DGFiP
   applies "a more restrictive XSD than the CARF standard" for collection, and
   points to the OECD July 2025 schema. Element names use the `carf:` namespace
   (`carf:ReportingPeriod`, `carf:NumberofUnits`, ...). Source:
   <https://www.impots.gouv.fr/sites/default/files/media/1_metier/3_partenaire/tiers_declarants/cdc_td_bilateral/cdc-carf-dac8_v.1.1.pdf>
3. **Estonia (EMTA)** states that DAC8/CARF data is reported using the OECD CARF XML
   schema user guide. Source:
   <https://www.emta.ee/en/business-client/taxes-and-payment/tax-returns-exchange-information/tax-information-exchange/crypto-asset-tax-reporting-dac8carf>
4. **Germany**: secondary sources report that the BMF letter of 14 January 2026
   for the KStTG (German DAC8 implementation) refers to CARF XML 1.5 (not verified
   against the BMF letter itself).
5. **Directive (EU) 2023/2226** (DAC8), Art. 20(5) as amended, empowers the
   Commission to adopt the standard computerised form by implementing act; the
   implementing act itself was **not located** in this research. Source:
   <https://eur-lex.europa.eu/eli/dir/2023/2226/oj/eng>

Practical consequence: carfkit validates the common OECD/EU layer. Check your
member state's technical specification for extra rules (stricter field
requirements, identifiers such as `SendingEntityIN`, test/production procedures,
transmission channel). Liechtenstein (CARF, not DAC8) publishes a similar national
"XML-Zusatzspezifikation CARF (XML-Schema v1.5)".
