"""Einzelgeschäfte der Aufstellung: Zusammenhang, Beträge, Klappbereiche."""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import calculate_tax_report  # noqa: E402
import html_report  # noqa: E402
import tax_office_report  # noqa: E402
import ui_model  # noqa: E402
from calculate_tax_report import fmt_de  # noqa: E402
from test_app_ui import (  # noqa: E402
    assert_no_exception, make_dataset, make_xml, run_app,
)

OPTION = ('accountId="U123" assetCategory="OPT" currency="EUR" fxRateToBase="1" '
          'multiplier="100" putCall="P" underlyingSymbol="XYZ" '
          'underlyingConid="9" ')


def _option(tag, tid, side, code, when, quantity, price, pnl, strike, notes='',
            **lot):
    day = when[:10]
    extra = ''.join(f'{key}="{value}" ' for key, value in lot.items())
    kind = 'BookTrade' if notes else 'ExchTrade'
    level = 'CLOSED_LOT' if tag == 'Lot' else 'EXECUTION'
    return (
        f'<{tag} {OPTION}symbol="XYZ P{strike}" description="XYZ {strike} P" '
        f'conid="{strike}" strike="{strike}" expiry="2025-03-21" tradeID="{tid}" '
        f'transactionID="{tid}" buySell="{side}" openCloseIndicator="{code}" '
        f'dateTime="{when}" tradeDate="{day}" reportDate="{day}" '
        f'quantity="{quantity}" tradePrice="{price}" closePrice="{price}" '
        f'proceeds="{-quantity * price * 100}" cost="{pnl}" '
        f'fifoPnlRealized="{pnl}" ibCommission="-1" notes="{notes}" '
        f'levelOfDetail="{level}" transactionType="{kind}" {extra}/>')


def _body():
    """Zwei Puts auf XYZ: einer zurückgekauft, einer verfallen."""
    sold, bought = '2025-03-03 10:00:00', '2025-03-05 11:00:00'
    return '<Trades>' + ''.join([
        _option('Trade', '1', 'SELL', 'O', sold, -1, 2.5, 0, 40),
        _option('Trade', '2', 'SELL', 'O', sold, -1, 1.25, 0, 30),
        _option('Trade', '3', 'BUY', 'C', bought, 1, 3, -52, 40),
        _option('Lot', '1', 'BUY', '', bought, -1, 0, -52, 40,
                openDateTime=sold),
        _option('Trade', '4', 'BUY', 'C', '2025-03-21 16:20:00', 1, 0, 124, 30,
                notes='Ep'),
        _option('Lot', '2', 'BUY', '', '2025-03-21 16:20:00', -1, 0, 124, 30,
                openDateTime=sold),
    ]) + '</Trades>'


def _export(body):
    xml = make_xml(body=body)
    at = run_app(make_dataset([('a.xml', xml)]), nav='export')
    assert_no_exception(at, 'Export')
    return at


def _html(body):
    return _export(body).session_state['export_cache']['tax_office']


def _final(**values):
    return {**dict.fromkeys((
        'zeile_7', 'zeile_19', 'zeile_20', 'zeile_22', 'zeile_23', 'zeile_37',
        'zeile_38', 'quellensteuer', 'topf_1', 'topf_2', 'stocks_gain',
        'stocks_loss', 'dividends', 'interest', 'options_gain', 'options_loss',
        'stillhalter_gain', 'stillhalter_loss', 'termin_gain', 'termin_loss',
        'tbill_gain', 'tbill_loss',
        'funds_gain', 'funds_loss', 'derivatives_open', 'fx_loss'), 0), 'fx_gain': 1.0,
        'form_until_2024': None, 'fx_incomplete': False, **values}


def _direct(rows, base_currency='EUR', **context):
    return tax_office_report.build_tax_office_report({
        'tax_year': 2025, 'created_at': '', 'accounts': ['A'], 'period': None,
        'base_currency': base_currency, 'final': _final(), 'kap_inv_lines': [],
        'so_values': None, 'notices': [], 'switched_off': set(),
        'debit_interest': 0, 'fx_source': 'xml', 'category_labels': {},
        'topf_labels': [('Topf1', ''), ('Topf2', ''), ('KAP-INV', '')],
        'group_key': lambda row: row['symbol'], **context}, rows)


