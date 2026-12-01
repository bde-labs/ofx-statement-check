from decimal import Decimal, MAX_EMAX, MIN_EMIN, localcontext
from typing import Dict, List, NamedTuple, Tuple
from .ofx import Document, Key, Record, child, field, local, normalized_ofx_datetime, parse_amount, valid_ofx_date, value


class Finding(NamedTuple):
    file_index: int
    kind: str
    pos: int
    detail: str


ORDER = ['missing-acctid', 'unknown-card-fi', 'unknown-bank-id', 'bad-date', 'duplicate-fitid', 'missing-fitid', 'bad-amount', 'bad-correctaction', 'bad-correctfitid', 'missing-correctfitid', 'dangling-correctfitid', 'loan-sum-mismatch', 'name-and-payee', 'name-too-long', 'fitid-conflict']


def escape(text: str) -> str:
    return text[:40].encode('unicode_escape').decode('ascii') + ('...' if len(text) > 40 else '')


def label(key: Key) -> str:
    kind = 'bank' if key[3] == 'STMTRS' else 'card'
    if key[1]:
        account = key[0] + '/' + key[1] + '/' + key[2]
    else:
        account = (key[0] + '/' if key[0] else '') + key[2]
    institution = (' (' + escape(key[4]) + '/' + escape(key[5]) + ')') if kind == 'card' and key[4] and key[5] else ''
    return kind + ' ' + escape(account) + institution


