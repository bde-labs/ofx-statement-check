# OFX statement check

An offline checker for OFX 2.x XML bank and credit-card statements. Samples are invented. There is no bank connection and no financial, tax or accounting advice. OFX 1.x SGML and investment statements (`INVSTMTRS`) are out of scope.

From this directory, run:

```sh
python3 -B -m ofx_statement_check FILE [FILE2]
```

Two files are compared for matching account and FITID records. A bank account is identified by BANKID, BRANCHID, and ACCTID. When BANKID is missing during cross-file comparison, the checker reports `unknown-bank-id` and does not match that bank across files. Cross-file credit-card matching also requires the sign-on FI ORG and FID. When either is absent, the checker reports `unknown-card-fi` and does not match that card across files. Exit codes: 0 for no findings, 1 for findings, and 2 for input or command errors.

The loan amount field list (PRINAMT, INTAMT, INSURANCE, LATEFEEAMT, OTHERAMT and ESCRWTOTAL) and the time zone name pattern (one to six ASCII letters) are this tool's own choices. The sign convention of amounts is not interpreted. See the [OFX Banking 2.3 specification](https://financialdataexchange.org/wp-content/uploads/2025/12/OFX-Banking-Specification-v2.3.pdf).

Leap-second validation uses the [NIST published table](https://www.nist.gov/pml/time-and-frequency-division/time-realization/leap-seconds), checked 2026-11-30. The table must be updated when a new leap second is announced; unknown leap seconds are reported as bad dates.
