"""Verlauf einer Andienung im Overlay der Aufstellung."""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import assignment_history  # noqa: E402
from test_delivery_counterpart import (  # noqa: E402
    DELIVERED, _assigned_put, _stock)
from test_html_report import _export, _option  # noqa: E402


def _report(trades):
    return _export(trades).session_state['export_cache']['tax_office']


def _histories(html):
    """Zeilen je Verlauf, Zellen durch | getrennt."""
    return [[re.sub('<[^>]+>', '', row.replace('</td>', '|'))
             for row in re.findall('<tr.*?</tr>', table, re.S)[1:]]
            for table in re.findall('<template[^>]*>(.*?)</template>', html, re.S)]


def test_history_leads_from_the_sold_option_to_the_sold_stock():
    html = _report(_assigned_put())
    assert _histories(html) == [[
        '03.03.2025|Option XYZ 21MAR25 40 P verkauft|1|100|2,50|-1,00|249,00'
        '|1,00000|249,00||249,00|',
        '21.03.2025|Andienung, Aktien erhalten|100|1|40,00|0,00|-4.000,00'
        '|1,00000|-4.000,00|||',
        '01.04.2025|Aktien verkauft|100|1|45,00|0,00|4.500,00'
        '|1,00000|4.500,00|500,00||',
        '|Summe|||||749,00||749,00|500,00|249,00|']]
    assert 'Aktiengewinn in Zeile 19 und 20, Prämie in Zeile 19.' in html


def test_history_is_reachable_from_both_sides():
    html = _report(_assigned_put())
    targets, = re.findall('<template data-for="([^"]+)"', html)
    assert targets.split() == ['g-2', 'g-3']


def test_history_ends_with_the_shares_still_held():
    sold_later = re.sub(r'<(Trade|Lot) [^>]*dateTime="2025-04-01[^>]*/>', '',
                        _assigned_put())
    html = _report(sold_later)
    history, = _histories(html)
    assert history[-1] == '|Noch im Bestand (Stück bei Lieferung)|100|||||||||'
    assert not any('Summe' in row for row in history)
    # Die Aktie hat keine eigene Zeile, der Verlauf öffnet sich trotzdem.
    assert 'href="#g-3"' in html and 'id="g-3"' not in html


def test_partial_sales_have_their_own_steps():
    half = [_stock('Trade', tid, 'SELL', 'C', when, -50, price, pnl)
            + _stock('Lot', '3', 'SELL', '', when, 50, 0, pnl,
                     extra=f'openDateTime="{DELIVERED}" ')
            for tid, when, price, pnl in (
                ('4', '2025-04-01 10:00:00', 45, 374.5),
                ('5', '2025-04-02 10:00:00', 38, 24.5))]
    trades = re.sub(r'<(Trade|Lot) [^>]*dateTime="2025-04-01[^>]*/>', '',
                    _assigned_put()).replace('</Trades>', ''.join(half) + '</Trades>')
    history, = _histories(_report(trades))
    assert [row.split('|')[1:3] + row.split('|')[9:10] for row in history[2:]] == [
        ['Aktien verkauft', '50', '250,00'], ['Aktien verkauft', '50', '-100,00'],
        ['Summe', '', '150,00']]


def _row(**fields):
    return {'source': 'trades', 'assetCategory': 'STK', 'currency': 'EUR', **fields}


def _case(**premium):
    """Zeilen des Berichts zu einem Put, dessen Aktien im Depot liegen."""
    sell = {'transactionID': '1', 'buySell': 'SELL', 'quantity': 1, 'multiplier': 100,
            'tradePrice': 2.5, 'ibCommission': -1.0, 'fxRateToBase': 1,
            'dateTime': '2024-12-03 10:00:00'}
    stock = {'transactionID': '3', 'buySell': 'BUY', 'quantity': 100,
             'tradePrice': 40.0, 'commission_booked': 0.0, 'currency': 'EUR',
             'dateTime': DELIVERED, 'candidates': ['2'], 'subCategory': ''}
    return _row(source='stillhalter_korrektur', assetCategory='OPT',
                closingTransactionID='2', counterpart=stock,
                **{'pnl_eur': 249.0, 'openings': [sell], **premium})


def _build(rows, switched_off=()):
    return assignment_history.histories(
        {'Topf2': rows}, {'tax_year': 2025, 'switched_off': switched_off},
        lambda row: 'XYZ 40 P').get('2')


def test_premium_of_another_year_names_that_year():
    table = _build([_case()])
    assert '>(2024) 249,00<' in table
    assert 'Die Prämie aus 2024 gehört in die Steuererklärung 2024.' in table
    assert '(2024)' not in _build([_case()], ['zufluss'])