def _contracts(html):
    """Text je Kontrakt; Zellen durch | getrennt."""
    blocks = re.findall(r'<tbody><tr class="contract">.*?</tbody>', html, re.S)
    return [re.sub(r'<[^>]+>', '|', re.sub('</?a[^>]*>', '', block))
            for block in blocks]


def test_opening_and_closing_stand_together():
    bought_back, = [c for c in _contracts(_html(_body())) if '21MAR25 40 P' in c]
    assert bought_back.count('|XYZ P40|') == 2  # IBKR-Symbol je Vorgang
    opening = bought_back.index('|Verkauf|')
    closing = bought_back.index('|Kauf|')
    assert opening < closing
    assert '03.03.2025' in bought_back[:opening]
    assert '|2,50|' in bought_back[opening:closing]
    assert '-52,00' in bought_back[closing:]


def test_expiry_is_named():
    expired, = [c for c in _contracts(_html(_body())) if '21MAR25 30 P' in c]
    assert '|Verfall|' in expired
    assert '124,00' in expired


def _fee_correction(tid, amount, level='Currency'):
    return (
        f'<StatementOfFundsLine accountId="U123" currency="EUR" fxRateToBase="1" '
        f'activityCode="ADJ" tradeID="{tid}" transactionID="9{tid}" '
        'activityDescription="Commission Computed After Trade Reported (XYZ)" '
        f'date="2025-03-06" reportDate="2025-03-06" amount="{amount}" '
        f'levelOfDetail="{level}" />')


def test_fee_includes_later_corrections():
    """IBKR bucht alte Gebühr zurück und neue ein; der Trade behält die alte."""
    funds = '<StmtFunds>' + ''.join(
        _fee_correction(tid, amount, level)
        for level in ('Currency', 'BaseCurrency')
        for tid, amount in (('1', 1), ('1', -0.6), ('3', 1), ('3', -1.75))
    ) + '</StmtFunds>'
    plain, corrected = _export(_body()), _export(_body() + funds)
    before, after = (
        next(c for c in _contracts(at.session_state['export_cache']['tax_office'])
             if '21MAR25 40 P' in c) for at in (plain, corrected))
    split = after.index('|Kauf|')
    assert '|-0,60|' in after[:split]
    assert '|-1,75|' in after[split:]
    assert before.count('|-1,00|') == 2 and '|-1,00|' not in after
    assert '-52,00' in after[split:]


def test_form_values_equal_the_interface():
    at = _export(_body())
    html = at.session_state['export_cache']['tax_office']
    report = at.session_state['snapshot']['payload']['merged']
    final = ui_model.build_final_values(report, ui_model.effective_toggles(
        ui_model.default_toggles(), ui_model.toggle_availability(report)))
    for line, key in (('19', 'zeile_19'), ('22', 'zeile_22')):
        row, = re.findall(rf'Zeile {line}</td>.*?</tr>', html)
        assert f'>{fmt_de(final[key])} EUR<' in row, line


