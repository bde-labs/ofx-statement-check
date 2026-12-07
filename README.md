# OFX statement check

Find missing account IDs, bad dates and amounts, and duplicate FITIDs in OFX 2.x statements before an import goes wrong.

[![Checks](https://github.com/bde-labs/ofx-statement-check/actions/workflows/checks.yml/badge.svg)](https://github.com/bde-labs/ofx-statement-check/actions/workflows/checks.yml) ![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue) ![Zero Dependencies](https://img.shields.io/badge/dependencies-none-brightgreen) ![MIT License](https://img.shields.io/badge/license-MIT-green)

## Quickstart

```sh
# Run once without installing
uvx --from git+https://github.com/bde-labs/ofx-statement-check ofx-statement-check statement.ofx

# Or install the command
pipx install git+https://github.com/bde-labs/ofx-statement-check

# Or run from a clone
git clone https://github.com/bde-labs/ofx-statement-check.git && cd ofx-statement-check
python3 -B -m ofx_statement_check samples/clean.ofx
bash check    # unit tests plus the sample runs
```

A clean sample (exit 0):

```console
$ python3 -B -m ofx_statement_check samples/clean.ofx
summary: 0 findings (1 files, 3 accounts, 6 records)
```

A sample with findings (exit 1):

```console
$ python3 -B -m ofx_statement_check samples/bad.ofx
samples/bad.ofx: missing-acctid: statement 2: account ACCTID is missing or empty
samples/bad.ofx: bad-date: record 4: DTPOSTED is not an OFX date
samples/bad.ofx: duplicate-fitid: account bank 000111222/SAMPLE-CHK-1: FITID T1 at records 1 and 2
samples/bad.ofx: missing-fitid: record 3: FITID is missing or empty
...
```

## Details

An offline checker for OFX 2.x XML bank and credit-card statements. Samples are invented. There is no bank connection and no financial, tax or accounting advice. OFX 1.x SGML and investment statements (`INVSTMTRS`) are out of scope.

From this directory, run:

```sh
python3 -B -m ofx_statement_check FILE [FILE2]
```

Two files are compared for matching account and FITID records. A bank account is identified by BANKID, BRANCHID, and ACCTID. When BANKID is missing during cross-file comparison, the checker reports `unknown-bank-id` and does not match that bank across files. Cross-file credit-card matching also requires the sign-on FI ORG and FID. When either is absent, the checker reports `unknown-card-fi` and does not match that card across files. Exit codes: 0 for no findings, 1 for findings, and 2 for input or command errors.

The loan amount field list (PRINAMT, INTAMT, INSURANCE, LATEFEEAMT, OTHERAMT and ESCRWTOTAL) and the time zone name pattern (one to six ASCII letters) are this tool's own choices. The sign convention of amounts is not interpreted. See the [OFX Banking 2.3 specification](https://financialdataexchange.org/wp-content/uploads/2025/12/OFX-Banking-Specification-v2.3.pdf).

Leap-second validation uses the [NIST published table](https://www.nist.gov/pml/time-and-frequency-division/time-realization/leap-seconds), checked 2026-11-30. The table must be updated when a new leap second is announced; unknown leap seconds are reported as bad dates.

## Contributing

Bug reports and false-positive or false-negative cases are welcome. Open an issue at https://github.com/bde-labs/ofx-statement-check/issues. For questions and ideas, use https://github.com/bde-labs/ofx-statement-check/discussions. Please use synthetic samples only.
