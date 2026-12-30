"""Aufstellung für das Finanzamt und Formularzeilen 21 und 24 bis 2024."""
import io
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import calculate_tax_report  # noqa: E402
import tax_office_report  # noqa: E402
import ui_model  # noqa: E402
from openpyxl import load_workbook

from test_app_ui import (  # noqa: E402
    TRANSFERRED_STOCK_BODY, assert_no_exception, make_dataset, make_xml, run_app)
from test_html_report import _contracts, _direct, _final, _option  # noqa: E402


def _body(year):
    """Short Put +97 und Short Put -52, Long Put -121 und Long Put +48."""
    def trade(tid, first, second, prices, pnl, strike, notes=''):
        opened, closed = f'{year}-03-03 10:00:00', f'{year}-03-05 11:00:00'
        sign = 1 if first == 'BUY' else -1
        return [
            _option('Trade', tid, first, 'O', opened, sign, prices[0], 0, strike),
            _option('Trade', tid + '9', second, 'C', closed, -sign, prices[1],
                    pnl, strike, notes=notes),
            _option('Lot', tid, second, '', closed, sign, 0, pnl, strike,
                    openDateTime=opened)]
    return ('<Trades>' + ''.join(
        trade('11', 'SELL', 'BUY', (2, 1), 98, 40)
        + trade('12', 'SELL', 'BUY', (2.5, 3), -52, 41)
        + trade('13', 'BUY', 'SELL', (1.2, 0), -121, 42, notes='Ep')
        + trade('14', 'BUY', 'SELL', (1, 1.5), 48, 43)) + '</Trades>').replace(
            '2025-', f'{year}-')


def _export(year, body=None):
    xml = make_xml(body=body or _body(year)).replace('2025', str(year))
    at = run_app(make_dataset([('a.xml', xml)]), nav='export')
    assert_no_exception(at, 'Export')
    return at.session_state['export_cache']


def _form(html):
    """Beträge der Anlage KAP je Zeile."""
    return dict(re.findall(
        r'<td class="line">Zeile (\d+)</td>.*?<td class="num">([^<]+) EUR', html))


def test_form_until_2024_keeps_derivative_losses_in_line_24():
    form = _form(_export(2022)['tax_office'])
    assert (form['19'], form['21'], form['22'], form['24']) == (
        '94,00', '94,00', '52,00', '121,00')


def test_old_form_is_only_in_the_exports_not_in_the_interface():
    xml = make_xml(body=_body(2022)).replace('2025', '2022')
    for page in ('overview', 'kap'):
        at = run_app(make_dataset([('a.xml', xml)]), nav=page)
        assert_no_exception(at, page)
        texts = ' '.join(m.value for m in at.markdown)
        assert 'diese Werte eintragen' not in texts
        assert 'Zeile 24' not in texts and '121,00' not in texts
        assert 'Die Formularwerte zum Übertragen' not in texts
        if page == 'overview':
            assert 'Zum Eintragen für 2022 die Aufstellung' in texts
    exports = _export(2022)
    assert _form(exports['tax_office'])['24'] == '121,00'
    summary = load_workbook(io.BytesIO(exports['xlsx']))['Zusammenfassung']
    assert any('Zeile 24' in str(row[1]) and row[2] == 121
               for row in summary.values)


def _closing_rows(html, title):
    """Zeilen am Ende eines Abschnitts als (Beschriftung, Betrag)."""
    section = html[html.index(f'>{title}</h2>'):]
    section = section[:section.index('</table></div></details>',
                                     section.index('<tr class="total"'))]
    return [tuple(re.sub('<[^>]+>', '', cell) for cell in cells)
            for cells in re.findall(
                r'<tr class="(?:part|total)"><td[^>]*>(.*?)</td>'
                r'<td[^>]*>(.*?)</td></tr>', section)]


def test_section_total_names_gains_and_losses_like_the_composition():
    html = _export(2022)['tax_office']
    title = 'Termingeschäfte (gekaufte Optionen, Futures, CFDs)'
    assert _closing_rows(html, title) == [
        ('Gewinne', '48,00'), ('Verluste', '-121,00'),
        (f'Summe {title}', '-73,00')]
    composition = html.split('id="zusammensetzung"')[1].split('</table>')[0]
    row = re.search(r'<td>Termingeschäfte.*?</tr>', composition).group()
    assert '48,00' in row and '-121,00' in row


def test_minor_corrections_are_named_so_that_the_section_adds_up():
    """Korrekturen unter einem halben Cent stehen gesammelt am Ende."""
    row = {'symbol': 'AAA', 'assetCategory': 'STK'}
    minor = {**row, 'source': 'tageskurs_korrektur', 'is_minor': True,
             'pnl_eur': 0.004}
    html = _direct(
        {'Topf1': [{**row, 'source': 'trades', 'pnl_eur': 10.0}, *[minor] * 5]},
        final=_final(stocks_gain=10.02))
    assert _closing_rows(html, 'Aktien') == [
        ('Wechselkurs-Korrekturen unter 0,5 Cent, zusammengefasst', '0,02'),
        ('Gewinne', '10,02'), ('Verluste', '0,00'),
        ('Summe Aktien', '10,02')]
    contract, = _contracts(html)
    assert 'Wechselkurs-Korrektur' not in contract


def test_export_collects_minor_corrections_only_in_the_report():
    """Drei Aktien, deren Wechselkurs-Korrektur je 0,004 EUR beträgt."""
    def rows(number):
        base = (f'assetCategory="STK" subCategory="COMMON" symbol="S{number}" '
                f'description="S{number}" conid="{number}" isin="US000000000{number}" '
                'currency="USD" multiplier="1" ')

        def line(tag, tid, side, code, day, quantity, price, pnl, rate, extra):
            level = 'CLOSED_LOT' if tag == 'Lot' else 'EXECUTION'
            return (
                f'<{tag} {base}tradeID="{tid}" transactionID="{tid}" '
                f'buySell="{side}" openCloseIndicator="{code}" '
                f'dateTime="{day} 10:00:00" tradeDate="{day}" reportDate="{day}" '
                f'quantity="{quantity}" tradePrice="{price}" '
                f'proceeds="{-quantity * price}" cost="100" '
                f'fifoPnlRealized="{pnl}" fxRateToBase="{rate}" ibCommission="0" '
                f'levelOfDetail="{level}" transactionType="ExchTrade" {extra}/>')
        opened, closed = '2025-03-03', '2025-03-05'
        return ''.join((
            line('Trade', f'{number}1', 'BUY', 'O', opened, 1, 100, 0, 0.9, ''),
            line('Trade', f'{number}2', 'SELL', 'C', closed, -1, 110, 10,
                 0.90004, ''),
            line('Lot', f'{number}1', 'SELL', '', closed, 1, 100, 10, 0.90004,
                 f'openDateTime="{opened} 10:00:00"')))
    exports = _export(2025, f'<Trades>{rows(1)}{rows(2)}{rows(3)}</Trades>')
    html = exports['tax_office']
    assert _closing_rows(html, 'Aktien')[0] == (
        'Wechselkurs-Korrekturen unter 0,5 Cent, zusammengefasst', '0,01')
    assert _closing_rows(html, 'Aktien')[-1][1] == '27,01'
    assert 'steht in der Zeile „Wechselkurs-Korrektur“' not in html
    workbook = load_workbook(io.BytesIO(exports['xlsx']))
    assert not any('Tageskurs-Korrektur (' in str(cell)
                   for sheet in workbook for row in sheet.values for cell in row)