def test_assignment_links_premium_and_shares():
    """Angedienter Put: Prämie in Topf 2, Aktienverkauf in Topf 1."""
    sold, assigned, resold = (
        '2025-03-03 10:00:00', '2025-03-21 16:20:00', '2025-04-02 10:00:00')
    stock = (
        '<{tag} accountId="U123" assetCategory="STK" subCategory="COMMON" '
        'symbol="XYZ" description="XYZ CORP" conid="9" isin="US0000000009" '
        'tradeID="{tid}" transactionID="{tid}" dateTime="{when}" '
        'tradeDate="{day}" reportDate="{day}" buySell="{side}" '
        'openCloseIndicator="{code}" quantity="{quantity}" tradePrice="{price}" '
        'closePrice="{price}" proceeds="{proceeds}" cost="{cost}" '
        'fifoPnlRealized="{pnl}" fxRateToBase="1" ibCommission="0" '
        'currency="EUR" levelOfDetail="{level}" transactionType="{kind}" '
        'multiplier="1" notes="{notes}" {extra}/>')

    def share(tag, tid, side, code, when, quantity, price, pnl, kind, notes='',
              cost=0, extra=''):
        return stock.format(
            tag=tag, tid=tid, side=side, code=code, when=when, day=when[:10],
            quantity=quantity, price=price, pnl=pnl, kind=kind, notes=notes,
            proceeds=-quantity * price, cost=cost, extra=extra,
            level='CLOSED_LOT' if tag == 'Lot' else 'EXECUTION')

    html = _html('<Trades>' + ''.join([
        _option('Trade', '1', 'SELL', 'O', sold, -1, 2, 0, 40),
        _option('Trade', '2', 'BUY', 'C', assigned, 1, 0, 0, 40, notes='A'),
        share('Trade', '3', 'BUY', 'O', assigned, 100, 40, 0, 'BookTrade', 'A'),
        share('Trade', '4', 'SELL', 'C', resold, -100, 45, 699, 'ExchTrade',
              cost=-3801),
        share('Lot', '3', 'SELL', '', resold, 100, 0, 699, '', cost=3801,
              extra=f'openDateTime="{assigned}" '),
    ]) + '</Trades>')
    contracts = _contracts(html)
    premium, = [c for c in contracts if '└─ Aktie XYZ|' in c]
    shares, = [c for c in contracts if 'XYZ CORP' in c]
    assert '500,00' in shares, contracts
    assert 'Optionsprämie von 199,00 EUR aus der Andienung herausgerechnet' in shares
    # Kontoauszug 699, davon 199 Prämie, bleibt steuerlich 500.
    assert '|699,00 EUR|' in shares and '|(699,00)|' in shares
    assert '|-199,00|' in shares
    targets = set(re.findall(r'id="([^"]+)"', html))
    assert set(re.findall(r'href="#([^"]+)"', html)) <= targets


def test_text_from_ibkr_is_escaped_and_nothing_is_loaded():
    html = _html(_body().replace(
        'underlyingSymbol="XYZ"',
        'underlyingSymbol="&lt;script&gt;alert(1)&lt;/script&gt;"'))
    assert html.count('<script') == 1 and f'<script>{html_report.SCRIPT}' in html
    assert '&lt;script&gt;' in html
    assert 'http' not in html.replace('http-equiv', '')


def test_report_without_trades_still_builds():
    html = _html('<Trades></Trades>')
    assert 'Werte für die Steuererklärung' in html
    assert not _contracts(html)


def _openings(lot, opening):
    opening = {'transactionID': 'a', 'tradePrice': '1000', 'quantity': '10',
               'ibCommission': '-1', **opening}
    lot = {'transactionID': 'a', 'closingTransactionID': 'z', 'quantity': '100',
           'openDateTime': '2025-01-10 10:00:00', **lot}
    result, = calculate_tax_report._openings_by_close([lot], [opening])['z']
    return result


def test_opening_after_a_split_uses_todays_units():
    """10 Stück zu 1.000, danach Split 10:1: 100 Stück zu 100, Gebühr einmal."""
    opening = _openings({'_split_factor': 10.0}, {})
    assert (opening['quantity'], opening['tradePrice'],
            opening['ibCommission']) == (100, 100, -1)
    for lot in ({'_split_factor': None}, {}):  # Split ohne Beleg im Export
        unknown = _openings(lot, {})
        assert unknown['tradePrice'] is None and unknown['ibCommission'] is None


def test_derived_opening_is_marked():
    assert _openings({'quantity': '10'}, {'_open_rate_eur': 0.9})['derived'] is True
    assert _openings({}, {})['derived'] is False


