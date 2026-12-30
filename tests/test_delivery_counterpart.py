"""Orange Gegenseite bei Andienung und Ausübung in der Aufstellung."""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import calculate_tax_report  # noqa: E402
import html_report  # noqa: E402
from test_app_ui import (  # noqa: E402
    assert_no_exception, make_dataset, make_xml, run_app)
from test_html_report import _export, _option  # noqa: E402

DELIVERED = '2025-03-21 16:20:00'


def _stock(tag, tid, side, code, when, quantity, price, pnl, notes='', extra=''):
    level = 'CLOSED_LOT' if tag == 'Lot' else 'EXECUTION'
    return (
        f'<{tag} accountId="U123" assetCategory="STK" subCategory="COMMON" '
        f'symbol="XYZ" description="XYZ AG" conid="9" isin="US0000000009" '
        f'currency="EUR" fxRateToBase="1" multiplier="1" tradeID="{tid}" '
        f'transactionID="{tid}" buySell="{side}" openCloseIndicator="{code}" '
        f'dateTime="{when}" tradeDate="{when[:10]}" reportDate="{when[:10]}" '
        f'quantity="{quantity}" tradePrice="{price}" closePrice="{price}" '
        f'proceeds="{-quantity * price}" cost="{quantity * price}" '
        f'fifoPnlRealized="{pnl}" ibCommission="0" notes="{notes}" '
        f'levelOfDetail="{level}" transactionType="ExchTrade" {extra}/>')


def _assigned_put():
    """Put für 2,50 verkauft, zu 40 angedient, Aktien zu 45 verkauft."""
    sold, stock_sold = '2025-03-03 10:00:00', '2025-04-01 10:00:00'
    return '<Trades>' + ''.join([
        _option('Trade', '1', 'SELL', 'O', sold, -1, 2.5, 0, 40),
        _option('Trade', '2', 'BUY', 'C', DELIVERED, 1, 0, 0, 40, notes='A'),
        _option('Lot', '1', 'BUY', '', DELIVERED, -1, 0, 0, 40, openDateTime=sold),
        _stock('Trade', '3', 'BUY', 'O', DELIVERED, 100, 40, 0, notes='A'),
        _stock('Trade', '4', 'SELL', 'C', stock_sold, -100, 45, 749),
        _stock('Lot', '3', 'SELL', '', stock_sold, 100, 0, 749,
               extra=f'openDateTime="{DELIVERED}" '),
    ]) + '</Trades>'


def _orange(html):
    return [re.sub(r'<[^>]+>', '|', row) for row in re.findall(
        r'<tr class="counterpart">.*?</tr>(?:<tr class="note.*?</tr>)?', html, re.S)]


def test_both_sides_of_an_assignment_name_each_other():
    html = _export(_assigned_put()).session_state['export_cache']['tax_office']
    rows = _orange(html)
    assert len(rows) == 2, rows
    assert all('|Andienung|' in row for row in rows)
    at_stock, = [row for row in rows if 'XYZ 21MAR25 40 P' in row]
    assert 'Prämie 2,50 je Stück' in at_stock
    at_option, = [row for row in rows if row != at_stock]
    assert at_option.count('XYZ') == 1  # kein Hinweis, der nur das Symbol nennt
    assert '|100|' in at_option and '|40,00|' in at_option


def test_assigned_option_of_prior_year_names_the_year_of_its_sale():
    """Die Zeile trägt den Tag der Andienung, die Prämie gehört ins Vorjahr."""
    sold = '2024-12-20 10:00:00'
    prior = '<Trades>' + _option('Trade', '1', 'SELL', 'O', sold, -1, 2.5, 0, 40
                                 ) + '</Trades>'
    body = '<Trades>' + ''.join([
        _option('Trade', '2', 'BUY', 'C', DELIVERED, 1, 0, 0, 40, notes='A'),
        _option('Lot', '1', 'BUY', '', DELIVERED, -1, 0, 0, 40, openDateTime=sold),
        _stock('Trade', '3', 'BUY', 'O', DELIVERED, 100, 40, 0, notes='A'),
    ]) + '</Trades>'
    at = run_app(make_dataset([
        ('2024.xml', make_xml(body=prior, from_date='2024-01-01',
                              to_date='2024-12-31')),
        ('2025.xml', make_xml(body=body))]), nav='export')
    assert_no_exception(at, 'Export')
    html = at.session_state['export_cache']['tax_office']
    assert 'Prämie aus Vorjahr, in 2024 zu versteuern: 1 Stück<' in html


def test_option_is_named_by_what_happened_to_it():
    for reason, label in (('A', 'Andienung'), ('Ex', 'Ausübung')):
        option = {'assetCategory': 'OPT', 'reason': reason, 'premium': 2.5}
        assert html_report.counterpart_text(option, 'XYZ 21MAR25 40 P') == (
            label, 'XYZ 21MAR25 40 P, Prämie 2,50 je Stück')


def _trade(tid, category, **fields):
    return {'transactionID': tid, 'assetCategory': category, 'accountId': 'U1',
            'dateTime': DELIVERED, 'notes': 'Ex', 'multiplier': '100', **fields}


def _put(tid, conid, **fields):
    return _trade(tid, 'OPT', conid=conid, underlyingConid='9', strike='40',
                  putCall='P', quantity='-1', buySell='SELL', **fields)


def _delivered(tid, side='SELL', **fields):
    return _trade(tid, 'STK', conid='9', tradePrice='40', quantity='100',
                  buySell=side, **fields)


def test_exercised_put_belongs_to_the_sale_of_the_stock():
    pairs = calculate_tax_report._delivery_counterparts(
        [_put('1', '5'), _delivered('2')], {})
    assert (pairs['1']['assetCategory'], pairs['2']['strike']) == ('STK', '40')


def test_assigned_call_belongs_to_the_sale_of_the_stock():
    call = {**_put('1', '5'), 'putCall': 'C', 'notes': 'A'}
    for side, matches in (('SELL', True), ('BUY', False)):
        stock = {**_delivered('2', side=side), 'notes': 'A'}
        assert bool(calculate_tax_report._delivery_counterparts(
            [call, stock], {})) is matches


def test_different_premiums_of_equal_assignments_are_not_guessed():
    trades = [_put('1', '5'), _put('2', '5'), _delivered('3'), _delivered('4')]
    openings = {trade_id: [{'quantity': 1, 'tradePrice': price}]
                for trade_id, price in (('1', 1.0), ('2', 3.0))}
    pairs = calculate_tax_report._delivery_counterparts(trades, openings)
    assert pairs['3']['premium'] is None and pairs['4']['premium'] is None
    openings['2'][0]['tradePrice'] = 1.0
    pairs = calculate_tax_report._delivery_counterparts(trades, openings)
    assert pairs['3']['premium'] == 1.0


def test_unclear_pairs_stay_open():
    for trades in (
            [_put('1', '5'), _put('2', '6'), _delivered('3'), _delivered('4')],
            [_put('1', '5'), _delivered('2', side='BUY')],
            [_put('1', '5'), _delivered('2', accountId='U2')],
            [{**_put('1', '5'), 'dateTime': ''},
             {**_delivered('2'), 'dateTime': ''}],
            [_put('1', '5')]):
        assert calculate_tax_report._delivery_counterparts(trades, {}) == {}