def test_many_rows_do_not_hide_a_wrong_total():
    rows = [{'symbol': 'AAA', 'source': 'trades', 'pnl_eur': 1.0}] * 2000
    html = _direct({'Topf1': rows}, final=_final(stocks_gain=2009.0))
    assert _closing_rows(html, 'Aktien') == [('Summe Aktien', '2.000,00')]


def test_options_without_a_known_side_do_not_mix_into_other_investments():
    rows = [{'symbol': 'BND', 'assetCategory': 'BOND', 'source': 'trades',
             'pnl_eur': 10.0},
            {'symbol': 'XYZ', 'assetCategory': 'OPT', 'source': 'pnl_summary',
             'pnl_eur': 0.0}]
    html = _direct({'Topf2': rows}, final=_final(
        options_gain=111.0, options_loss=-100.0, derivatives_open=200.0))
    assert _closing_rows(html, 'Übrige Kapitalanlagen') == [
        ('Summe Übrige Kapitalanlagen', '10,00')]


def test_treasury_bills_have_their_own_section_with_the_purchase():
    title = 'T-Bills (US-Schatzwechsel)'
    purchase = {'dateTime': '2025-01-02 10:00:00', 'buySell': 'BUY',
                'quantity': 6000.0, 'tradePrice': 98.5, 'ibCommission': -5.0,
                'fxRateToBase': 0.95, 'openClose': 'O', 'notes': '',
                'derived': False}
    bond = {'symbol': 'BND', 'assetCategory': 'BOND', 'source': 'trades',
            'pnl_eur': 10.0}
    html = _direct({'Topf2': [bond, {
        'symbol': 'B1', 'assetCategory': 'BILL', 'source': 'tbill_maturity',
        'currency': 'USD', 'dateTime': '2025-06-02', 'openClose': 'C',
        'pnl_eur': 7.0, 'openings': [purchase]}]},
        final=_final(options_gain=18.0, tbill_gain=7.0))
    assert _closing_rows(html, title) == [
        ('Gewinne', '7,00'), ('Verluste', '0,00'), (f'Summe {title}', '7,00')]
    assert _closing_rows(html, 'Übrige Kapitalanlagen')[0] == ('Gewinne', '10,00')
    bill, = [c for c in _contracts(html) if '|B1|' in c]
    assert '|Kauf|' in bill and '|98,50|' in bill and '|-5,00|' in bill
    assert bill.index('|Kauf|') < bill.index('Rückzahlung')
    composition = html.split('id="zusammensetzung"')[1].split('</table>')[0]
    row = re.search(r'<td>T-Bills.*?</tr>', composition).group()
    assert '7,00' in row and '<td>19</td>' in row


def test_without_treasury_bills_their_section_is_missing():
    assert 'T-Bill' not in _export(2022)['tax_office']


def test_premiums_of_earlier_years_explain_a_negative_gain():
    rows = [{'symbol': 'XYZ', 'assetCategory': 'OPT', 'source': source,
             'pnl_eur': value} for source, value in (
                 ('stillhalter_korrektur', 300.0), ('zufluss_korrektur', -500.0))]
    html = _direct({'Topf2': rows}, final=_final(
        stillhalter_gain=-200.0, options_gain=-199.0))
    title = 'Stillhaltergeschäfte (verkaufte Optionen)'
    assert _closing_rows(html, title)[0] == (
        'Gewinne, nach Abzug der Prämien aus Vorjahren', '-200,00')
    fee_above_premium = _direct({'Topf2': [
        {**rows[0], 'pnl_eur': -0.5}]}, final=_final(
            stillhalter_gain=-0.5, options_gain=0.5))
    assert _closing_rows(fee_above_premium, title)[0] == ('Gewinne', '-0,50')


def test_open_premium_names_the_law_that_taxes_it():
    html = _direct({'Topf2': [{
        'symbol': 'XYZ', 'assetCategory': 'OPT', 'source': 'zufluss',
        'pnl_eur': 5.0, 'description': calculate_tax_report.open_premium_text(
            {'putCall': 'P'})}]})
    assert 'Zufluss-Prämie (Put, § 20 Abs. 1 Nr. 11 EStG, offene Position)' in html


def test_section_without_matching_values_shows_only_its_total():
    rows = [{'symbol': 'AAA', 'source': 'trades', 'pnl_eur': 10.0}]
    html = _direct({'Topf1': rows},
                   final=_final(stocks_gain=500.0, stocks_loss=0.0))
    assert _closing_rows(html, 'Aktien') == [('Summe Aktien', '10,00')]


def test_fund_total_names_gains_and_losses():
    rows = [{'symbol': 'FND', 'source': 'trades', 'pnl_eur': 30.0},
            {'symbol': 'FND', 'source': 'trades', 'pnl_eur': -5.0}]
    html = _direct({'KAP-INV': rows},
                   final=_final(funds_gain=30.0, funds_loss=-5.0))
    labels = [row[:2] for row in _closing_rows(
        html, 'Investmentfonds (Anlage KAP-INV, vor Teilfreistellung)')]
    assert labels[:2] == [('Gewinne', '30,00'), ('Verluste', '-5,00')]


def test_overview_from_2025_has_the_values_to_copy():
    at = run_app(make_dataset([('a.xml', make_xml(body=_body(2025)))]),
                 nav='overview')
    assert any('Die Formularwerte zum Übertragen' in m.value
               for m in at.markdown)


def test_form_from_2025_has_no_line_24():
    form = _form(_export(2025)['tax_office'])
    assert (form['19'], form['22']) == ('-27,00', '173,00')
    assert '21' not in form and '24' not in form


def test_every_trade_is_found_by_time_and_code_of_the_statement():
    report = _export(2022)['tax_office']
    rows = [re.sub(r'<[^>]+>', '|', row).replace('||', '|')
            for row in re.findall(r'<tr class="(?:opening|closing)">.*?</tr>', report)]
    opening, closing = [
        row for row in rows if '|1,20|' in row or 'Verfall' in row]
    assert opening.startswith('|03.03.2022, 10:00:00|XYZ P42|Kauf|O|')
    assert closing.startswith('|05.03.2022, 11:00:00|XYZ P42|Verfall|C; Ep|')
    assert 'Report-Date' not in report
    assert '<td>Ep</td><td>Verfall (Expired)</td>' in report
    assert '<td>A</td>' not in report


