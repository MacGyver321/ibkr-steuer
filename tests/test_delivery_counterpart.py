"""Orange Gegenseite bei Andienung und Ausübung in der Aufstellung."""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import calculate_tax_report  # noqa: E402
import html_report  # noqa: E402
import tax_office_report  # noqa: E402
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
    return [re.sub(r'<[^>]+>', '|', re.sub('</?a[^>]*>', '', row))
            for row in re.findall(r'<tr class="counterpart">.*?</tr>', html, re.S)]


def test_both_sides_of_an_assignment_name_each_other():
    html = _export(_assigned_put()).session_state['export_cache']['tax_office']
    rows = _orange(html)
    assert len(rows) == 2, rows
    # Eingerückt in einer Zeile, ohne Hinweis darunter.
    assert 'note counterpart' not in html
    at_stock, = [row for row in rows if 'XYZ 21MAR25 40 P' in row]
    assert '|└─ Option XYZ 21MAR25 40 P||' in at_stock
    assert '|Prämie| 249,00 EUR|' in at_stock
    at_option, = [row for row in rows if row != at_stock]
    assert '|└─ Aktie XYZ|' in at_option
    assert '|100|' in at_option and '|40,00|' in at_option


def test_counterpart_comes_before_the_lots_of_its_closing():
    row = {'symbol': 'XYZ', 'reason': 'A', 'assetCategory': 'STK',
           'buySell': 'BUY', 'quantity': 100, 'tradePrice': 40}
    openings = [{'dateTime': f'2025-03-0{day} 10:00:00', 'buySell': 'SELL',
                 'quantity': 1, 'tradePrice': 2, 'ibCommission': 0,
                 'derived': False} for day in (3, 4)]
    trades = [{'symbol': 'XYZ P', 'assetCategory': 'OPT', 'source': 'trade',
               'dateTime': f'2025-03-1{day} 10:00:00', 'openings': [opening],
               'quantity': 1, 'tradePrice': 0, 'currency': 'EUR', 'pnl_eur': 1,
               'openClose': 'C', 'counterpart': row}
              for day, opening in enumerate(openings)]
    html = tax_office_report._contract(trades, {})
    assert re.findall(r'<tr class="(closing|counterpart|lot)"', html) == [
        'closing', 'counterpart', 'lot'] * 2
    assert all('|├─ Aktie XYZ|' in line for line in _orange(html))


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
    assert '>Prämie aus Vorjahr</td>' in html
    assert '>in 2024 zu versteuern</td>' in html and '>1 Stück</td>' in html


def _lines(html, contract):
    """Zeilen eines Kontrakts als Text, Zellen durch | getrennt."""
    body, = [part for part in re.findall(r'<tbody>.*?</tbody>', html, re.S)
             if re.search(rf'<tr class="contract"><td[^>]*>{contract}', part)]
    return [re.sub(r'\|+', '|', re.sub(r'<[^>]+>', '|', row))
            for row in re.findall(r'<tr.*?</tr>', body, re.S)]


def test_assigned_option_shows_its_sale_and_both_sides_say_assignment():
    html = _export(_assigned_put()).session_state['export_cache']['tax_office']
    _, sale, assignment, stock = _lines(html, 'XYZ 21MAR25 40 P')
    total, = re.findall(r'<tr class="group"><td[^>]*>Summe .*?</tr>', html)
    assert sale.startswith('|03.03.2025, 10:00:00|')
    assert '|Verkauf|O|-1|100|2,50|' in sale
    assert assignment.startswith('|21.03.2025, 16:20:00|')
    assert '|Andienung|1|100|249,00|249,00|' in assignment
    assert 'Aktie XYZ' in stock and '>249,00<' in total
    delivery = _lines(html, 'XYZ · XYZ AG')[1]
    assert '|Andienung|O; A|100|' in delivery and 'Kauf' not in delivery


def test_counterparts_link_each_other_only_when_both_are_listed():
    def links(html):
        return (re.findall(r'<a class="other" href="#(g-\d+)">', html),
                re.findall(r'id="(g-\d+)"', html))
    both, ids = links(_export(_assigned_put()).session_state['export_cache'][
        'tax_office'])
    assert sorted(both) == sorted(ids) == ['g-2', 'g-3']
    # Die Aktie liegt noch im Depot und steht deshalb nicht im Bericht; der
    # Link öffnet den Verlauf. Ohne Verlauf entfällt er.
    kept = re.sub(r'<(Trade|Lot) [^>]*dateTime="2025-04-01[^>]*>', '',
                  _assigned_put())
    html = _export(kept).session_state['export_cache']['tax_office']
    assert links(html) == (['g-3'], ['g-2']) and 'data-for="g-2 g-3"' in html
    plain = tax_office_report._linked(html)
    assert '└─ Aktie XYZ<' in plain and not links(plain)[0]


def test_link_to_a_repeated_row_has_one_target():
    row = '<td id="g-1"></td><a class="other" href="#g-1">x</a>'
    html = tax_office_report._linked(row + row + '<a class="other" href="#g-2">y</a>')
    assert html.count('id="g-1"') == 1 and html.count('href="#g-1"') == 2
    assert html.endswith('y') and 'g-2' not in html


