"""Seite der Fremdwährungsbewegungen: Saldo, Wechselkurs und Wert bei Entstehung."""

import re

import calculate_tax_report
import currency_report


def _booking(quantity, current, origin=None, code='O', text='OPT: -1 MUSA  250530P00040000',
             time='2025-03-07 10:00:00', **extra):
    """``current``: Wert am Tag, ``origin``: Wert bei Entstehung des Bestands."""
    origin = current if origin is None else origin
    proceeds, cost = (current, origin) if quantity < 0 else (origin, current)
    return {'dateTime': time, 'description': text, 'currency': 'USD', 'code': code,
            'quantity': quantity, 'proceeds': proceeds, 'cost': -cost,
            'realized': round(proceeds - cost, 2), 'debt_repayment': False,
            'activity': '', **extra}


def _rows(bookings, balance=None):
    """Zeilen der Tabelle als Listen von Zelltexten."""
    page = currency_report.build_currency_report({
        'switched_off': ['fx_margin'], 'tax_year': 2025, 'created_at': '',
        'period': '', 'final': {'fx_incomplete': False},
        'statements': [{'account_id': 'U1', 'report': {
            'currency_bookings': bookings,
            'currency_balances': {'USD': balance} if balance else {}}}]})
    return [re.findall(r'<t[dh][^>]*>(.*?)</t[dh]>', line)
            for line in re.findall(r'<tr[^>]*>(.*?)</tr>', page)]


def test_outflow_and_repaid_debt_show_the_value_of_the_day_in_one_column():
    rows = _rows([
        _booking(100, 90),
        _booking(-150, 141, 138, 'C;O', time='2025-03-08 10:00:00'),
        _booking(50, 46, 47, 'C', time='2025-03-09 10:00:00'),
    ], {'opening': 0.0, 'closing': 0.0})
    assert rows[1][1:5] == ['Anfangsbestand', '', '', '0,00']
    assert rows[2][3:] == ['100,00', '100,00', '0,90000', '90,00', '', '']
    assert rows[3][3:] == ['-150,00', '-50,00', '0,94000', '-141,00', '138,00', '3,00']
    assert rows[4][3:] == ['50,00', '0,00', '0,92000', '46,00', '47,00', '1,00']
    assert rows[5][1] == 'Endbestand laut Kontoauszug'
    assert rows[-1] == ['Ergebnis USD', '4,00']


def test_booking_missing_at_ibkr_is_shown_instead_of_a_wrong_balance():
    rows = _rows([_booking(100, 90)], {'opening': 10.0, 'closing': 135.5})
    assert rows[3][1:5] == [
        'In den Devisenbuchungen von Interactive Brokers nicht enthalten', '',
        '25,50', '135,50']
    assert rows[4][4] == '135,50'


def test_without_known_balance_the_column_is_left_out():
    rows = _rows([_booking(100, 90)])
    assert not any('Saldo' in cell for cell in rows[0])
    assert rows[1][3:] == ['100,00', '0,90000', '90,00', '', '']
    assert len(rows) == 5


def test_bookings_are_named_like_in_the_statement():
    texts = ['OPT: -1 MUSA  250530P00040000', 'STK: 25 DEMO', 'Net cash activity',
             'CommissAdj#', 'DEMO(US01) CASH DIVIDEND USD 0.25 PER SHARE']
    rows = _rows([_booking(1, 1, text=text) for text in texts]
                 + [_booking(1, 1, text='Net cash activity', activity='DINT')])
    assert [row[1] for row in rows[1:7]] == [
        'Verkauf 1 MUSA 30MAY25 40 P', 'Kauf 25 DEMO', 'Zinsen, Ein- oder Auszahlung',
        'Gebührenkorrektur', 'DEMO(US01) CASH DIVIDEND USD 0.25 PER SHARE',
        'Zinsen und Leihgebühren']


def _ledger(kind, start, end, amount=''):
    return {'kind': kind, 'currency': 'USD', 'periodFrom': start, 'periodTo': end,
            'amount': amount}


def test_balances_span_all_exports_of_the_tax_year_only():
    rows = [_ledger('start', '2024-07-01', '2024-12-31', '7'),
            _ledger('end', '2024-07-01', '2024-12-31', '9'),
            _ledger('start', '2024-01-01', '2024-06-30', '5'),
            _ledger('end', '2024-01-01', '2024-06-30', '7'),
            _ledger('start', '2023-01-01', '2023-12-31', '1')]
    assert calculate_tax_report.currency_balances(rows, 2024) == {
        'USD': {'opening': 5.0, 'closing': 9.0}}
    rows.append(_ledger('missing', '2024-07-01', '2024-12-31'))
    assert calculate_tax_report.currency_balances(rows, 2024) == {}


def test_balance_of_an_earlier_export_is_not_the_closing_of_the_year():
    rows = [_ledger('start', '2024-01-01', '2024-06-30', '5'),
            _ledger('end', '2024-01-01', '2024-06-30', '7'),
            _ledger('start', '2024-07-01', '2024-12-31', '7')]
    assert calculate_tax_report.currency_balances(rows, 2024)['USD']['closing'] is None


def test_export_reaching_back_belongs_to_the_year_it_ends_in():
    rows = [_ledger('start', '2023-07-01', '2024-06-30', '5'),
            _ledger('end', '2023-07-01', '2024-06-30', '7'),
            _ledger('start', '2024-07-01', '2024-12-31', '7'),
            _ledger('end', '2024-07-01', '2024-12-31', '9')]
    assert calculate_tax_report.currency_balances(rows, 2024) == {
        'USD': {'opening': 5.0, 'closing': 9.0}}


def test_equal_amounts_of_different_kind_on_a_day_are_not_named():
    rows = [{'kind': 'booking', 'reportDate': '2024-05-03', 'currency': 'USD',
             'amount': '100', 'activityCode': code} for code in ('DEP', 'CINT')]
    key = ('2024-05-03', 'USD', 100.0)
    assert calculate_tax_report.cash_activities(rows[:1]) == {key: 'DEP'}
    assert calculate_tax_report.cash_activities(rows) == {key: ''}