def test_sections_follow_the_form_and_settings_stay_internal():
    report = _export(2022)['tax_office']
    titles = re.findall(r'<h2[^>]*>([^<]+)', report)
    assert titles == [
        'Werte für die Steuererklärung',
        'Überleitung vom Kontoauszug zur Anlage KAP', 'Zusammensetzung',
        'Rechenweise',
        'Stillhaltergeschäfte (verkaufte Optionen)',
        'Termingeschäfte (gekaufte Optionen, Futures, CFDs)',
        'Erläuterung der Codes']
    assert 'Topf' not in report and 'Prüfen:' not in report
    assert report.count('<script') == 1 and 'landscape' in report
    termin, = re.findall(r'<tr><td>Termingeschäfte.*?</tr>', report)
    assert re.findall(r'>([^<]+)</td>', termin)[1:] == [
        '48,00', '-121,00', '-73,00', '19, 21', '24']


def test_method_only_names_a_deviation_the_user_switched_on():
    """Ein ausgeblendeter Schalter gilt intern als aus, weicht aber nicht ab."""
    report = _export(2022)['tax_office']
    assert 'im Jahr des Verkaufs erfasst' in report
    assert 'früherer Jahre' not in report


def test_bar_leads_to_every_section():
    report = _export(2022)['tax_office']
    bar, = re.findall(r'<div class="bar">.*?</div>', report)
    assert (re.findall(r'href="#([^"]+)"', bar)
            == re.findall(r'<details class="group" id="([^"]+)" open><summary><h2>',
                          report))


def test_contracts_of_one_underlying_stand_closer():
    def option(underlying, strike):
        return {'assetCategory': 'OPT', 'source': 'trades', 'pnl_eur': 1.0,
                'symbol': f'{underlying} {strike}', 'underlyingSymbol': underlying}
    html = _direct({'Topf2': [option('AAA', 1), option('AAA', 2), option('BBB', 1)]},
                   group_key=lambda row: row['underlyingSymbol'])
    assert re.findall(r'<tr class="(sum[^"]*)"', html) == ['sum near'] * 2


def test_single_option_has_the_sum_of_its_underlying_only():
    row = {'assetCategory': 'OPT', 'source': 'trades', 'pnl_eur': 1.0,
           'symbol': 'BBB 1', 'underlyingSymbol': 'BBB'}
    for category, expected in (('OPT', ['BBB', 'Summe BBB']), ('STK', [])):
        html = _direct({'Topf2': [{**row, 'assetCategory': category}]},
                       group_key=lambda item: item['underlyingSymbol'])
        assert re.findall(r'<tr class="group"><td[^>]*>([^<]*)', html) == expected
        assert ('<tr class="sum"' in html) == (category == 'STK')


def test_stocks_do_not_repeat_the_name_of_their_section():
    row = {'assetCategory': 'STK', 'source': 'trades', 'symbol': 'XYZ',
           'isin': 'US1', 'pnl_eur': 1.0}
    assert '>XYZ · US1</td>' in _direct({'Topf1': [{**row, 'topf': 'Topf1'}]})


def test_text_from_ibkr_is_escaped():
    body = _body(2022).replace('underlyingSymbol="XYZ"',
                               'underlyingSymbol="&lt;b&gt;X"')
    report = _export(2022, body)['tax_office']
    assert '<b>X' not in report and '&lt;b&gt;X' in report


def test_option_without_proven_side_is_a_review_item():
    row = {'assetCategory': 'OPT', 'source': 'pnl_summary', 'buySell': ''}
    assert calculate_tax_report.derivative_kind(row) == 'offen'
    split = dict.fromkeys(
        ('stillhalter_gain', 'termin_loss'), 0.0) | {'offen': 5.0}
    notices = ui_model._form_until_2024_notices(
        {'tax_year': 2022, 'derivative_split': split})
    assert [n['id'] for n in notices] == ['form_until_2024', 'derivatives_open']
    assert not ui_model._form_until_2024_notices(
        {'tax_year': 2025, 'derivative_split': split})


def test_option_side_for_every_kind_of_row():
    kind = calculate_tax_report.derivative_kind
    option = {'assetCategory': 'OPT', 'source': 'trades'}
    for side, code, expected in (
            ('BUY', 'C', 'stillhalter'), ('SELL', 'C', 'termin'),
            ('BUY', 'O', 'termin'), ('SELL', 'O', 'stillhalter'),
            ('SELL', 'C;O', 'termin'), ('BUY', '', 'offen')):
        assert kind({**option, 'buySell': side, 'openClose': code}) == expected
    assert kind({'assetCategory': 'FUT'}) == 'termin'
    assert kind({'assetCategory': 'BILL'}) == 'tbill'
    assert kind({'assetCategory': 'WAR'}) == kind({'assetCategory': 'STK'}) == ''


def _stock_sale(lot):
    """USD-Aktie, gekauft und verkauft; ``lot`` ob die Closed Lots da sind."""
    row = ('<{tag} accountId="U123" assetCategory="STK" subCategory="COMMON" '
           'symbol="ABC" description="ABC" conid="5" isin="US0000000005" '
           'tradeID="{tid}" transactionID="{tid}" dateTime="{day} 10:00:00" '
           'tradeDate="{day}" reportDate="{day}" buySell="{side}" currency="USD" '
           'openCloseIndicator="{code}" quantity="{quantity}" multiplier="1" '
           'tradePrice="{price}" closePrice="{price}" proceeds="{proceeds}" '
           'cost="{cost}" fifoPnlRealized="{pnl}" fxRateToBase="{rate}" '
           'ibCommission="0" levelOfDetail="{level}" {extra}/>')
    trade = dict(tag='Trade', level='EXECUTION', extra='')
    rows = [
        row.format(**trade, tid=1, day='2025-02-03', side='BUY', code='O',
                   quantity=10, price=100, proceeds=-1000, cost=1000, pnl=0,
                   rate=0.8),
        row.format(**trade, tid=2, day='2025-06-03', side='SELL', code='C',
                   quantity=-10, price=120, proceeds=1200, cost=-1000, pnl=200,
                   rate=0.9)]
    if lot:
        rows.append(row.format(
            tag='Lot', level='CLOSED_LOT', tid=1, day='2025-06-03', side='SELL',
            code='', quantity=10, price=0, proceeds=0, cost=1000, pnl=200,
            rate=0.9, extra='openDateTime="2025-02-03 10:00:00" '))
    return '<Trades>' + ''.join(rows) + '</Trades>'


