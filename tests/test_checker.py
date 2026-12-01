import io
import unittest
from unittest.mock import patch
from decimal import Decimal
from datetime import datetime, timedelta
from typing import List, Tuple
from ofx_statement_check.load import InputError, read_text
from ofx_statement_check.ofx import parse_ofx, parse_amount, valid_ofx_date, normalized_ofx_datetime
from ofx_statement_check.check import Finding, check_documents
from ofx_statement_check.report import render
from ofx_statement_check.cli import main


def row(fitid: str = 'A', amount: str = '1', date: str = '20260101', extra: str = '') -> str:
    return '<STMTTRN><FITID>%s</FITID><TRNAMT>%s</TRNAMT><DTPOSTED>%s</DTPOSTED>%s</STMTTRN>' % (fitid, amount, date, extra)


def statement(rows: str, acct: str = 'X', bank: str = 'B', card: bool = False, branch: str = '') -> str:
    if card:
        return '<CCSTMTRS><CCACCTFROM><ACCTID>%s</ACCTID></CCACCTFROM>%s</CCSTMTRS>' % (acct, rows)
    branch_field = '<BRANCHID>%s</BRANCHID>' % branch if branch else ''
    return '<STMTRS><BANKACCTFROM><BANKID>%s</BANKID>%s<ACCTID>%s</ACCTID></BANKACCTFROM>%s</STMTRS>' % (bank, branch_field, acct, rows)


def doc(content: str) -> str:
    return '<OFX>' + content + '</OFX>'


def findings(*contents: str) -> List[Finding]:
    return check_documents([parse_ofx(doc(content)) for content in contents])


def kinds(*contents: str) -> List[str]:
    return [item.kind for item in findings(*contents)]


def cli(args: List[str]) -> Tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    code = main(args, out, err)
    return code, out.getvalue(), err.getvalue()