def test_no_history_when_the_steps_do_not_add_up():
    assert _build([_case()])
    assert _build([_case(pnl_eur=300.0)]) is None
    assert _build([_case(openings=[])]) is None


def test_assigned_call_delivers_the_shares_bought_before():
    call = _case()
    call['counterpart'].update(buySell='SELL')
    bought = {'transactionID': '9', 'buySell': 'BUY', 'quantity': 100,
              'tradePrice': 35.0, 'ibCommission': -1.0, 'fxRateToBase': 1,
              'dateTime': '2024-05-02 10:00:00'}
    delivery = _row(transactionID='3', topf='Topf1', buySell='SELL', quantity=-100,
                    tradePrice=40.0, commission_booked=0.0, pnl_eur=499.0,
                    dateTime=DELIVERED, openings=[bought])
    labels = re.findall('</td><td>([^<]+)</td>', _build([call, delivery]))
    assert labels == ['Aktien gekauft', 'Option XYZ 40 P verkauft',
                      'Andienung, Aktien geliefert', 'Summe']


def test_steps_use_the_rates_of_the_trading_days():
    """Die Kurskorrektur des Berichts steckt in den Wechselkursen der Schritte."""
    put = _case(currency='USD', pnl_eur=239.04)
    put['openings'][0]['fxRateToBase'] = 0.96
    put['counterpart']['currency'] = 'USD'
    delivered = {**put['counterpart'], 'ibCommission': 0.0,
                 'fxRateToBase': 0.94, 'used_rate': 0.93}
    sale = _row(transactionID='4', topf='Topf1', currency='USD', buySell='SELL',
                quantity=-100, tradePrice=45.0, commission_booked=0.0,
                fxRateToBase=0.92, pnl_eur=460.0, openings=[delivered],
                dateTime='2025-04-01 10:00:00')
    correction = {'source': 'tageskurs_korrektur', 'closingTransactionID': '4',
                  'pnl_eur': -40.0, 'correction_rates': {'opening': (0.93, '')}}
    table = _build([put, sale, correction])
    assert '>-3.720,00<' in table and '>4.140,00<' in table
    assert '>420,00<' in table and '>0,93000<' in table
    # Ohne die Korrektur gingen die gezeigten Schritte nicht auf.
    assert _build([put, sale]) is None


def _held(*rows):
    """Prämie aus ``_case``, dazu spätere Zeilen der Aktie XYZ."""
    put = _case()
    put['counterpart'].update(symbol='XYZ', isin='US1')
    return _build([put, *rows])


def _sale(quantity=100, price=45.0, pnl=500.0, **opening):
    lots = [{'transactionID': '3', 'buySell': 'BUY', 'quantity': quantity,
             'tradePrice': 40.0, 'ibCommission': 0.0, 'fxRateToBase': 1,
             'dateTime': DELIVERED, **opening}]
    return _row(transactionID='4', symbol='XYZ', openClose='C', topf='Topf1',
                buySell='SELL', quantity=-quantity, tradePrice=price,
                commission_booked=0.0, pnl_eur=pnl, openings=lots,
                dateTime='2025-04-01 10:00:00')


def test_no_history_after_a_stock_split():
    assert 'Summe' in _held(_sale())
    # Split 4:1, danach 100 der nun 400 Stück verkauft.
    assert _held(_sale(price=11.0, pnl=100.0, tradePrice=10.0)) is None


def test_no_history_when_a_later_sale_does_not_name_its_purchase():
    """Sonst stünde „Noch im Bestand“ bei längst verkauften Aktien."""
    assert 'Noch im Bestand' in _held()
    assert _held({**_sale(), 'openings': []}) is None
    assert _held(_sale(transactionID='')) is None
    assert _held({**_sale(), 'openings': [], 'openClose': ''}) is None
    renamed = {**_sale(), 'openings': [], 'symbol': 'NEU', 'isin': 'US1'}
    assert _held(renamed) is None
    assert 'Noch im Bestand' in _held({**renamed, 'isin': 'US2'})


def test_form_line_follows_the_result_of_the_whole_sale():
    """Angediente Hälfte mit Gewinn, zusammen verkauft mit Verlust."""
    sale = _sale(quantity=200, pnl=-1000.0)
    lot = sale['openings'][0]
    sale['openings'] = [{**lot, 'quantity': 100},
                        {**lot, 'quantity': 100, 'transactionID': '8', 'tradePrice': 60.0}]
    table = _held(sale)
    assert '>500,00<' in table and 'Aktienverlust in Zeile 19 und 23' in table
    assert 'Aktiengewinn' not in table