def test_opening_names_its_exchange_rate():
    """Beide Wechselkurse stehen da, sonst ist die Umrechnung nicht prüfbar."""
    row = {'symbol': 'XYZ', 'assetCategory': 'STK', 'source': 'trades',
           'currency': 'USD', 'buySell': 'SELL', 'openClose': 'C',
           'fxRateToBase': 0.96349, 'pnl_eur': -65.52,
           'openings': [_openings({'quantity': '10'},
                                  {'fxRateToBase': '0.97125'})]}
    contract, = _contracts(_direct({'Topf1': [row]}))
    opening, closing = contract.split('|Verkauf|')
    assert '|0,97125|' in opening and '|0,96349|' in closing
    contract, = _contracts(_direct({'Topf1': [{**row, 'currency': 'EUR'}]}))
    assert '0,97' not in contract


def test_report_opens_without_download():
    frame, = [f.proto.srcdoc for f in _export(_body()).main
              if f.type == 'iframe' and 'Aufstellung im Browser öffnen' in f.proto.srcdoc]
    assert frame.count('</script>') == 1  # der Bericht beendet es nicht


def test_fund_results_are_shown_before_partial_exemption():
    """Trade und Tageskurs-Korrektur müssen dieselbe Ebene haben."""
    row = {'symbol': 'FND', 'assetCategory': 'STK', 'description': 'FUND'}
    html = _direct({'KAP-INV': [
        {**row, 'source': 'trades', 'pnl_eur': 1720.0},
        {**row, 'source': 'tageskurs_korrektur', 'pnl_eur': -700.0,
         'pnl_before_exemption_eur': -1000.0}]})
    total, = re.findall(r'<tr class="total"><td[^>]*>Summe Investmentfonds.*?</tr>', html)
    assert '>720,00<' in total
    contract, = _contracts(html)
    assert '· Fonds|' in contract


def test_repayments_and_summary_rows_are_not_called_sales():
    row = {'symbol': 'BILL', 'assetCategory': 'BILL', 'pnl_eur': 5.0,
           'fifoPnlRealized': 5.0, 'tradePrice': 0, 'ibCommission': 0}
    for source, label in (('tbill_maturity', 'Rückzahlung'),
                          ('pnl_summary', 'Ergebnis laut Übersicht')):
        contract, = _contracts(_direct({'Topf2': [{**row, 'source': source}]}))
        assert f'|{label}|' in contract and 'Verkauf' not in contract
        assert '|0,00|' not in contract


def test_sold_and_bought_options_have_their_own_sections():
    """Wechselkurs-Korrekturen folgen über die Menge der Seite der Option."""
    row = {'symbol': 'XYZ', 'assetCategory': 'OPT', 'fifoPnlRealized': 0}
    html = _direct({'Topf2': [
        {**row, 'source': 'trades', 'buySell': 'BUY', 'openClose': 'C',
         'pnl_eur': 10.0},
        {**row, 'source': 'tageskurs_korrektur', 'quantity': '-1',
         'pnl_eur': 1.0},
        {**row, 'source': 'stillhalter_korrektur', 'pnl_eur': 100.0},
        {**row, 'source': 'trades', 'buySell': 'SELL', 'openClose': 'C',
         'pnl_eur': -20.0},
        {**row, 'source': 'tageskurs_korrektur', 'quantity': '1',
         'pnl_eur': -2.0},
        {**row, 'source': 'pnl_summary', 'pnl_eur': 5.0}]})
    totals = re.findall(
        r'<tr class="total"><td[^>]*>Summe ([^<]+)</td><td[^>]*>([^<]+)', html)
    assert [(name.split(' (')[0], value) for name, value in totals] == [
        ('Stillhaltergeschäfte', '111,00'), ('Termingeschäfte', '-22,00'),
        ('Optionen ohne belegte Seite', '5,00')]


def test_print_leaves_out_the_bar_and_its_spacer():
    """Der Platzhalter für die Kopfleiste ergäbe sonst leere Druckseiten."""
    style = _direct({}).split('<style>')[1].split('</style>')[0]
    assert '#space' in style.split('@media print')[1]


def test_partial_year_names_its_period():
    period = {'status': 'Teiljahr', 'periods': ['Konto A: 01.01. bis 30.06.2025']}
    assert 'Konto A: 01.01. bis 30.06.2025' in _direct({}, period=period)


def test_collapsed_sum_has_no_negative_zero():
    row = {'symbol': 'AAA', 'assetCategory': 'STK', 'source': 'trades',
           'currency': 'EUR', 'pnl_eur': -0.001}
    assert '-0,00' not in _direct({'Topf1': [row]})