def test_method_admits_missing_evidence():
    """Ohne Closed Lots gibt es keine Umrechnung zum Kaufkurs."""
    report = _export(2025, _stock_sale(lot=False))['tax_office']
    assert 'nicht vollständig belegt' in report
    assert 'in der Zeile „Wechselkurs-Korrektur“' not in report


def test_prior_year_premium_is_missing_in_form_and_list_alike():
    """Put 2024 verkauft, 2025 angedient: Die Prämie gehört nach 2024."""
    sold = _option('Trade', '1', 'SELL', 'O', '2024-12-03 10:00:00', -1, 2, 0, 40)
    assigned = _option('Trade', '2', 'BUY', 'C', '2025-03-21 16:20:00', 1, 0, 0,
                       40, notes='A')
    history = make_xml(body=f'<Trades>{sold}</Trades>',
                       from_date='2024-01-01', to_date='2024-12-31')
    current = make_xml(body=f'<Trades>{assigned}</Trades>')
    at = run_app(make_dataset([('a.xml', current), ('b.xml', history)]),
                 nav='export')
    assert_no_exception(at, 'Export')
    report = at.session_state['export_cache']['tax_office']
    assert '199,00' in report and '-199,00' in report
    assert 'Vor 2025 verkauft, 2025 geschlossen: Prämie abgezogen' in report
    assert _form(report)['19'] == '0,00'
    total, = re.findall(r'Summe Stillhaltergeschäfte[^<]*</td><td[^>]*>([^<]+)',
                        report)
    assert total == '0,00'
    assert abs(at.session_state['export_cache']['trade_sums']['Topf2']) < 0.005


def test_rate_to_a_dollar_base_is_not_shown_as_euro_rate():
    row = {'symbol': 'ABC', 'assetCategory': 'STK', 'source': 'trades',
           'currency': 'USD', 'fxRateToBase': 0.12345, 'pnl_eur': 1.0}
    assert '0,12345' in _direct({'Topf1': [row]})
    assert '0,12345' not in _direct({'Topf1': [row]}, base_currency='USD')


def test_source_of_currency_result_is_named_correctly():
    off = {'fx_margin'}
    broker = 'wie Interactive Brokers es ausweist'
    assert 'teils' in _direct({}, switched_off=off, fx_source='mixed')
    assert broker in _direct({}, switched_off=off)
    assert broker not in _direct({}, switched_off=off, fx_source='fifo')


def test_unproven_trades_are_only_named_when_a_trade_is_unproven():
    text = 'nicht vollständig belegt'
    for notice, expected in (('closed_lots_missing', True),
                             ('option_transfer_estimated', True),
                             ('etf_unknown_classification', False)):
        report = _direct({}, notices=[{'id': notice, 'class': 'prueffall'}])
        assert (text in report) is expected, notice


def test_only_funds_are_called_funds():
    row = {'symbol': 'GLD', 'assetCategory': 'STK', 'subCategory': 'ETF',
           'source': 'trades', 'pnl_eur': 1.0}
    assert '· Fonds' not in _direct({'Topf2': [row]})
    assert '· Fonds' in _direct({'KAP-INV': [row]})
    assert '· Fonds' in _direct({'Topf1': [{**row, 'is_fund': True}]})


def test_invalid_date_is_escaped():
    row = {'symbol': 'ABC', 'assetCategory': 'STK', 'source': 'trades',
           'dateTime': '<b>x', 'reportDate': '<b>x', 'pnl_eur': 1.0}
    assert '<b>x' not in _direct({'Topf1': [row]})


def test_text_report_names_the_lines_of_the_old_form():
    text = _export(2022)['txt']
    assert re.search(r'Zeile 24[^\n]*121,00 EUR', text)
    assert 'Zeile 24' not in _export(2025)['txt']


def _corrected(category='STK', quantity='10', opening_rate=0.95, lots=1, **rates):
    """Schließung mit 0,94, dazu je Teilposition eine Wechselkurs-Korrektur."""
    row = {'symbol': 'ABC', 'assetCategory': category, 'currency': 'USD'}
    is_short = quantity.startswith('-')
    opening = {'buySell': 'SELL' if is_short else 'BUY', 'quantity': 1,
               'tradePrice': 1.0, 'ibCommission': 0, 'derived': False,
               'fxRateToBase': opening_rate}
    closing = {**row, 'source': 'trades', 'openClose': 'C', 'pnl_eur': 94.0,
               'buySell': 'BUY' if is_short else 'SELL', 'fxRateToBase': 0.94,
               'multiplier': '100', 'openings': [opening]}
    correction = {**row, 'source': 'tageskurs_korrektur', 'quantity': quantity,
                  'reportDate': '20250203', 'pnl_eur': 1.0,
                  'correction_rates': {'opening': (0.95, '2025-02-01'), **rates}}
    topf = 'Topf1' if category == 'STK' else 'Topf2'
    return _direct({topf: [closing, *[dict(correction) for _ in range(lots)]]})


def _notes(html):
    return re.findall(r'<tr class="note[^"]*"><td></td><td[^>]*>([^<]*)</td></tr>',
                      html)


def test_correction_names_the_law_instead_of_rates_from_the_column():
    html = _corrected()
    row, = re.findall(r'<tr class="correction">.*?</tr>', html)
    cells = re.findall(r'<td[^>]*>([^<]*)</td>', row)
    assert cells == ['03.02.2025', '', 'Wechselkurs-Korrektur (§ 20 Abs. 4 EStG)',
                     '', '1,00', '1,00']
    assert _notes(html) == []


def test_correction_of_sold_options_names_their_own_law():
    """§ 20 Abs. 4 regelt Veräußerungen, nicht die Prämie des Stillhalters."""
    sold, bought = (_corrected('OPT', quantity) for quantity in ('-1', '1'))
    assert 'Wechselkurs-Korrektur (§ 20 Abs. 1 Nr. 11, § 11 EStG)' in sold
    assert 'Wechselkurs-Korrektur (§ 20 Abs. 4 EStG)' in bought


def test_correction_names_a_rate_missing_in_the_column():
    assert _notes(_corrected(opening_rate=None)) == [
        'Eröffnung umgerechnet mit 0,95 (01.02.2025)']
    # Auch wenn der Kurs zufällig bei der Eröffnung steht: gebucht ist 0,94.
    assert _notes(_corrected(closing=(0.95, '2025-02-02'))) == [
        'Schließung umgerechnet mit 0,95 (02.02.2025)']
    assert _notes(_corrected(opening_source='EZB-Referenzkurs')) == [
        'Eröffnung umgerechnet mit EZB-Referenzkurs 0,95 (01.02.2025)']