def _with_dollar_rates(sale_rate):
    """Aufstellung in Dollar; die Andienung ist am Folgetag mit 0,94 gebucht."""
    rates = ''.join(
        f'<ConversionRate reportDate="{day}" fromCurrency="USD" '
        f'toCurrency="EUR" rate="{rate}" />' for day, rate in (
            ('2025-03-03', 0.96), ('2025-03-21', 0.93), ('2025-04-01', sale_rate)))
    sale = _stock('Trade', '4', 'SELL', 'C', '2025-04-01 10:00:00', -100, 45, 749)
    lot = _stock('Lot', '3', 'SELL', '', '2025-04-01 10:00:00', 100, 0, 749,
                 extra=f'openDateTime="{DELIVERED}" ')
    body = _assigned_put()
    assert sale in body and lot in body
    for row in (sale, lot):
        body = body.replace(row, row.replace(
            'fxRateToBase="1"', f'fxRateToBase="{sale_rate}"'))
    # Ein zweites Geschäft mit Korrektur, sonst entfällt der Tageskurs-Schalter.
    bought, sold = '2025-03-03 10:00:00', '2025-04-01 10:00:00'
    other = (_option('Trade', '5', 'BUY', 'O', bought, 1, 5, 0, 50)
             + _option('Trade', '6', 'SELL', 'C', sold, -1, 6, 98, 50)
             + _option('Lot', '5', 'SELL', '', sold, 1, 5.01, 98, 50,
                       openDateTime=bought).replace('cost="98"', 'cost="501"'))
    body = body.replace('</Trades>', other + '</Trades>').replace(
        'currency="EUR"', 'currency="USD"').replace(
        'fxRateToBase="1"', 'fxRateToBase="0.94"')
    return _export(f'{body}<ConversionRates>{rates}</ConversionRates>'
                   ).session_state['export_cache']['tax_office']


def test_delivery_shows_the_rate_of_its_own_day():
    html = _with_dollar_rates(0.94)
    delivery, _, sale = _lines(html, 'XYZ · XYZ AG')[1:4]
    assert '|Andienung|O; A|100|' in delivery and '|0,93000|' in delivery
    assert '|0,94000|' in sale and 'Eröffnung umgerechnet' not in html


def test_delivery_shows_its_rate_even_without_a_correction():
    """Verkauf zufällig zum Kurs des Andienungstags: nichts zu korrigieren."""
    lines = _lines(_with_dollar_rates(0.93), 'XYZ · XYZ AG')
    assert '|Andienung|O; A|100|' in lines[1] and '|0,93000|' in lines[1]


def test_partly_bought_back_option_shows_its_sale_once():
    sold, back = '2025-03-03 10:00:00', '2025-03-10 10:00:00'
    html = _export('<Trades>' + ''.join([
        _option('Trade', '1', 'SELL', 'O', sold, -2, 2.5, 0, 40),
        _option('Trade', '5', 'BUY', 'C', back, 1, 1, 150, 40),
        _option('Lot', '1', 'BUY', '', back, -1, 0, 150, 40, openDateTime=sold),
        _option('Trade', '2', 'BUY', 'C', DELIVERED, 1, 0, 0, 40, notes='A'),
        _option('Lot', '1', 'BUY', '', DELIVERED, -1, 0, 0, 40, openDateTime=sold),
        _stock('Trade', '3', 'BUY', 'O', DELIVERED, 100, 40, 0, notes='A'),
    ]) + '</Trades>').session_state['export_cache']['tax_office']
    lines = _lines(html, 'XYZ 21MAR25 40 P')
    assert [line.count('|Verkauf|') for line in lines].count(1) == 1, lines
    assert '|Verkauf|O|-2|100|' in lines[1]
    assert '10.03.2025' in lines[2] and 'aus #1' in lines[3]
    assert '|Andienung|1|' in lines[4]
    # Ohne verkaufte Aktie steht nur die Option im Bericht.
    assert '├─ |Aktie XYZ' in lines[5] and '└─ aus #1' in lines[6]


def test_assignment_shows_the_sale_named_by_the_closed_lot():
    """Angedient wird laut IBKR der erste Verkauf, zurückgekauft der zweite."""
    first, second = '2025-03-03 10:00:00', '2025-03-04 10:00:00'
    back = '2025-03-25 10:00:00'
    html = _export('<Trades>' + ''.join([
        _option('Trade', '1', 'SELL', 'O', first, -1, 2.5, 0, 40),
        _option('Trade', '2', 'SELL', 'O', second, -1, 5, 0, 40),
        _option('Trade', '3', 'BUY', 'C', DELIVERED, 1, 0, 0, 40, notes='A'),
        _option('Lot', '1', 'BUY', '', DELIVERED, -1, 0, 0, 40, openDateTime=first),
        _stock('Trade', '6', 'BUY', 'O', DELIVERED, 100, 40, 0, notes='A'),
        _option('Trade', '4', 'BUY', 'C', back, 1, 1, 398, 40),
        _option('Lot', '2', 'BUY', '', back, -1, 0, 398, 40, openDateTime=second),
    ]) + '</Trades>').session_state['export_cache']['tax_office']
    lines = _lines(html, 'XYZ 21MAR25 40 P')
    sales = [line for line in lines if '|Verkauf|' in line]
    assert ['|-1|100|2,50|' in line for line in sales] == [True, False], sales
    assignment, = [line for line in lines if '|Andienung|' in line]
    assert '|249,00|249,00|' in assignment