def check_documents(docs: List[Document]) -> List[Finding]:
    findings = []  # type: List[Finding]
    def key_scope(key: Key, index: int) -> Tuple[Key, int]:
        # Unknown institutions cannot safely be matched across input files.
        unknown = (key[3] == 'CCSTMTRS' and not (key[4] and key[5])) or (key[3] == 'STMTRS' and not key[0])
        return key, index if unknown else -1
    targets = {(key_scope(record.key, index), record.fitid) for index, doc in enumerate(docs) for record in doc.records
               if record.key is not None and record.fitid}
    for index, doc in enumerate(docs):
        def add(kind: str, pos: int, detail: str) -> None:
            findings.append(Finding(index, kind, pos, detail))
        for statement in doc.statements:
            if statement.key is None:
                add('missing-acctid', statement.number, 'statement %d: account ACCTID is missing or empty' % statement.number)
            elif len(docs) > 1 and statement.key[3] == 'CCSTMTRS' and not (statement.key[4] and statement.key[5]):
                add('unknown-card-fi', statement.number, 'statement %d: card issuer ORG and FID are needed for cross-file matching' % statement.number)
            elif len(docs) > 1 and statement.key[3] == 'STMTRS' and not statement.key[0]:
                add('unknown-bank-id', statement.number, 'statement %d: BANKID is needed for cross-file matching' % statement.number)
        for pos, (element, statement, record) in enumerate(doc.dates, 1):
            if len(element) or not valid_ofx_date(value(element)):
                scope = 'record %d' % record.number if record else ('statement %d' % statement.number if statement else 'document')
                add('bad-date', pos, '%s: %s is not an OFX date' % (scope, escape(local(element))))
        seen = {}  # type: Dict[Tuple[Key, str], int]
        for record in doc.records:
            n, el, key, fitid = record.number, record.element, record.key, record.fitid
            prefix = 'record %d: ' % n
            posted = child(el, 'DTPOSTED')
            if posted is None:
                add('bad-date', n, prefix + 'DTPOSTED is missing')
            if not fitid:
                add('missing-fitid', n, prefix + 'FITID is missing or empty')
            elif key is not None:
                ident = (key, fitid)
                if ident in seen:
                    add('duplicate-fitid', n, 'account %s: FITID %s at records %d and %d' % (label(key), escape(fitid), seen[ident], n))
                else:
                    seen[ident] = n
            amount_element = child(el, 'TRNAMT')
            amount = parse_amount(value(amount_element)) if amount_element is not None and not len(amount_element) else None
            if amount is None:
                add('bad-amount', n, prefix + 'TRNAMT is not a decimal amount')
            correction = child(el, 'CORRECTFITID')
            action = child(el, 'CORRECTACTION')
            target = value(correction) if correction is not None else ''
            if correction is not None or action is not None:
                if action is None or len(action) or value(action) not in ('REPLACE', 'DELETE'):
                    add('bad-correctaction', n, prefix + 'CORRECTACTION is not REPLACE or DELETE')
                if correction is not None and len(correction):
                    add('bad-correctfitid', n, prefix + 'CORRECTFITID contains child elements')
                elif not target:
                    add('missing-correctfitid', n, prefix + 'CORRECTFITID is missing or empty')
                elif key is not None and ((fitid and target == fitid) or (key_scope(key, index), target) not in targets):
                    add('dangling-correctfitid', n, prefix + 'CORRECTFITID names no FITID of account %s in the input files' % label(key))
            loan = child(el, 'LOANPMTINFO')
            if loan is not None:
                components = [(name, child(loan, name)) for name in ('PRINAMT', 'INTAMT', 'INSURANCE', 'LATEFEEAMT', 'OTHERAMT')]
                escrow = child(loan, 'ESCRWAMT')
                components.append(('ESCRWTOTAL', child(escrow, 'ESCRWTOTAL') if escrow is not None else None))
                parts = []  # type: List[Decimal]
                valid = True
                for name, component in components:
                    if component is not None:
                        part = parse_amount(value(component)) if not len(component) else None
                        if part is None:
                            add('bad-amount', n, prefix + name + ' is not a decimal amount')
                            valid = False
                        else:
                            parts.append(part)
                # Keep all fractional and integer digits when adding arbitrary input.
                scale = max([max(0, -part.as_tuple().exponent) for part in parts] or [0])
                integer = max([max(0, part.adjusted() + 1) for part in parts] or [0])
                with localcontext() as context:
                    context.prec = max(1, scale + integer + len(str(len(parts))) + 1)
                    context.Emax = MAX_EMAX
                    context.Emin = MIN_EMIN
                    total = sum(parts, Decimal(0))
                if valid and amount is not None and total != amount:
                    add('loan-sum-mismatch', n, prefix + 'LOANPMTINFO amounts sum to %s, TRNAMT is %s' % (format(total, 'f'), format(amount, 'f')))
            name = child(el, 'NAME')
            if name is not None and child(el, 'PAYEE') is not None:
                add('name-and-payee', n, prefix + 'both NAME and PAYEE are present')
            if name is not None and len(value(name)) > 32:
                add('name-too-long', n, prefix + 'NAME is longer than 32 characters')
    if len(docs) == 2:
        maps = []  # type: List[Dict[Tuple[Key, str], Record]]
        for index, doc in enumerate(docs):
            mapping = {}  # type: Dict[Tuple[Key, str], Record]
            for record in doc.records:
                if record.key is not None and record.fitid:
                    mapping.setdefault((key_scope(record.key, index), record.fitid), record)
            maps.append(mapping)
        for scoped_key, fitid in sorted(maps[0].keys() & maps[1].keys()):
            key = scoped_key[0]
            a, b = maps[0][(scoped_key, fitid)].element, maps[1][(scoped_key, fitid)].element
            a_amount, b_amount = child(a, 'TRNAMT'), child(b, 'TRNAMT')
            av, bv = value(a_amount), value(b_amount)
            ad, bd = parse_amount(av), parse_amount(bv)
            differs = []  # type: List[str]
            # Structured amounts are already findings and must not be compared
            # using only their leading text.
            if not ((a_amount is not None and len(a_amount)) or (b_amount is not None and len(b_amount))):
                if (ad != bd if ad is not None and bd is not None else av != bv):
                    differs.append('TRNAMT')
            a_date, b_date = child(a, 'DTPOSTED'), child(b, 'DTPOSTED')
            if not ((a_date is not None and len(a_date)) or (b_date is not None and len(b_date))):
                date_a, date_b = value(a_date), value(b_date)
                norm_a, norm_b = normalized_ofx_datetime(date_a), normalized_ofx_datetime(date_b)
                if (norm_a != norm_b if norm_a is not None and norm_b is not None else date_a != date_b):
                    differs.append('DTPOSTED')
            if differs:
                findings.append(Finding(2, 'fitid-conflict', 0, 'account %s: FITID %s differs in %s' % (label(key), escape(fitid), ' and '.join(differs))))
    return sorted(findings, key=lambda f: (f.file_index, ORDER.index(f.kind), f.pos, f.detail) if f.kind != 'fitid-conflict' else (f.file_index, ORDER.index(f.kind), f.pos, ''))