def test_opening_shows_the_rate_used_instead_of_the_booked_one():
    """Eine Andienung bucht IBKR am Folgetag, gerechnet wird mit ihrem Tag."""
    def contract(**rates):
        row = {'symbol': 'ABC', 'assetCategory': 'STK', 'currency': 'USD'}
        opening = {'buySell': 'BUY', 'quantity': 1, 'tradePrice': 1.0,
                   'ibCommission': 0, 'derived': False, 'fxRateToBase': 0.94,
                   'transactionID': '7', 'dateTime': '2025-02-01 16:20:00',
                   'used_rate': 0.93}
        closings = [{**row, 'source': 'trades', 'openClose': 'C', 'pnl_eur': 1.0,
                     'buySell': 'SELL', 'fxRateToBase': 0.94, 'transactionID': tid,
                     'dateTime': f'2025-02-0{tid} 10:00:00', 'openings': [opening]}
                    for tid in ('2', '3')]
        correction = {**row, 'source': 'tageskurs_korrektur', 'pnl_eur': 1.0,
                      'closingTransactionID': '2',
                      'correction_rates': {'opening': (0.93, '2025-02-01'), **rates}}
        return _direct({'Topf1': [*closings, correction]})
    html = contract()
    # Eröffnung und beide Zeilen „aus #1“, die Verkäufe behalten ihren Kurs.
    assert html.count('>0,93000<') == 3 and html.count('>0,94000<') == 2
    assert _notes(html) == []
    assert _notes(contract(opening_source='EZB-Referenzkurs')) == [
        'Eröffnung umgerechnet mit EZB-Referenzkurs 0,93 (01.02.2025)']


def test_corrections_of_several_lots_are_one_line():
    html = _corrected(opening_rate=None, lots=3)
    row, = re.findall(r'<tr class="correction">.*?</tr>', html)
    assert '>3,00<' in row and len(_notes(html)) == 1
    assert 'excel' not in html.lower()


def test_many_missing_rates_are_named_as_a_range():
    lots = [{'symbol': 'ABC', 'assetCategory': 'STK', 'currency': 'USD',
             'pnl_eur': 1.0, 'source': 'tageskurs_korrektur', 'quantity': '1',
             'correction_rates': {'opening': (0.9 + i / 100, f'2024-02-0{i + 1}')}}
            for i in range(4)]
    assert _notes(_direct({'Topf1': lots})) == [
        'Eröffnung umgerechnet mit 4 Kursen von 0,9 bis 0,93']


def test_multiplier_has_a_column_and_notes_a_line_of_their_own():
    html = _corrected('OPT', '1')
    assert '>Multiplikator</th>' in html and '>Hinweis</th>' not in html
    assert ', Multiplikator' not in html
    for css in ('opening', 'closing'):
        row, = re.findall(rf'<tr class="{css}">.*?</tr>', html)
        assert re.findall(r'<td[^>]*>([^<]*)</td>', row)[5] == '100'
    stock = {'symbol': 'ABC', 'assetCategory': 'STK', 'source': 'trades',
             'multiplier': '1', 'pnl_eur': 1.0, 'transfer_adjusted': True}
    html = _direct({'Topf1': [stock]})
    assert '>1</td>' not in html
    assert len(_notes(html)) == 1


def _times(html):
    """Uhrzeit und Klasse der Geschäfte in der Reihenfolge der Aufstellung."""
    return [(time, css) for css, time in re.findall(
        r'<tr class="(opening|closing|counterpart)"><td>(?:<span[^>]*>[^<]*</span>)?'
        r'[^<]*?, (\d\d:\d\d)', html)]


def test_trades_of_a_contract_are_in_order_of_time():
    def trade(tid, opened, closed):
        opened, closed = f'2022-03-03 {opened}:00', f'2022-03-03 {closed}:00'
        return [
            _option('Trade', tid, 'SELL', 'O', opened, -1, 2, 0, 40),
            _option('Trade', tid + '9', 'BUY', 'C', closed, 1, 1, 98, 40),
            _option('Lot', tid, 'BUY', '', closed, -1, 0, 98, 40,
                    openDateTime=opened)]
    body = '<Trades>' + ''.join(
        trade('11', '10:03', '12:03') + trade('12', '10:39', '13:56')
        # Eröffnet in der Minute, in der das vorige Paar schließt.
        + trade('13', '12:03', '14:00')) + '</Trades>'
    assert _times(_export(2022, body)['tax_office']) == [
        ('10:03', 'opening'), ('10:39', 'opening'), ('12:03', 'opening'),
        ('12:03', 'closing'), ('13:56', 'closing'), ('14:00', 'closing')]


def test_counterpart_stays_below_its_trade_and_day_without_time_comes_last():
    def opening(time, **more):
        return {'dateTime': f'2022-03-03 {time}', 'buySell': 'BUY', 'quantity': 1,
                'tradePrice': 5, 'ibCommission': 0, 'derived': False, **more}
    other = {'assetCategory': 'STK', 'symbol': 'XYZ', 'buySell': 'BUY',
             'reason': 'A', 'dateTime': '2022-03-01 09:00:00', 'quantity': 100,
             'tradePrice': 40}
    rows = [{'symbol': 'ABC', 'assetCategory': 'STK', 'source': 'trade',
             'dateTime': closed, 'openings': openings, 'quantity': 1,
             'tradePrice': 6, 'currency': 'EUR', 'pnl_eur': 1, 'openClose': 'C'}
            for closed, openings in (
                ('2022-03-03', [opening('10:00:00', counterpart=other)]),
                ('2022-03-03 12:00:00', [opening('11:00:00')]))]
    html = tax_office_report._contract(rows, {})
    assert re.findall(r'<tr class="(opening|closing|counterpart)"', html) == [
        'opening', 'counterpart', 'opening', 'closing', 'closing']


def _rows(html):
    """(Klasse, Zellen) je Zeile der Geschäftstabellen."""
    return [(css, re.findall(r'<td[^>]*>((?:<span.*?</span>)?[^<]*)</td>', row))
            for css, row in re.findall(r'<tr class="(\w+)[^"]*">(.*?)</tr>', html)]


def _bought_once_sold_twice(second_id='1'):
    """Kauf 2 Stück zu 10 USD; verkauft zu 12 und zu 13, mit zwei Kursen."""
    def sale(tid, day, price, lot_id, change):
        lot = {'dateTime': '2025-01-10 10:00:00', 'buySell': 'BUY', 'quantity': 1,
               'tradePrice': 10.0, 'ibCommission': -0.5, 'fxRateToBase': 0.9,
               'transactionID': lot_id, 'derived': False}
        row = {'symbol': 'ABC', 'assetCategory': 'STK', 'currency': 'USD'}
        return [
            {**row, 'source': 'trades', 'openClose': 'C', 'buySell': 'SELL',
             'dateTime': f'2025-{day} 10:00:00', 'quantity': '-1', 'openings': [lot],
             'transactionID': tid, 'fifoPnlRealized': price - 10.5,
             'fxRateToBase': 0.8, 'pnl_eur': (price - 10.5) * 0.8},
            {**row, 'source': 'tageskurs_korrektur', 'quantity': '1',
             'closingTransactionID': tid, 'pnl_eur': change}]
    return [*sale('8', '02-10', 12, '1', -1.0), *sale('9', '03-10', 13, second_id, -1.05)]


