# Integrations

carfkit validates files the RCASP produces, so the natural places to run it are CI
(before a file is uploaded to a tax administration) and pre-commit.

## GitHub Action

```yaml
- uses: actions/checkout@v4
- uses: Xeltic69/carfkit@v0.2.0
  with:
    files: reports/            # files, directories (all *.xml below) or wildcards
    context: domestic          # or: exchange
    # env: production          # reject OECD10-13 test codes
    # prior: reports/2026-01.xml reports/2026-02.xml   # enables correction rules
    # strict: "true"           # warnings fail the step too
```

The action installs carfkit from the action's own checkout, downloads and
SHA-256-verifies the OECD XSD (`carfkit schema fetch`) and runs
`carfkit validate --format github`: every finding becomes an annotation on the run
(`::error file=...,line=...,title=RULE [OECD code]::message`). The step fails with
exit code 1 if there are errors (or warnings with `strict`). Inputs are passed to
the shell through environment variables, not interpolated into the script.

## pre-commit

```yaml
repos:
  - repo: https://github.com/Xeltic69/carfkit
    rev: v0.2.0
    hooks:
      - id: carfkit-validate
        files: ^reports/.*\.xml$     # restrict to your CARF files; the default matches every .xml
        args: [--context, domestic]
```

The XSD is downloaded on first use (cached per user, SHA-256 verified).

## GitHub code scanning (SARIF)

```bash
carfkit validate --format sarif reports/ > carfkit.sarif
```

Upload it with `github/codeql-action/upload-sarif`. Output follows SARIF 2.1.0
([OASIS](https://docs.oasis-open.org/sarif/sarif/v2.1.0/sarif-v2.1.0.html)): one
result per finding, `ruleId` = carfkit rule ID, `level` `error`/`warning`, the
physical location with the start line, and the XPath as logical location. Code
scanning only shows results for files in the repository.

## Output formats

| `--format` | use |
|---|---|
| `text` (default) | humans |
| `json` (or `--json`) | scripts; one object, or a list for several files |
| `github` | GitHub Actions annotations followed by one summary line per file |
| `sarif` | SARIF 2.1.0 log for all files |

Exit codes are the same for every format (see the README).