def test_sale_is_left_out_when_the_closed_lot_names_another_one():
    """Schutz, falls die Prämienrechnung doch einen anderen Verkauf nimmt."""
    details = [{'assignment_transaction_id': '3',
                'sells': [{'transactionID': '2', 'closed_quantity': 1}]}]
    for named, proven in (('1', set()), ('2', {'3'})):
        lots = {'3': [{'transactionID': named, 'quantity': 1}]}
        assert calculate_tax_report._proven_sells(details, lots) == proven


def test_euro_amount_stays_open_when_equal_assignments_differ():
    def pairs(*amounts):
        items = {}
        details = []
        for number, euro in enumerate(amounts):
            items[f's{number}'] = {'premium': 249.0, 'transactionID': f'o{number}',
                                   'candidates': ['o0', 'o1']}
            details.append({'assignment_transaction_id': f'o{number}',
                            'premium_raw': 249.0, 'premium_eur': euro})
        calculate_tax_report._name_taxed_premiums(items, details)
        return [item.get('premium_eur') for item in items.values()]
    assert pairs(224.1, 199.2) == [None, None]
    assert pairs(224.1, 224.1) == [224.1, 224.1]


def test_premium_names_its_taxable_amount_in_euro():
    option = {'assetCategory': 'OPT', 'premium': 249.0, 'currency': 'USD',
              'premium_eur': 230.5}
    assert html_report.counterpart_parts(option, 'XYZ P') == (
        'Option XYZ P', [('Prämie', '249,00 USD'), ('steuerlich', '230,50 EUR')])
    # Bei der Ausübung gehört die gezahlte Prämie zur Aktie.
    assert html_report.counterpart_parts(
        {**option, 'premium_eur': None}, 'XYZ P') == (
            'Option XYZ P', [('Prämie', '249,00 USD')])
    assert html_report.counterpart_parts(
        {**option, 'premium': None, 'quantity': 3}, 'XYZ P') == (
            'Option XYZ P, 3 Stück', [])


def test_amounts_of_the_option_start_at_a_column():
    """Prämie unter „Vorgang“, Steuerbetrag unter „Stück“."""
    option = {'assetCategory': 'OPT', 'symbol': 'XYZ P', 'transactionID': '1',
              'premium': 249.0, 'currency': 'USD', 'premium_eur': 230.5}
    def cells(**fields):
        row, = tax_office_report._counterpart_rows({**option, **fields}, '2')
        return [(int(span), re.sub('<[^>]+>', '', text)) for span, text
                in re.findall(r'<td colspan="(\d+)"[^>]*>(.*?)</td>', row)]
    assert cells() == [(2, '└─ Option XYZ P'), (2, 'Prämie 249,00 USD'),
                       (9, 'steuerlich 230,50 EUR')]
    assert cells(premium_eur=None) == [
        (2, '└─ Option XYZ P'), (11, 'Prämie 249,00 USD')]
    assert cells(premium=None) == [(13, '└─ Option XYZ P')]


def test_exchange_rates_keep_five_decimals():
    """Sonst stehen die Kommas der Spalte nicht untereinander."""
    assert html_report._rate(0.952, {'currency': 'USD'}) == '0,95200'
    assert html_report._rate(0.952, {'currency': 'EUR'}) == ''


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
    openings = {trade_id: [{'quantity': 1, 'tradePrice': price, 'buySell': 'BUY',
                            'ibCommission': -1.5}]
                for trade_id, price in (('1', 1.0), ('2', 3.0))}
    pairs = calculate_tax_report._delivery_counterparts(trades, openings)
    assert pairs['3']['premium'] is None and pairs['4']['premium'] is None
    openings['2'][0]['tradePrice'] = 1.0
    pairs = calculate_tax_report._delivery_counterparts(trades, openings)
    assert pairs['3']['premium'] == 101.5  # gezahlt samt Gebühr


def test_unclear_pairs_stay_open():
    for trades in (
            [_put('1', '5'), _put('2', '6'), _delivered('3'), _delivered('4')],
            [_put('1', '5'), _delivered('2', side='BUY')],
            [_put('1', '5'), _delivered('2', accountId='U2')],
            [{**_put('1', '5'), 'dateTime': ''},
             {**_delivered('2'), 'dateTime': ''}],
            [_put('1', '5')]):
        assert calculate_tax_report._delivery_counterparts(trades, {}) == {}