def test_closing_names_the_openings_its_shares_come_from():
    rows = _rows(_direct({'Topf1': _bought_once_sold_twice()}))
    kinds = [css for css, _ in rows if css in ('opening', 'closing', 'lot')]
    assert kinds == ['opening', 'closing', 'lot', 'closing', 'lot']
    opening, = [cells for css, cells in rows if css == 'opening']
    assert '>#1</span>10.01.2025, 10:00:00' in opening[0]
    assert (opening[4], opening[7]) == ('2', '-1,00')  # ein Kauf, eine Zeile
    first_lot = [cells for css, cells in rows if css == 'lot'][0]
    assert first_lot[:2] == ['└─ aus #1, 10.01.2025, 10:00:00', '1']
    assert not any(first_lot[-3:])  # zählt nicht zum Ergebnis


def test_purchases_of_the_same_second_stay_apart():
    rows = _rows(_direct({'Topf1': _bought_once_sold_twice(second_id='2')}))
    assert [cells[4] for css, cells in rows if css == 'opening'] == ['1', '1']
    assert [cells[0][:9] for css, cells in rows if css == 'lot'] == [
        '└─ aus #1', '└─ aus #2']


def test_single_closing_needs_no_numbers():
    html = _direct({'Topf1': _bought_once_sold_twice()[:2]})
    assert 'class="lot"' not in html and 'class="nr"' not in html


def test_correction_leads_from_the_value_of_ibkr_to_the_result():
    rows = _rows(_direct({'Topf1': _bought_once_sold_twice()}))
    assert 'correction' not in [css for css, _ in rows]
    assert [cells[4:5] + cells[-5:] for css, cells in rows if css == 'closing'] == [
        ['-1', '1,50 USD', '0,80000', '(1,20)', '-1,00', '0,20'],
        ['-1', '2,50 USD', '0,80000', '(2,00)', '-1,05', '0,95']]
    total, = [cells for css, cells in rows if css == 'sum']
    assert total == ['Summe', '4,00 USD', '', '(3,20)', '-2,05', '1,15']


def test_open_premium_has_no_value_of_ibkr():
    """IBKR zählt sie erst bei der Schließung als realisiert."""
    option = {'symbol': 'XYZ', 'assetCategory': 'OPT', 'currency': 'USD',
              'buySell': 'SELL', 'quantity': '-1', 'fxRateToBase': 0.8}
    html = _direct({'Topf2': [
        {**option, 'source': 'zufluss', 'fifoPnlRealized': 50.0, 'pnl_eur': 40.0,
         'description': 'offen', 'buySell': 'STO'},
        {**option, 'source': 'trades', 'buySell': 'BUY', 'openClose': 'C',
         'fifoPnlRealized': 10.0, 'pnl_eur': 8.0}]})
    rows = dict(_rows(html))
    assert rows['open'][4] == '-1'
    assert rows['open'][-5:] == ['', '0,80000', '', '40,00', '40,00']
    assert rows['group'] == ['Summe XYZ', '10,00 USD', '', '(8,00)', '40,00', '48,00']
    assert 'offen, 50,00 USD' in _notes(html)


def test_account_in_dollar_has_no_euro_value_of_ibkr():
    html = _direct({'Topf1': _bought_once_sold_twice()}, base_currency='USD')
    total = dict(_rows(html))['sum']
    assert total == ['Summe', '4,00 USD', '', '', '-2,05', '1,15']
    assert 'Laut IBKR EUR' not in html
    assert 'Laut IBKR EUR' in _direct({'Topf1': _bought_once_sold_twice()})


def test_premium_taken_out_of_assigned_shares_is_named():
    """Sonst passen Ergebnis und Ergebnis EUR beim Konto in Dollar nicht zusammen."""
    # Eine Kapitalrückzahlung des Fonds ändert das Ergebnis auch, ist aber keine Prämie.
    for basis, adjusted in ((0.0, 500.0), (50.0, 450.0)):
        html = _direct({'Topf1': [{
            'symbol': 'ABC', 'assetCategory': 'STK', 'source': 'trades',
            'currency': 'USD', 'buySell': 'SELL', 'quantity': '-1',
            'stillhalter_adjusted': True, 'pnl_booked_raw': 699.0,
            'invstg_basis_adjustment_raw': basis,
            'fifoPnlRealized': adjusted, 'pnl_eur': 450.0}]}, base_currency='USD')
        note, = _notes(html)
        assert note.startswith('Optionsprämie von 199,00 USD aus der Andienung')


def test_sums_of_zero_have_no_minus():
    rows = [{'symbol': 'ABC', 'assetCategory': 'STK', 'source': 'trades',
             'currency': 'EUR', 'fifoPnlRealized': value, 'pnl_eur': value}
            for value in (0.1, 0.2, -0.3, -0.001)]
    assert '-0,00' not in _direct({'Topf1': rows})
    assert dict(_rows(_direct({'Topf1': rows})))['sum'] == [
        'Summe', '0,00 EUR', '', '(0,00)', '', '0,00']


def test_opening_part_of_a_trade_that_also_closes_is_marked_as_opening():
    rows = _bought_once_sold_twice()[:1]
    rows[0]['openings'][0]['openClose'] = 'C;O'
    opening, = [cells for css, cells in _rows(_direct({'Topf1': rows}))
                if css == 'opening']
    assert opening[3] == 'O'


def test_contracts_are_sorted_as_their_symbol_reads():
    symbols = ['SPXW  240201P04000000', 'SPXW  240102C04755000',
               'SPXW  240102P04715000', 'SPXW  240102C04715000']
    html = _direct({'Topf2': [
        {'symbol': symbol, 'assetCategory': 'OPT', 'source': 'trades', 'pnl_eur': 1.0}
        for symbol in symbols]}, group_key=lambda row: 'SPXW')
    assert [cells[1][5:] for css, cells in _rows(html) if css == 'closing'] == [
        '240102C04715000', '240102C04755000', '240102P04715000', '240201P04000000']