class CheckerTests(unittest.TestCase):
    def test_read_bom_removed(self) -> None:
        self.assertEqual(read_text('x', lambda p, n: b'\xef\xbb\xbfabc'), 'abc')

    def test_read_not_utf8_raises(self) -> None:
        with self.assertRaisesRegex(InputError, 'not valid UTF-8'): read_text('x', lambda p, n: b'\xff')

    def test_read_exactly_4194304_bytes_ok(self) -> None:
        self.assertEqual(len(read_text('x', lambda p, n: b'a' * 4194304)), 4194304)

    def test_read_4194305_bytes_raises(self) -> None:
        with self.assertRaisesRegex(InputError, 'too large'): read_text('x', lambda p, n: b'a' * n)

    def test_read_oserror_raises(self) -> None:
        with self.assertRaisesRegex(InputError, 'cannot read file'): read_text('missing-file')

    def test_parse_ok(self) -> None:
        self.assertEqual(len(parse_ofx(doc(statement(row()))).records), 1)

    def test_parse_doctype_rejected(self) -> None:
        with self.assertRaisesRegex(InputError, 'DOCTYPE'): parse_ofx('<!DOCTYPE OFX><OFX/>')

    def test_parse_entity_rejected(self) -> None:
        with self.assertRaisesRegex(InputError, 'not well-formed'): parse_ofx('<!ENTITY x>')

    def test_declaration_like_text_in_comments_cdata_and_instructions_is_inert(self) -> None:
        for content in ('<!-- <!DOCTYPE note> -->', '<![CDATA[<!ENTITY note>]]>', '<?notice <!DOCTYPE note>?>'):
            with self.subTest(content=content):
                parsed = parse_ofx('<OFX>' + content + '</OFX>')
                self.assertEqual(parsed.root.tag, 'OFX')

    def test_internal_and_external_entities_are_rejected_before_expansion(self) -> None:
        for declaration, body in (('<!DOCTYPE OFX [<!ENTITY x "value">]>', '<OFX>&x;</OFX>'),
                                  ('<!DOCTYPE OFX [<!ENTITY x SYSTEM "file:///not-read">]>', '<OFX>&x;</OFX>'),
                                  ('<!DOCTYPE OFX [<!ENTITY % x SYSTEM "file:///not-read">%x;]>', '<OFX/>'),
                                  ('<!DOCTYPE OFX SYSTEM "https://invalid.example/not-fetched">', '<OFX/>')):
            with self.subTest(declaration=declaration), patch('ofx_statement_check.ofx.ET.fromstring') as tree_parse:
                with self.assertRaisesRegex(InputError, 'DOCTYPE or ENTITY is not allowed'):
                    parse_ofx(declaration + body)
                tree_parse.assert_not_called()

    def test_parse_not_well_formed_sgml_rejected(self) -> None:
        with self.assertRaisesRegex(InputError, 'not well-formed'): parse_ofx('<OFX><A>1</OFX>')

    def test_parse_root_not_ofx_rejected(self) -> None:
        with self.assertRaisesRegex(InputError, 'root element'): parse_ofx('<OTHER/>')

    def test_parse_no_statements_ok_no_findings(self) -> None:
        self.assertEqual(check_documents([parse_ofx('<OFX/>')]), [])

    def test_parse_namespace_prefix_ignored(self) -> None:
        self.assertEqual(len(parse_ofx('<x:OFX xmlns:x="urn:x"><x:STMTRS/></x:OFX>').statements), 1)

    def test_amount_plain(self) -> None:
        self.assertEqual(parse_amount('12.50'), Decimal('12.50'))

    def test_amount_negative(self) -> None:
        self.assertEqual(parse_amount('-1'), Decimal('-1'))

    def test_amount_comma_decimal(self) -> None:
        self.assertEqual(parse_amount(',5'), Decimal('.5'))

    def test_amount_no_float_rounding(self) -> None:
        self.assertEqual(parse_amount('0.1') + parse_amount('0.2'), Decimal('0.3'))

    def test_amount_text_rejected(self) -> None:
        self.assertIsNone(parse_amount('1e2'))

    def test_amount_empty_rejected(self) -> None:
        self.assertIsNone(parse_amount(''))

    def test_date_yyyymmdd_ok(self) -> None:
        self.assertTrue(valid_ofx_date('20260101'))

    def test_year_zero_dates_and_calendar_boundaries(self) -> None:
        self.assertTrue(valid_ofx_date('00000101'))
        self.assertTrue(valid_ofx_date('00000229'))
        self.assertFalse(valid_ofx_date('00000230'))
        a = normalized_ofx_datetime('00000101')[0]
        b = normalized_ofx_datetime('00010101')[0]
        self.assertEqual(b - a, 366 * 86400000)
        self.assertEqual(normalized_ofx_datetime('00010101010000.000[1]'), normalized_ofx_datetime('00010101000000.000[0]'))
        self.assertEqual(normalized_ofx_datetime('00010101000000.000[1]'), normalized_ofx_datetime('00001231230000.000[0]'))

    def test_structured_posted_date_not_compared_by_leading_text(self) -> None:
        record = row().replace('<DTPOSTED>20260101</DTPOSTED>', '<DTPOSTED>20260101<X/></DTPOSTED>')
        found = kinds(statement(record), statement(row(date='20260201')))
        self.assertIn('bad-date', found)
        self.assertNotIn('fitid-conflict', found)

    def test_date_datetime_ok(self) -> None:
        self.assertTrue(valid_ofx_date('20260101235959'))

    def test_leap_second_is_accepted_but_second_61_is_not(self) -> None:
        self.assertTrue(valid_ofx_date('20161231235960'))
        self.assertFalse(valid_ofx_date('20161231235961'))
        self.assertTrue(valid_ofx_date('20170101005960.000[1]'))
        for invalid in ('20161231235860', '20161231235960.000[0.01]', '20260101123460', '20261231235960'):
            with self.subTest(invalid=invalid):
                self.assertFalse(valid_ofx_date(invalid))
        self.assertNotIn('bad-date', kinds(statement(row(date='20161231235960'))))

    def test_all_published_leap_seconds_and_offset_boundaries(self) -> None:
        dates = ('1972-06-30', '1972-12-31', '1973-12-31', '1974-12-31', '1975-12-31',
                 '1976-12-31', '1977-12-31', '1978-12-31', '1979-12-31', '1981-06-30',
                 '1982-06-30', '1983-06-30', '1985-06-30', '1987-12-31', '1989-12-31',
                 '1990-12-31', '1992-06-30', '1993-06-30', '1994-06-30', '1995-12-31',
                 '1997-06-30', '1998-12-31', '2005-12-31', '2008-12-31', '2012-06-30',
                 '2015-06-30', '2016-12-31')
        for date in dates:
            utc = datetime.fromisoformat(date).replace(hour=23, minute=59, second=59)
            for offset, suffix in ((0, ''), (12, '[12]'), (-12, '[-12]'), (5.5, '[5.5]')):
                local = utc + timedelta(hours=offset)
                stamp = local.strftime('%Y%m%d%H%M') + '60' + ('.000' if suffix else '') + suffix
                with self.subTest(date=date, offset=offset):
                    self.assertTrue(valid_ofx_date(stamp))
                    self.assertNotIn('fitid-conflict', kinds(statement(row(date=utc.strftime('%Y%m%d%H%M') + '60')), statement(row(date=stamp))))

    def test_posting_datetime_comparison_normalizes_valid_equivalent_values(self) -> None:
        pairs = (('20260101', '20260101000000'),
                 ('20260101010000.000[1]', '20260101000000.000[0:GMT]'),
                 ('20260101003000.000[0.5]', '20260101000000.000'),
                 ('20161231235960', '20170101005960.000[1]'))
        for left, right in pairs:
            with self.subTest(left=left, right=right):
                self.assertNotIn('fitid-conflict', kinds(statement(row(date=left)), statement(row(date=right))))
        self.assertIn('fitid-conflict', kinds(statement(row(date='20161231235960')), statement(row(date='20170101000000'))))
        self.assertIn('fitid-conflict', kinds(statement(row(date='invalid-a')), statement(row(date='invalid-b'))))

    def test_correction_lookup_does_not_rescan_records_per_target(self) -> None:
        class CountingRecords(list):
            iterations = 0
            def __iter__(self):
                self.iterations += 1
                return super().__iter__()

        rows = ''.join(row(str(i), extra='<CORRECTFITID>missing</CORRECTFITID><CORRECTACTION>DELETE</CORRECTACTION>') for i in range(100))
        parsed = parse_ofx(doc(statement(rows)))
        records = CountingRecords(parsed.records)
        found = check_documents([parsed._replace(records=records)])
        self.assertEqual(sum(item.kind == 'dangling-correctfitid' for item in found), 100)
        self.assertLessEqual(records.iterations, 3)

    def test_many_missing_correction_targets_remain_reported(self) -> None:
        rows = ''.join(row(str(i), extra='<CORRECTFITID>missing</CORRECTFITID><CORRECTACTION>DELETE</CORRECTACTION>') for i in range(4000))
        self.assertEqual(kinds(statement(rows)).count('dangling-correctfitid'), 4000)

    def test_date_fraction_ok(self) -> None:
        self.assertTrue(valid_ofx_date('20260101235959.123'))

    def test_date_offset_ok(self) -> None:
        self.assertTrue(valid_ofx_date('20260101000000.000[5.5]'))

    def test_date_offset_with_zone_ok(self) -> None:
        self.assertTrue(valid_ofx_date('20260101000000.000[-6:CST]'))

    def test_date_offset_13_rejected(self) -> None:
        self.assertFalse(valid_ofx_date('20260101000000.000[13:XYZ]'))

    def test_date_offset_minus_12_ok(self) -> None:
        self.assertTrue(valid_ofx_date('20260101000000.000[-12]'))

    def test_timezone_requires_full_milliseconds_form(self) -> None:
        for value in ('20260101[5.5]', '20260101000000[1]', '20260101000000.00[1]'):
            with self.subTest(value=value):
                self.assertFalse(valid_ofx_date(value))
                self.assertIn('bad-date', kinds(statement(row(date=value))))
        self.assertTrue(valid_ofx_date('20260101000000.000[1]'))
        self.assertTrue(valid_ofx_date('20260101000000'))

    def test_date_month_13_rejected(self) -> None:
        self.assertFalse(valid_ofx_date('20261301'))

    def test_date_feb_30_rejected(self) -> None:
        self.assertFalse(valid_ofx_date('20260230'))

    def test_date_hour_24_rejected(self) -> None:
        self.assertFalse(valid_ofx_date('20260101240000'))

    def test_date_two_digit_fraction_rejected(self) -> None:
        self.assertFalse(valid_ofx_date('20260101000000.12'))

    def test_date_empty_rejected(self) -> None:
        self.assertFalse(valid_ofx_date(''))

    def test_date_finding_names_element_not_value(self) -> None:
        self.assertEqual(findings(statement(row(date='SECRET')))[0].detail, 'record 1: DTPOSTED is not an OFX date')

    def test_date_outside_dtstart_dtend_not_a_finding(self) -> None:
        self.assertEqual(kinds(statement('<DTSTART>20260101</DTSTART><DTEND>20260102</DTEND>' + row(date='20260201'))), [])

    def test_missing_acctid_reported(self) -> None:
        self.assertIn('missing-acctid', kinds(statement(row(), acct='')))

    def test_duplicate_fitid_same_account(self) -> None:
        self.assertIn('duplicate-fitid', kinds(statement(row() + row())))

    def test_duplicate_fitid_reports_both_record_numbers(self) -> None:
        self.assertIn('records 1 and 2', findings(statement(row() + row()))[0].detail)

    def test_same_fitid_different_accounts_ok(self) -> None:
        self.assertEqual(kinds(statement(row()) + statement(row(), acct='Y')), [])

    def test_same_fitid_same_acctid_different_bankid_ok(self) -> None:
        self.assertEqual(kinds(statement(row()) + statement(row(), bank='C')), [])

    def test_same_fitid_different_branch_is_not_duplicate_or_conflict(self) -> None:
        self.assertEqual(kinds(statement(row(), branch='1') + statement(row(), branch='2')), [])
        self.assertEqual(kinds(statement(row(), branch='1'), statement(row(amount='2'), branch='2')), [])

    def test_correction_does_not_cross_branches(self) -> None:
        corrected = row('B', extra='<CORRECTFITID>A</CORRECTFITID><CORRECTACTION>REPLACE</CORRECTACTION>')
        self.assertIn('dangling-correctfitid', kinds(statement(corrected, branch='1') + statement(row(), branch='2')))

    def test_duplicate_report_includes_branch(self) -> None:
        self.assertIn('account bank B/1/X:', findings(statement(row() * 2, branch='1'))[0].detail)

    def test_deep_valid_xml_uses_iterative_traversal(self) -> None:
        text = '<OFX>' + '<X>' * 1100 + '</X>' * 1100 + '</OFX>'
        with patch('ofx_statement_check.cli.read_text', return_value=text):
            self.assertEqual(cli(['deep.ofx']), (0, 'summary: 0 findings (1 files, 0 accounts, 0 records)\n', ''))

    def test_two_statements_same_account_share_scope(self) -> None:
        self.assertIn('duplicate-fitid', kinds(statement(row()) + statement(row())))

    def test_third_occurrence_reported_against_first(self) -> None:
        self.assertIn('records 1 and 3', findings(statement(row() * 3))[1].detail)

    def test_missing_posted_date_is_bad_date(self) -> None:
        record = row().replace('<DTPOSTED>20260101</DTPOSTED>', '')
        found = findings(statement(record))
        self.assertEqual([(f.kind, f.detail) for f in found], [('bad-date', 'record 1: DTPOSTED is missing')])
        self.assertIn('bad-date', kinds(statement(row(date=''))))
        self.assertNotIn('bad-date', kinds(statement(row())))

    def test_non_leaf_posted_date_is_bad_date(self) -> None:
        for content in ('<X/>', '20260101<X/>', '<X/>20260101'):
            with self.subTest(content=content):
                record = row().replace('<DTPOSTED>20260101</DTPOSTED>', '<DTPOSTED>' + content + '</DTPOSTED>')
                found = findings(statement(record))
                self.assertTrue(any(f.kind == 'bad-date' and 'DTPOSTED' in f.detail for f in found))

    def test_non_leaf_date_elements_at_all_scopes_are_invalid(self) -> None:
        document = '<DTSERVER><X/></DTSERVER>'
        statement_date = '<DTSTART>20260101<X/></DTSTART>'
        record = row(extra='<DTUSER><X/></DTUSER>')
        found = findings(document + statement(statement_date + record))
        for name in ('DTSERVER', 'DTSTART', 'DTUSER'):
            self.assertTrue(any(f.kind == 'bad-date' and name in f.detail for f in found))

    def test_non_leaf_posted_date_is_reported_once(self) -> None:
        record = row().replace('<DTPOSTED>20260101</DTPOSTED>', '<DTPOSTED><X/></DTPOSTED>')
        found = findings(statement(record))
        self.assertEqual(sum(f.kind == 'bad-date' and 'DTPOSTED' in f.detail for f in found), 1)

    def test_missing_fitid_reported(self) -> None:
        self.assertIn('missing-fitid', kinds(statement(row(fitid=''))))

    def test_missing_fitid_not_a_duplicate(self) -> None:
        self.assertNotIn('duplicate-fitid', kinds(statement(row(fitid='') * 2)))

    def test_credit_card_account_key(self) -> None:
        self.assertEqual(parse_ofx(doc(statement(row(), card=True))).statements[0].key, ('', '', 'X', 'CCSTMTRS', '', ''))

    def test_correction_ok(self) -> None:
        self.assertEqual(kinds(statement(row() + row('B', extra='<CORRECTFITID>A</CORRECTFITID><CORRECTACTION>REPLACE</CORRECTACTION>'))), [])

    def test_correction_dangling(self) -> None:
        self.assertIn('dangling-correctfitid', kinds(statement(row(extra='<CORRECTFITID>Z</CORRECTFITID><CORRECTACTION>REPLACE</CORRECTACTION>'))))

    def test_correction_action_without_target_is_finding(self) -> None:
        for extra in ('<CORRECTACTION>DELETE</CORRECTACTION>', '<CORRECTACTION>REPLACE</CORRECTACTION><CORRECTFITID></CORRECTFITID>'):
            with self.subTest(extra=extra):
                self.assertIn('missing-correctfitid', kinds(statement(row(extra=extra))))

    def test_missing_own_fitid_does_not_hide_missing_target(self) -> None:
        extra = '<CORRECTFITID>Z</CORRECTFITID><CORRECTACTION>DELETE</CORRECTACTION>'
        found = kinds(statement(row(fitid='', extra=extra)))
        self.assertIn('missing-fitid', found)
        self.assertIn('dangling-correctfitid', found)
        target = statement(row('Z') + row(fitid='', extra=extra))
        self.assertNotIn('dangling-correctfitid', kinds(target))

    def test_structured_correction_fields_are_invalid(self) -> None:
        for extra, expected in (
            ('<CORRECTFITID>A</CORRECTFITID><CORRECTACTION>DELETE<X/></CORRECTACTION>', 'bad-correctaction'),
            ('<CORRECTFITID>A<X/></CORRECTFITID><CORRECTACTION>DELETE</CORRECTACTION>', 'bad-correctfitid'),
            ('<CORRECTFITID><X/></CORRECTFITID><CORRECTACTION>DELETE</CORRECTACTION>', 'bad-correctfitid'),
        ):
            with self.subTest(extra=extra):
                found = kinds(statement(row('A') + row('B', extra=extra)))
                self.assertIn(expected, found)
                self.assertNotIn('dangling-correctfitid', found)

    def test_correction_target_in_other_input_file_ok(self) -> None:
        self.assertNotIn('dangling-correctfitid', kinds(statement(row('B', extra='<CORRECTFITID>A</CORRECTFITID><CORRECTACTION>REPLACE</CORRECTACTION>')), statement(row())))

    def test_correction_target_in_other_account_is_dangling(self) -> None:
        self.assertIn('dangling-correctfitid', kinds(statement(row('B', extra='<CORRECTFITID>A</CORRECTFITID><CORRECTACTION>REPLACE</CORRECTACTION>')) + statement(row(), acct='Y')))

    def test_correctaction_bad_value(self) -> None:
        self.assertIn('bad-correctaction', kinds(statement(row(extra='<CORRECTFITID>A</CORRECTFITID><CORRECTACTION>UPDATE</CORRECTACTION>'))))

    def test_correctaction_missing(self) -> None:
        self.assertIn('bad-correctaction', kinds(statement(row(extra='<CORRECTFITID>A</CORRECTFITID>'))))

    def test_correctaction_delete_ok(self) -> None:
        self.assertNotIn('bad-correctaction', kinds(statement(row(extra='<CORRECTFITID>A</CORRECTFITID><CORRECTACTION>DELETE</CORRECTACTION>'))))

    def test_bank_and_card_with_same_account_id_are_distinct(self) -> None:
        correction = statement(row('B', extra='<CORRECTFITID>A</CORRECTFITID><CORRECTACTION>REPLACE</CORRECTACTION>'), bank='')
        target = statement(row('A'), card=True)
        self.assertIn('dangling-correctfitid', kinds(correction, target))
        self.assertNotIn('duplicate-fitid', kinds(statement(row(), bank='') + statement(row(), card=True)))

    def test_missing_bank_id_cannot_match_across_files(self) -> None:
        target = statement(row('A'), bank='')
        other = statement(row('A', amount='2'), bank='')
        found = kinds(target, other)
        self.assertEqual(found.count('unknown-bank-id'), 2)
        self.assertNotIn('fitid-conflict', found)
        correction = statement(row('B', extra='<CORRECTFITID>A</CORRECTFITID><CORRECTACTION>DELETE</CORRECTACTION>'), bank='')
        self.assertIn('dangling-correctfitid', kinds(target, correction))
        self.assertNotIn('dangling-correctfitid', kinds(statement(row('A') + row('B', extra='<CORRECTFITID>A</CORRECTFITID><CORRECTACTION>DELETE</CORRECTACTION>'), bank='')))

    def test_credit_card_issuer_scopes_comparisons_and_corrections(self) -> None:
        def issuer(org: str, fid: str, body: str) -> str:
            return '<SIGNONMSGSRSV1><SONRS><FI><ORG>' + org + '</ORG><FID>' + fid + '</FID></FI></SONRS></SIGNONMSGSRSV1>' + body
        first = issuer('ONE', '1', statement(row(), card=True))
        other = issuer('TWO', '2', statement(row(amount='2'), card=True))
        self.assertNotIn('fitid-conflict', kinds(first, other))
        same = issuer('ONE', '1', statement(row(amount='2'), card=True))
        self.assertIn('fitid-conflict', kinds(first, same))
        correction = issuer('TWO', '2', statement(row('B', extra='<CORRECTFITID>A</CORRECTFITID><CORRECTACTION>DELETE</CORRECTACTION>'), card=True))
        self.assertIn('dangling-correctfitid', kinds(first, correction))

    def test_unknown_credit_card_issuer_cannot_cross_match_files(self) -> None:
        target = statement(row('A'), card=True)
        correction = statement(row('B', extra='<CORRECTFITID>A</CORRECTFITID><CORRECTACTION>DELETE</CORRECTACTION>'), card=True)
        result = kinds(target, correction)
        self.assertIn('unknown-card-fi', result)
        self.assertIn('dangling-correctfitid', result)
        self.assertNotIn('fitid-conflict', kinds(target, statement(row('A', amount='2'), card=True)))

    def test_bank_and_card_findings_have_distinct_labels(self) -> None:
        content = statement(row() * 2, bank='') + statement(row() * 2, card=True)
        duplicates = [f.detail for f in findings(content) if f.kind == 'duplicate-fitid']
        self.assertEqual(len(duplicates), 2)
        self.assertTrue(any('account bank X:' in item for item in duplicates))
        self.assertTrue(any('account card X:' in item for item in duplicates))

    def test_duplicate_export_cannot_make_self_correction_valid(self) -> None:
        item = statement(row(extra='<CORRECTFITID>A</CORRECTFITID><CORRECTACTION>DELETE</CORRECTACTION>'))
        found = [f for f in findings(item, item) if f.kind == 'dangling-correctfitid']
        self.assertEqual([f.file_index for f in found], [0, 1])

    def test_large_loan_component_does_not_overflow_decimal_context(self) -> None:
        for amount in ('1' + '0' * 1000000, '0.' + '0' * 1000000 + '1'):
            with self.subTest(amount=amount[:8]):
                content = statement(row(amount=amount, extra='<LOANPMTINFO><PRINAMT>' + amount + '</PRINAMT></LOANPMTINFO>'))
                self.assertNotIn('loan-sum-mismatch', kinds(content))

    def test_record_cannot_correct_itself(self) -> None:
        self.assertIn('dangling-correctfitid', kinds(statement(row(extra='<CORRECTFITID>A</CORRECTFITID><CORRECTACTION>DELETE</CORRECTACTION>'))))

    def test_nested_transaction_amount_is_invalid(self) -> None:
        record = row().replace('<TRNAMT>1</TRNAMT>', '<TRNAMT>1<X/>garbage</TRNAMT>')
        found = findings(statement(record))
        self.assertTrue(any(f.kind == 'bad-amount' and 'TRNAMT' in f.detail for f in found))
        self.assertNotIn('fitid-conflict', kinds(statement(record), statement(row(amount='2'))))

    def test_nested_loan_component_is_invalid_and_not_summed(self) -> None:
        for name in ('PRINAMT', 'INTAMT', 'INSURANCE', 'LATEFEEAMT', 'OTHERAMT', 'ESCRWTOTAL'):
            with self.subTest(name=name):
                item = '<' + name + '>1<X/>garbage</' + name + '>'
                if name == 'ESCRWTOTAL':
                    item = '<ESCRWAMT>' + item + '</ESCRWAMT>'
                found = findings(statement(row(extra='<LOANPMTINFO>' + item + '</LOANPMTINFO>')))
                self.assertTrue(any(f.kind == 'bad-amount' and name in f.detail for f in found))
                self.assertNotIn('loan-sum-mismatch', [f.kind for f in found])

    def test_loan_sum_ok(self) -> None:
        self.assertEqual(kinds(statement(row(amount='3', extra='<LOANPMTINFO><PRINAMT>1</PRINAMT><INTAMT>2</INTAMT></LOANPMTINFO>'))), [])

    def test_loan_sum_mismatch_prints_both_values(self) -> None:
        self.assertIn('sum to 1, TRNAMT is 3', findings(statement(row(amount='3', extra='<LOANPMTINFO><PRINAMT>1</PRINAMT></LOANPMTINFO>')))[0].detail)

    def test_loan_sum_uses_escrow_total_not_components(self) -> None:
        self.assertEqual(kinds(statement(row(amount='1', extra='<LOANPMTINFO><ESCRWAMT><ESCRWTOTAL>1</ESCRWTOTAL><ESCRWTAX>50</ESCRWTAX></ESCRWAMT></LOANPMTINFO>'))), [])

    def test_loan_sum_decimal_exact_0_1_plus_0_2(self) -> None:
        self.assertEqual(kinds(statement(row(amount='.3', extra='<LOANPMTINFO><PRINAMT>.1</PRINAMT><INTAMT>.2</INTAMT></LOANPMTINFO>'))), [])

    def test_loan_bad_amount_skips_sum(self) -> None:
        self.assertEqual(kinds(statement(row(extra='<LOANPMTINFO><PRINAMT>bad</PRINAMT></LOANPMTINFO>'))), ['bad-amount'])

    def test_name_and_payee(self) -> None:
        self.assertIn('name-and-payee', kinds(statement(row(extra='<NAME>x</NAME><PAYEE/>'))))

    def test_payee_name_child_is_not_a_direct_name(self) -> None:
        self.assertNotIn('name-and-payee', kinds(statement(row(extra='<PAYEE><NAME>x</NAME></PAYEE>'))))

    def test_name_33_chars_too_long(self) -> None:
        self.assertIn('name-too-long', kinds(statement(row(extra='<NAME>' + 'x' * 33 + '</NAME>'))))

    def test_name_32_chars_ok(self) -> None:
        self.assertEqual(kinds(statement(row(extra='<NAME>' + 'x' * 32 + '</NAME>'))), [])

    def test_bad_trnamt(self) -> None:
        self.assertIn('bad-amount', kinds(statement(row(amount='bad'))))

    def test_compare_identical_overlap_ok(self) -> None:
        self.assertEqual(kinds(statement(row()), statement(row())), [])

    def test_compare_amount_conflict(self) -> None:
        self.assertIn('TRNAMT', findings(statement(row()), statement(row(amount='2')))[0].detail)

    def test_compare_date_conflict(self) -> None:
        self.assertIn('DTPOSTED', findings(statement(row()), statement(row(date='20260201')))[0].detail)

    def test_compare_both_conflict(self) -> None:
        self.assertIn('TRNAMT and DTPOSTED', findings(statement(row()), statement(row(amount='2', date='20260201')))[0].detail)

    def test_compare_amount_equal_as_decimal(self) -> None:
        self.assertEqual(kinds(statement(row(amount='1.00')), statement(row(amount='1,0'))), [])

    def test_compare_other_account_not_compared(self) -> None:
        self.assertEqual(kinds(statement(row()), statement(row(amount='2'), acct='Y')), [])

    def test_compare_fitid_only_in_one_file_ok(self) -> None:
        self.assertEqual(kinds(statement(row()), statement(row('B'))), [])

    def test_compare_not_run_for_one_file(self) -> None:
        self.assertNotIn('fitid-conflict', kinds(statement(row())))

    def test_render_no_findings(self) -> None:
        self.assertEqual(render(['x'], [parse_ofx('<OFX/>')], []), ('summary: 0 findings (1 files, 0 accounts, 0 records)\n', 0))

    def test_summary_counts_unknown_institutions_per_file(self) -> None:
        for card in (False, True):
            with self.subTest(card=card):
                item = statement(row(), bank='', card=card)
                docs = [parse_ofx(doc(item)), parse_ofx(doc(item))]
                output, code = render(['a', 'b'], docs, check_documents(docs))
                self.assertIn('(2 files, 2 accounts, 2 records)', output)
                self.assertEqual(code, 1)
                combined = parse_ofx(doc(item + item))
                output, _ = render(['a'], [combined], check_documents([combined]))
                self.assertIn('(1 files, 1 accounts, 2 records)', output)

    def test_summary_shares_known_institution_across_files(self) -> None:
        item = statement(row())
        docs = [parse_ofx(doc(item)), parse_ofx(doc(item))]
        output, _ = render(['a', 'b'], docs, check_documents(docs))
        self.assertIn('(2 files, 1 accounts, 2 records)', output)

    def test_render_findings_and_summary(self) -> None:
        self.assertEqual(render(['x'], [parse_ofx('<OFX/>')], [Finding(0, 'bad-date', 1, 'document: DTX')]), ('x: bad-date: document: DTX\nsummary: 1 findings (1 files, 0 accounts, 0 records)\n', 1))

    def test_sort_order_kind_then_pos(self) -> None:
        self.assertEqual(kinds(statement(row(fitid='', amount='bad') + row(fitid='', amount='bad'))), ['missing-fitid', 'missing-fitid', 'bad-amount', 'bad-amount'])

    def test_label_escaped_and_cut_to_40(self) -> None:
        self.assertIn('B/' + 'x' * 38 + '...', findings(statement(row() * 2, acct='x' * 45))[0].detail)

    def test_path_with_control_char_escaped(self) -> None:
        self.assertTrue(render(['a\nb'], [parse_ofx('<OFX/>')], [Finding(0, 'bad-date', 1, 'x')])[0].startswith('a\\nb:'))

    def test_render_never_prints_values(self) -> None:
        d = parse_ofx(doc(statement(row(amount='SECRET', date='SECRET')))); self.assertNotIn('SECRET', render(['x'], [d], check_documents([d]))[0])

    def test_cli_clean_exit_0(self) -> None:
        self.assertEqual(cli(['samples/clean.ofx']), (0, 'summary: 0 findings (1 files, 3 accounts, 6 records)\n', ''))

    def test_cli_bad_exit_1(self) -> None:
        self.assertEqual(cli(['samples/bad.ofx']), (1, BAD_OUTPUT, ''))

    def test_cli_compare_exit_1(self) -> None:
        self.assertEqual(cli(['samples/export-a.ofx', 'samples/export-b.ofx']), (1, COMPARE_OUTPUT, ''))

    def test_cli_same_file_twice_exit_0(self) -> None:
        self.assertEqual(cli(['samples/clean.ofx', 'samples/clean.ofx']), (0, 'summary: 0 findings (2 files, 3 accounts, 12 records)\n', ''))

    def test_cli_no_args(self) -> None:
        self.assertEqual(cli([]), (2, '', 'error: expected one or two FILE paths\n'))

    def test_cli_three_paths(self) -> None:
        self.assertEqual(cli(['a', 'b', 'c']), (2, '', 'error: expected one or two FILE paths\n'))

    def test_cli_dash_path(self) -> None:
        self.assertEqual(cli(['-x']), (2, '', 'error: unknown option\n'))

    def test_cli_missing_file(self) -> None:
        self.assertEqual(cli(['missing-file']), (2, '', 'error: file 1 cannot read file\n'))

    def test_cli_second_file_error_index(self) -> None:
        self.assertEqual(cli(['samples/clean.ofx', 'missing-file']), (2, '', 'error: file 2 cannot read file\n'))

    def test_cli_empty_stdout_on_error(self) -> None:
        self.assertEqual(cli(['missing-file'])[1], '')

    def test_loan_sum_large_decimal_exact(self) -> None:
        self.assertEqual(kinds(statement(row(amount='10000000000000000000000000000.01', extra='<LOANPMTINFO><PRINAMT>10000000000000000000000000000</PRINAMT><INTAMT>.01</INTAMT></LOANPMTINFO>'))), [])

