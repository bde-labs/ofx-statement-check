import re
from datetime import datetime
from decimal import Decimal
from typing import List, NamedTuple, Optional, Tuple
from xml.etree import ElementTree as ET
from xml.parsers import expat
from .load import InputError

Key = Tuple[str, str, str, str, str, str]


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
    def reject_declaration(*args: object) -> None:
        raise InputError('DOCTYPE or ENTITY is not allowed')

    # Reject actual declarations before ElementTree can expand entities.
    # Expat distinguishes declarations from comments, CDATA and instructions.
    parser = expat.ParserCreate()
    parser.StartDoctypeDeclHandler = reject_declaration
    parser.EntityDeclHandler = reject_declaration
    parser.UnparsedEntityDeclHandler = reject_declaration
    parser.ExternalEntityRefHandler = reject_declaration
    try:
        parser.Parse(text, True)
        del parser
        root = ET.fromstring(text)
    except (expat.ExpatError, ET.ParseError, LookupError):
        raise InputError('not well-formed XML; OFX 1.x SGML files are not supported') from None
    if local(root) != 'OFX':
        raise InputError('root element is not OFX')
    signon = child(root, 'SIGNONMSGSRSV1')
    response = child(signon, 'SONRS') if signon is not None else None
    institution = child(response, 'FI') if response is not None else None
    org = field(institution, 'ORG') if institution is not None else ''
    fid = field(institution, 'FID') if institution is not None else ''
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
            statement = Statement(element, len(statements) + 1, (bankid, branchid, acctid, name, org if name == 'CCSTMTRS' else '', fid if name == 'CCSTMTRS' else '') if acctid else None)
            statements.append(statement)
        if name == 'STMTTRN':
            record = Record(element, len(records) + 1, statement.key if statement else None, field(element, 'FITID'))
            records.append(record)
        if name.startswith('DT'):
            dates.append((element, statement, record))
        stack.extend((item, statement, record) for item in reversed(element))
    return Document(root, statements, records, dates)


# Positive UTC leap seconds published by NIST, checked 2026-11-30.
# Update this table when a new leap second is announced.
LEAP_DATES = (
    (1972, 6, 30), (1972, 12, 31), (1973, 12, 31), (1974, 12, 31),
    (1975, 12, 31), (1976, 12, 31), (1977, 12, 31), (1978, 12, 31),
    (1979, 12, 31), (1981, 6, 30), (1982, 6, 30), (1983, 6, 30),
    (1985, 6, 30), (1987, 12, 31), (1989, 12, 31), (1990, 12, 31),
    (1992, 6, 30), (1993, 6, 30), (1994, 6, 30), (1995, 12, 31),
    (1997, 6, 30), (1998, 12, 31), (2005, 12, 31), (2008, 12, 31),
    (2012, 6, 30), (2015, 6, 30), (2016, 12, 31),
)
LEAP_END_ORDINALS = frozenset(datetime(y, m, d).toordinal() + 1 for y, m, d in LEAP_DATES)


_AMOUNT = re.compile(r'^[+-]?(?:[0-9]+(?:[.,][0-9]*)?|[.,][0-9]+)\Z')
_DATE = re.compile(r'^([0-9]{4})([0-9]{2})([0-9]{2})(?:([0-9]{2})([0-9]{2})([0-9]{2})(?:\.([0-9]{3}))?)?(?:\[([+-]?[0-9]{1,2}(?:\.[0-9]{1,2})?)(?::([A-Za-z]{1,6}))?\])?\Z')


def parse_amount(text: str) -> Optional[Decimal]:
    return Decimal(text.replace(',', '.')) if _AMOUNT.match(text) else None


def normalized_ofx_datetime(text: str) -> Optional[Tuple[int, bool]]:
    match = _DATE.match(text)
    if not match:
        return None
    year, month, day, hour, minute, second = (int(part or '0') for part in match.groups()[:6])
    if second > 60:
        return None
    try:
        # Python has no year zero. Gregorian dates repeat every 400 years.
        base = datetime(400 if year == 0 else year, month, day, hour, minute, min(second, 59))
    except ValueError:
        return None
    offset = match.group(8)
    if offset is not None and match.group(7) is None:
        return None
    if offset is not None and not Decimal('-12') <= Decimal(offset) <= Decimal('12'):
        return None
    # Offset has at most two decimal places, so hundredths of an hour
    # convert exactly to 36,000 milliseconds without floating point.
    offset_text = offset or '0'
    negative = offset_text.startswith('-')
    whole, _, fraction = offset_text.lstrip('+-').partition('.')
    offset_hundredths = int(whole) * 100 + int((fraction + '00')[:2])
    if negative:
        offset_hundredths = -offset_hundredths
    fraction_ms = int(match.group(7) or '0')
    ordinal = base.toordinal() - (146097 if year == 0 else 0)
    milliseconds = (ordinal * 86400000 + hour * 3600000 + minute * 60000
                    + second * 1000 + fraction_ms - offset_hundredths * 36000)
    if second == 60:
        ordinal, remainder = divmod(milliseconds - fraction_ms, 86400000)
        if remainder or ordinal not in LEAP_END_ORDINALS:
            return None
    # Keep leap seconds distinct from the following normal second.
    return milliseconds, second == 60


def valid_ofx_date(text: str) -> bool:
    return normalized_ofx_datetime(text) is not None
