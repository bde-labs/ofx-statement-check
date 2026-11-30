import re
from datetime import datetime
from decimal import Decimal
from typing import List, NamedTuple, Optional, Tuple
from xml.etree import ElementTree as ET
from .load import InputError

Key = Tuple[str, str, str, str]


def local(element: ET.Element) -> str:
    return element.tag.rsplit('}', 1)[-1]


def child(element: ET.Element, name: str) -> Optional[ET.Element]:
    return next((item for item in element if local(item) == name), None)


def value(element: Optional[ET.Element]) -> str:
    return (element.text or '').strip() if element is not None else ''


def field(element: ET.Element, name: str) -> str:
    return value(child(element, name))


class Statement(NamedTuple):
    element: ET.Element
    number: int
    key: Optional[Key]


class Record(NamedTuple):
    element: ET.Element
    number: int
    key: Optional[Key]
    fitid: str


class Document(NamedTuple):
    root: ET.Element
    statements: List[Statement]
    records: List[Record]
    dates: List[Tuple[ET.Element, Optional[Statement], Optional[Record]]]


def parse_ofx(text: str) -> Document:
    if '<!DOCTYPE' in text or '<!ENTITY' in text:
        raise InputError('DOCTYPE or ENTITY is not allowed')
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        raise InputError('not well-formed XML; OFX 1.x SGML files are not supported') from None
    if local(root) != 'OFX':
        raise InputError('root element is not OFX')
    statements = []  # type: List[Statement]
    records = []  # type: List[Record]
    dates = []  # type: List[Tuple[ET.Element, Optional[Statement], Optional[Record]]]

    # A stack keeps the traversal safe for deeply nested, valid XML.
    stack = [(root, None, None)]  # type: List[Tuple[ET.Element, Optional[Statement], Optional[Record]]]
    while stack:
        element, statement, record = stack.pop()
        name = local(element)
        if name in ('STMTRS', 'CCSTMTRS'):
            account = child(element, 'BANKACCTFROM' if name == 'STMTRS' else 'CCACCTFROM')
            acctid = field(account, 'ACCTID') if account is not None else ''
            bankid = field(account, 'BANKID') if account is not None and name == 'STMTRS' else ''
            branchid = field(account, 'BRANCHID') if account is not None and name == 'STMTRS' else ''
            statement = Statement(element, len(statements) + 1, (bankid, branchid, acctid, name) if acctid else None)
            statements.append(statement)
        if name == 'STMTTRN':
            record = Record(element, len(records) + 1, statement.key if statement else None, field(element, 'FITID'))
            records.append(record)
        if name.startswith('DT') and len(element) == 0:
            dates.append((element, statement, record))
        stack.extend((item, statement, record) for item in reversed(element))
    return Document(root, statements, records, dates)


_AMOUNT = re.compile(r'^[+-]?(?:[0-9]+(?:[.,][0-9]*)?|[.,][0-9]+)\Z')
_DATE = re.compile(r'^([0-9]{4})([0-9]{2})([0-9]{2})(?:([0-9]{2})([0-9]{2})([0-9]{2})(?:\.([0-9]{3}))?)?(?:\[([+-]?[0-9]{1,2}(?:\.[0-9]{1,2})?)(?::([A-Za-z]{1,6}))?\])?\Z')


def parse_amount(text: str) -> Optional[Decimal]:
    return Decimal(text.replace(',', '.')) if _AMOUNT.match(text) else None


def valid_ofx_date(text: str) -> bool:
    match = _DATE.match(text)
    if not match:
        return False
    try:
        datetime(*(int(part or '0') for part in match.groups()[:6]))
    except ValueError:
        return False
    offset = match.group(8)
    return offset is None or Decimal('-12') <= Decimal(offset) <= Decimal('12')