def test_premium_of_prior_year_hangs_below_its_only_closing():
    """Sonst stünde sie unter einem anderen Geschäft, etwa einer offenen Position."""
    option = {'symbol': 'XYZ', 'assetCategory': 'OPT', 'pnl_eur': 1.0}
    prior = {**option, 'source': 'zufluss_korrektur'}
    closing = {**option, 'source': 'trades', 'buySell': 'BUY', 'openClose': 'C'}
    still_open = {**option, 'source': 'zufluss', 'buySell': 'STO', 'openClose': 'O'}
    for trades, expected in (([closing], 'prior branch'), ([closing] * 2, 'prior'),
                             ([closing, still_open], 'prior')):
        html = _direct({'Topf2': [*trades, prior]})
        assert re.findall(r'<tr class="(prior[^"]*)"', html) == [expected]


def test_premium_of_prior_year_starts_at_the_columns():
    prior = {'symbol': 'XYZ', 'assetCategory': 'OPT', 'source': 'zufluss_korrektur',
             'pnl_eur': -40.0, 'quantity': '2', 'sold_on': '2024-12-30',
             'premium_year': 2024,
             'multiplier': '100', 'description': 'lang'}
    for from_lot, text in (
            (False, '2 Stück, verkauft am 30.12.2024'),
            (True, '2 Stück, verkauft am 30.12.2024 (laut Closed Lot)')):
        html = _direct({'Topf2': [{**prior, 'is_from_closed_lot': from_lot}]})
        cells = dict(_rows(html))['prior']
        assert cells == ['Prämie aus Vorjahr', 'in 2024 zu versteuern', text,
                         '', '-40,00', '-40,00']
        row, = re.findall(r'<tr class="prior">(.*?)</tr>', html)
        assert re.findall(r'colspan="(\d+)"', row) == ['2', '2', '6']
        assert not _notes(html)
    html = _direct({'Topf2': [{**prior, 'premium_year': '', 'sold_on': ''}]})
    assert dict(_rows(html))['prior'][0] == 'Prämie aus Vorjahr: lang'


def test_table_head_stays_below_the_menu():
    """Lange Listen: die Überschriften bleiben beim Blättern sichtbar."""
    style = _direct({'Topf1': _bought_once_sold_twice()}).split('</style>')[0]
    assert re.search(r'\.scroll thead th \{ position:sticky; top:calc\(var\(--bar', style)


def test_multiplier_does_not_depend_on_the_order_of_the_rows():
    """Die Prämie aus dem Vorjahr kennt keinen und kann vorn stehen."""
    option = {'symbol': 'XYZ', 'assetCategory': 'OPT', 'strike': '40',
              'expiry': '20250321', 'putCall': 'P', 'pnl_eur': 0.0}
    html = _direct({'Topf2': [
        {**option, 'source': 'zufluss_korrektur', 'multiplier': ''},
        {**option, 'source': 'trades', 'buySell': 'BUY', 'openClose': 'C',
         'multiplier': '100'}]})
    assert html.count('>100</td>') == 1


def _transferred_stock(body, currency='EUR'):
    """Aktie ohne Eröffnung im Export, daher ohne Kurs in der Spalte."""
    xml = make_xml(body=body, account='U902').replace(
        'name="Synthetic" currency="EUR"', f'name="Synthetic" currency="{currency}"')
    at = run_app(make_dataset([('a.xml', xml)]), nav='export')
    assert_no_exception(at, 'Export')
    return [note for note in _notes(at.session_state['export_cache']['tax_office'])
            if 'umgerechnet mit' in note]


OPENING_NOTE = 'Eröffnung umgerechnet mit EZB-Referenzkurs 0,93067 (01.07.2024)'


def test_export_names_only_rates_that_change_the_amount():
    assert _transferred_stock(TRANSFERRED_STOCK_BODY) == [OPENING_NOTE]
    # Gehandelt am 01.08. zu 0,88, von IBKR am 01.10. zu 0,85 gebucht.
    booked_later = TRANSFERRED_STOCK_BODY.replace(
        'tradeDate="2025-10-01" dateTime="2025-10-01',
        'tradeDate="2025-08-01" dateTime="2025-08-01').replace(
            'transactionType="ExchTrade"', 'transactionType="BookTrade"')
    assert _transferred_stock(booked_later) == [
        OPENING_NOTE + '. Schließung umgerechnet mit 0,88 (01.08.2025)']
    # Wertlos verfallen: Bei der Schließung gibt es nichts umzurechnen.
    worthless = booked_later.replace('proceeds="1000"', 'proceeds="0"').replace(
        'fifoPnlRealized="100"', 'fifoPnlRealized="-900"').replace(
            'tradePrice="100"', 'tradePrice="0"')
    assert _transferred_stock(worthless) == [OPENING_NOTE]


def test_export_of_a_dollar_account_names_both_rates():
    """Dort ist fxRateToBase kein Eurokurs, die Spalte bleibt leer."""
    body = TRANSFERRED_STOCK_BODY.replace('fxRateToBase="0.85"', 'fxRateToBase="1"')
    note, = _transferred_stock(body, currency='USD')
    assert 'Eröffnung umgerechnet mit' in note
    assert 'Schließung umgerechnet mit 0,85 (01.10.2025)' in note


def test_all_rows_have_the_width_of_the_table():
    """Verbundene Zellen passen zur Spaltenzahl, sonst verrutschen Beträge."""
    html = _corrected('OPT', '-1', opening_rate=None)
    width = html.split('<table class="trades">')[1].count('<col ', 0, 2000)
    rows = [row for table in html.split('<table class="trades">')[1:]
            for row in re.findall(r'<tr[^>]*>(.*?)</tr>', table.split('</table>')[0])]
    assert len(rows) > 6
    for row in rows:
        cells = re.findall(r'<t[dh]([^>]*)>', row)
        assert sum(int((re.findall(r'colspan="(\d+)"', cell) or [1])[0])
                   for cell in cells) == width, row


def _statement(bookings=(), sold=(), earlier=(), assigned=()):
    premium = {'symbol': 'XYZ', 'quantity': 1, 'currency': 'EUR'}

    def rows(amounts):
        return [{**premium, 'premium_raw': value, 'premium_eur': value}
                for value in amounts]
    return {'account_id': 'A', 'toggles': {}, 'report': {
        'cash_bookings': [
            {'kind': kind, 'amount': value, 'amount_eur': value, 'date': '',
             'currency': 'EUR', 'description': ''} for kind, value in bookings],
        'audit': {'zufluss_details': rows(sold),
                  'prior_zufluss_details': rows(earlier),
                  'stillhalter_details': rows(assigned)}}}


def _collapsed(section):
    """Betrag, der bei zugeklapptem Bereich neben der Überschrift steht."""
    return re.search(r'</h2><span class="num">([^<]*)</span>', section).group(1)


def _context(statement):
    return {'statements': [statement], 'switched_off': set(),
            'tax_year': 2025, 'period': None}