def test_sum_stands_below_the_trades_of_each_instrument():
    row = {'assetCategory': 'STK', 'source': 'trades', 'currency': 'EUR'}
    html = _direct({'Topf1': [
        {**row, 'symbol': 'AAA', 'pnl_eur': 10.0},
        {**row, 'symbol': 'AAA', 'pnl_eur': 2.0}]})
    lines = re.findall(r'<tr class="(\w+)">(.*?)</tr>', html)
    names = [css for css, _ in lines]
    start = names.index('contract')
    assert names[start:start + 4] == ['contract', 'closing', 'closing', 'sum']
    assert '12,00' not in lines[start][1] and '>12,00<' in lines[start + 3][1]


def test_sections_and_currencies_collapse_and_print_open():
    row = {'assetCategory': 'STK', 'source': 'trades', 'fifoPnlRealized': 1}
    html = _direct({'Topf1': [
        {**row, 'symbol': 'AAA', 'currency': 'USD', 'pnl_eur': 10.0},
        {**row, 'symbol': 'BBB', 'currency': 'EUR', 'pnl_eur': 5.0}]})
    summaries = [re.sub('<[^>]+>', '|', text) for text in re.findall(
        r'<details class="group"[^>]*><summary>(.*?)</summary>', html)]
    assert '|Aktien||15,00 EUR|' in summaries
    first, second = [i for i, text in enumerate(summaries) if 'Währung' in text]
    assert summaries[first] == 'Währung EUR|5,00 EUR|'
    assert summaries[second] == 'Währung USD|10,00 EUR|'
    # Jede Währung beginnt mit ihrer Überschrift und eigenem Tabellenkopf.
    for currency in html.split('<summary>Währung ')[1:]:
        assert currency.index('<th>Datum, Zeit') < currency.index('class="contract"')
    assert html.count('<details') == html.count('</details>')
    assert 'details[open] > summary .num { display:none; }' in html
    assert 'id="toggle-all"' in html and 'beforeprint' in html


def test_options_over_the_turn_of_the_year_are_orange():
    option = {'symbol': 'XYZ  250620P00040000', 'assetCategory': 'OPT',
              'currency': 'USD', 'pnl_eur': 9.0, 'quantity': '1',
              'strike': '40', 'expiry': '20250620', 'putCall': 'P',
              'buySell': 'STO', 'openClose': 'O', 'tradePrice': 1.5,
              'description': 'Prämie'}
    html = _direct({'Topf2': [
        {**option, 'source': 'zufluss'},
        {**option, 'source': 'zufluss', 'is_transferred': True},
        {**option, 'source': 'zufluss', 'is_partly_transferred': True},
        {**option, 'source': 'zufluss_korrektur'}]})
    rows = re.findall(r'<tr class="(open|prior)">(.*?)</tr>', html)
    texts = [(css, re.sub('<[^>]+>', '|', text)) for css, text in rows]
    assert [css for css, _ in texts] == ['open', 'open', 'open', 'prior']
    for (_, text), label in zip(texts, (
            'Position offen', 'Übertragene Position',
            'Teils übertragene Position')):
        assert f'|{label}|' in text and '|XYZ 250620P00040000|' in text
    assert 'Prämie aus Vorjahr' in texts[3][1]
    assert '|1,50|' in texts[0][1]
    style = html.split('<style>')[1].split('</style>')[0]
    assert '.trades .open td, .trades .prior td' in style


def test_assigned_premium_stays_with_its_currency():
    """Die Prämienzeile einer Andienung kennt sonst keine Währung."""
    html = _html('<Trades>' + ''.join([
        _option('Trade', '1', 'SELL', 'O', '2025-03-03 10:00:00', -1, 2, 0, 40),
        _option('Trade', '2', 'BUY', 'C', '2025-03-21 16:20:00', 1, 0, 0, 40,
                notes='A')]) + '</Trades>')
    assert '|Andienung|' in _contracts(html)[0] and 'ohne Angabe' not in html