BAD_OUTPUT = 'samples/bad.ofx: missing-acctid: statement 2: account ACCTID is missing or empty\nsamples/bad.ofx: bad-date: record 4: DTPOSTED is not an OFX date\nsamples/bad.ofx: bad-date: record 5: DTPOSTED is not an OFX date\nsamples/bad.ofx: bad-date: record 6: DTPOSTED is not an OFX date\nsamples/bad.ofx: duplicate-fitid: account bank 000111222/SAMPLE-CHK-1: FITID T1 at records 1 and 2\nsamples/bad.ofx: missing-fitid: record 3: FITID is missing or empty\nsamples/bad.ofx: bad-amount: record 12: TRNAMT is not a decimal amount\nsamples/bad.ofx: bad-correctaction: record 8: CORRECTACTION is not REPLACE or DELETE\nsamples/bad.ofx: dangling-correctfitid: record 7: CORRECTFITID names no FITID of account bank 000111222/SAMPLE-CHK-1 in the input files\nsamples/bad.ofx: loan-sum-mismatch: record 11: LOANPMTINFO amounts sum to 990.00, TRNAMT is 1000.00\nsamples/bad.ofx: name-and-payee: record 9: both NAME and PAYEE are present\nsamples/bad.ofx: name-too-long: record 10: NAME is longer than 32 characters\nsummary: 12 findings (1 files, 1 accounts, 13 records)\n'
COMPARE_OUTPUT = 'compare: fitid-conflict: account bank 000111222/SAMPLE-CHK-1: FITID A2 differs in TRNAMT\ncompare: fitid-conflict: account bank 000111222/SAMPLE-CHK-1: FITID A3 differs in DTPOSTED\nsummary: 2 findings (2 files, 2 accounts, 9 records)\n'