def test_costs_have_a_sum():
    section = tax_office_report._costs(_context(_statement(
        [('debit_interest', -30.0), ('fee', -5.5), ('dividend', 99.0)])))
    assert _collapsed(section) == '-35,50 EUR'
    assert re.search(r'<tr class="total"><td>Summe</td><td[^>]*>-35,50<', section)


def test_income_names_earnings_and_tax_apart():
    section = tax_office_report._income(_context(_statement(
        [('dividend', 100.0), ('interest', 7.0), ('foreign_tax', -15.0),
         ('fee', -5.0), ('sales_tax', -1.0)])))
    assert _collapsed(section) == 'Erträge 107,00 EUR · Steuer -15,00 EUR'


def test_income_folds_by_kind_and_currency():
    """Wie bei den Geschäften: je Währung ein Bereich mit Tabellenkopf."""
    def booking(kind, currency, amount, amount_eur):
        return {'kind': kind, 'currency': currency, 'amount': amount,
                'amount_eur': amount_eur, 'date': '2025-03-04',
                'description': f'<{currency}>'}
    statement = _statement()
    statement['report']['cash_bookings'] = [
        booking('dividend', 'USD', 100.0, 90.0), booking('dividend', 'CHF', 10.0, 11.0),
        booking('dividend', 'USD', 20.0, 18.0), booking('foreign_tax', 'USD', -15.0, -13.5)]
    section = tax_office_report._income(_context(statement))
    summaries = [re.sub('<[^>]+>', '|', text) for text in
                 re.findall(r'<summary>(.*?)</summary>', section)]
    assert summaries == [
        'Dividenden (Anlage KAP)|119,00 EUR|', 'Währung CHF|11,00 EUR|',
        'Währung USD|108,00 EUR|', 'Ausländische Quellensteuer|-13,50 EUR|',
        'Währung USD|-13,50 EUR|']
    assert section.count('<th>Datum</th>') == 3  # Tabellenkopf je Währung
    text = re.sub(r'(<[^>]+>)+', '|', section)
    assert '|Gesamt USD|120,00 USD|108,00|' in text
    assert '|Summe Dividenden (Anlage KAP)|119,00|' in text
    assert '&lt;USD&gt;' in section
    assert section.count('<details') == section.count('</details>') == 5
    page = tax_office_report.page('T', '', [], section)
    assert page.count('<h2') == 1  # ein Eintrag im Menü


def test_booking_without_currency_does_not_join_another_currency():
    rows = [{'kind': 'dividend', 'currency': currency, 'amount': 1.0,
             'amount_eur': 1.0, 'date': '', 'description': ''}
            for currency in ('CHF', '')]
    assert [name for name, _ in tax_office_report._by_currency(rows)] == ['', 'CHF']


def test_year_change_sums_its_effect_on_the_year():
    section = tax_office_report._year_change(_context(_statement(
        sold=[200.0, 50.0], earlier=[80.0])))
    assert _collapsed(section) == '170,00 EUR'
    assert re.search(r'Auswirkung auf 2025: [^<]*</td><td[^>]*>170,00<', section)
    without_earlier = tax_office_report._year_change(_context(_statement(sold=[200.0])))
    assert _collapsed(without_earlier) == '200,00 EUR'
    assert 'Auswirkung auf' not in without_earlier


def test_year_change_claims_no_total_effect_for_transferred_options():
    """Das aufnehmende Konto zieht die Prämie ab, hier steht sie nicht."""
    statement = _statement(sold=[200.0], earlier=[80.0])
    statement['report']['audit']['zufluss_details'][0]['transferred_quantity'] = 1
    section = tax_office_report._year_change(_context(statement))
    assert '</h2><span' not in section and 'Auswirkung auf' not in section


def test_bridge_shows_a_sum_only_where_the_section_has_one():
    final = _final(topf_1=9.0, topf_2=1.0)
    original = tax_office_report.statement_bridge.build_bridge
    results = {'yes': {'steps': [], 'rest': 0, 'start': 10.0, 'end': 10.0}}
    tax_office_report.statement_bridge.build_bridge = (
        lambda report, _final_values, _toggles: results.get(report))
    try:
        possible, impossible = (tax_office_report._bridge({
            'final': final, 'statements': [{
                'account_id': 'A', 'report': key, 'final': final,
                'toggles': {}}]}) for key in ('yes', 'no'))
    finally:
        tax_office_report.statement_bridge.build_bridge = original
    assert _collapsed(possible) == '10,00 EUR'
    assert '</h2><span' not in impossible


def test_assignments_and_composition_show_their_sum_when_collapsed():
    section = tax_office_report._assignments(_context(_statement(assigned=[12.0, 3.0])))
    assert _collapsed(section) == '15,00 EUR'
    composition = tax_office_report._composition(
        _final(stocks_gain=9.0, topf_1=9.0, topf_2=1.0))
    assert _collapsed(composition) == '10,00 EUR'


def test_composition_names_domestic_dividends_and_taxes():
    """Zeile 7 und die Steuern stehen neben dem Saldo, nicht darin."""
    html = tax_office_report._composition(_final(
        topf_2=10.0, zeile_7=1000.0, zeile_37=250.0, zeile_38=13.75, quellensteuer=30.0))
    text = re.sub(r'(<[^>]+>)+', '|', html)
    assert _collapsed(html) == '10,00 EUR'
    assert '|Inländische Dividenden und anrechenbare Steuern|' in text
    for row in ('Dividenden mit deutschem Steuerabzug|7|1.000,00',
                'Deutsche Kapitalertragsteuer|37|250,00',
                'Solidaritätszuschlag|38|13,75', 'Ausländische Quellensteuer|41|30,00'):
        assert f'|{row}|' in text, row
    assert 'nicht im Saldo' in text
    assert html.count('<h2') == 1
    foreign = tax_office_report._composition(_final(quellensteuer=30.0))
    assert 'Ausländische Quellensteuer' in foreign
    assert 'Solidaritätszuschlag' not in foreign and 'nicht im Saldo' not in foreign
    assert 'anrechenbare Steuern' not in tax_office_report._composition(_final())


def test_line_41_names_german_tax_with_variant_b():
    account = {**_statement(), 'final': _final()}
    plain, variant = (
        _direct({}, final=_final(quellensteuer=293.75),
                statements=[{**account, 'toggles': {'variante_b': active}}])
        for active in (False, True))
    label = 'Ausländische Quellensteuer und deutsche Steuer'
    assert label in variant and label not in plain


def test_reports_follow_the_existing_exports():
    at = run_app(make_dataset([('a.xml', make_xml())]), nav='export')
    labels = [button.label for button in at.get('download_button')]
    order = [next(i for i, label in enumerate(labels) if word in label)
             for word in ('Excel', 'Textreport', 'Aufstellung')]
    assert order == sorted(order), labels
