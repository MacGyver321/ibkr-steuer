"""Überleitung vom Kontoauszug zur Anlage KAP und Seite der Währungsbewegungen."""
import contextlib
import importlib
import io
import itertools
import os
import re
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import calculate_tax_report  # noqa: E402
import line_bridge  # noqa: E402
import office_bridge  # noqa: E402
import ui_model  # noqa: E402
from test_app_ui import assert_no_exception, make_dataset, make_xml, run_app  # noqa: E402
from test_html_report import _option  # noqa: E402
from test_tax_office_report import _direct, _stock_sale  # noqa: E402

# Laut Kontoauszug: Aktie 200 USD zu 0,9 = 180 EUR, Währung 5 - 2 + 4 = 7 EUR.
STATEMENT = (
    '<FIFOPerformanceSummaryInBase>'
    '<FIFOPerformanceSummaryUnderlying assetCategory="STK" symbol="ABC" conid="5" '
    'isin="US0000000005" realizedSTProfit="180" realizedSTLoss="0" '
    'totalRealizedPnl="180"/>'
    '<FIFOPerformanceSummaryUnderlying assetCategory="CASH" symbol="USD" conid="9" '
    'realizedSTProfit="9" realizedSTLoss="-2" totalRealizedPnl="7"/>'
    '<FIFOPerformanceSummaryUnderlying assetCategory="" symbol="" '
    'description="Total (All Assets)" totalRealizedPnl="{total}"/>'
    '</FIFOPerformanceSummaryInBase>')


def _cash(tid, code, text, usd, eur, day='2025-04-02'):
    row = ('<StatementOfFundsLine accountId="U123" transactionID="{tid}" '
           'activityCode="{code}" activityDescription="{text}" symbol="ABC" '
           'isin="US0000000005" date="{day}" reportDate="{booked}" '
           'levelOfDetail="{level}" currency="{currency}" amount="{amount}" '
           'fxRateToBase="{rate}"/>')
    values = dict(tid=tid, code=code, text=text, day=day, booked='2025-04-03')
    return (row.format(**values, level='BaseCurrency', currency='EUR', amount=eur,
                       rate=1)
            + row.format(**values, level='Currency', currency='USD', amount=usd,
                         rate=0.9))


FUNDS = '<StmtFunds>' + ''.join((
    _cash('71', 'DIV', 'ABC Dividend', 10, 9), _cash('72', 'FRTAX', 'ABC US Tax', -1.5, -1.35),
    _cash('73', 'DINT', 'USD Debit Interest', -4, -3.6),
    _cash('74', 'OFEE', 'Market Data', -2, -1.8))) + '</StmtFunds>'


def _fx(quantity, pnl, code, text):
    return ('<FxTransaction accountId="U123" functionalCurrency="EUR" fxCurrency="USD" '
            f'activityDescription="{text}" dateTime="2025-06-03 10:00:00" '
            f'reportDate="2025-06-03" quantity="{quantity}" proceeds="50" cost="-45" '
            f'realizedPL="{pnl}" code="{code}" levelOfDetail="TRANSACTION"/>')


CURRENCY = '<FxTransactions>' + ''.join((
    _fx(100, 0, 'O', 'Zufluss'), _fx(-50, 5, 'C', 'Abfluss A'),
    _fx(-50, -2, 'C', 'Abfluss B'), _fx(40, 4, 'C', 'Tilgung &lt;b&gt;'))
    ) + '</FxTransactions>'


def _body(total=187, options=''):
    trades = _stock_sale(lot=True).replace('</Trades>', options + '</Trades>')
    return trades + STATEMENT.format(total=total) + FUNDS + CURRENCY


def _export(xmls):
    at = run_app(make_dataset([(f'{i}.xml', xml) for i, xml in enumerate(xmls)]),
                 nav='export')
    assert_no_exception(at, 'Export')
    return at


def _bridges(report):
    """Zeilen (Bezeichnung, Betrag) der Überleitung in Lesereihenfolge."""
    section = report.split('id="ueberleitung"')[1].split(
        '<details class="group" id=')[0]
    return re.findall(r'<td>([^<]+)</td><td class="num[^"]*">([^<]+)</td>', section)


def test_bridge_leads_from_the_statement_to_the_form():
    report = _export([make_xml(body=_body())]).session_state['export_cache']
    rows = _bridges(report['tax_office'])
    assert rows[0] == ('Realisierter Gewinn oder Verlust, Gesamt (Alle '
                       'Vermögenswerte)', '187,00')
    assert dict(rows)['Dividenden'] == '9,00'
    # 1000 USD zu 0,8 gekauft, von IBKR aber mit 0,9 umgerechnet: +100 EUR.
    daily, = [amount for label, amount in rows if label.startswith('Währungsumrechnung')]
    assert daily == '100,00'
    assert '(§ 20 Abs. 4 Satz 1 EStG)' in report['tax_office']
    assert 'steht in der Spalte „Korrektur EUR“' in report['tax_office']
    assert '>0,80000</td>' in report['tax_office']  # Spalte „Wechselkurs“
    assert 'umgerechnet mit 0,' not in report['tax_office']
    # Die Schuldtilgung (+4) zählt ohne geänderten Schalter nicht.
    assert dict(rows)['Fremdwährungsgewinne und -verluste: abweichend vom '
                      'Kontoauszug angesetzt'] == '-4,00'
    assert rows[-1] == ('Anlage KAP, Zeile 19', '292,00')
    assert report['unexplained'] == [] and 'Übrige' not in report['tax_office']


def test_unexplained_difference_is_shown_and_reported():
    at = _export([make_xml(body=_body(total=150))])
    cache = at.session_state['export_cache']
    assert ('Übrige Unterschiede', '37,00') in _bridges(cache['tax_office'])
    assert cache['unexplained'] == [('U123', 37.0)]
    assert any('37,00 EUR Unterschied' in item.value for item in at.warning)


def test_missing_statement_total_is_admitted():
    report = _export([make_xml(body=_stock_sale(lot=True))]
                     ).session_state['export_cache']
    assert 'keine Gesamtsumme in Euro' in report['tax_office']
    assert report['unexplained'] == [] and report['currency'] == ''


def test_every_account_has_its_own_bridge_and_they_add_up():
    second = make_xml(body=_body().replace('U123', 'U456'), account='U456')
    cache = _export([make_xml(body=_body()), second]).session_state['export_cache']
    rows = _bridges(cache['tax_office'])
    assert '<h3>Konto U123</h3>' in cache['tax_office']
    assert '<h3>Konto U456</h3>' in cache['tax_office']
    assert rows[-3:] == [('Konto U123', '292,00'), ('Konto U456', '292,00'),
                         ('Anlage KAP, Zeile 19', '584,00')]


def test_bookings_name_day_and_amount_of_the_statement():
    report = _export([make_xml(body=_body())]).session_state['export_cache'][
        'tax_office']
    text = re.sub(r'(<[^>]+>)+', '|', report)
    assert '|02.04.2025|ABC Dividend|10,00 USD|9,00|' in text
    assert '|02.04.2025|ABC US Tax|-1,50 USD|-1,35|' in text
    assert '|Sollzinsen und Leihgebühren|-3,60|' in text
    assert '|Sonstige Gebühren, etwa für Marktdaten|-1,80|' in text


def test_trades_are_grouped_by_currency_with_subtotals():
    report = _export([make_xml(body=_body())]).session_state['export_cache'][
        'tax_office']
    assert 'Währung USD' in report
    assert re.search(r'Gesamt USD</td><td class="num">200,00 USD</td><td></td>'
                     r'.*?<td class="num gain">280,00</td>', report)


def test_open_premium_is_listed_with_the_name_of_the_statement():
    sold = _option('Trade', '31', 'SELL', 'O', '2025-12-29 10:00:00', -1, 2, 0, 40)
    report = _export([make_xml(body=_body(options=sold))]
                     ).session_state['export_cache']['tax_office']
    assert '2025 verkauft, am Jahresende noch offen' in report
    assert re.search(r'<td>XYZ \d\d[A-Z]{3}\d\d 40 [PC]</td><td>29.12.2025</td>', report)


def test_currency_page_matches_the_form_and_marks_debt():
    page = _export([make_xml(body=_body())]).session_state['export_cache']['currency']
    text = re.sub(r'(<[^>]+>)+', '|', page)
    assert '|Gewinne|5,00|' in text and '|Verluste|-2,00|' in text
    assert '|Ergebnis USD|3,00|' in text
    # Zugeklappt steht dasselbe Ergebnis neben der Überschrift.
    assert '</h2><span class="num">3,00 EUR</span></summary>' in page
    assert '(Tilgung, nicht angesetzt)' in page
    assert '<b>' not in page and 'Tilgung &lt;b&gt;' in page


def test_total_of_several_exports_of_a_year_is_added():
    report = {'office_statement_summary': [
        {'category': '', 'isin': '', 'realized': 1.5},
        {'category': '', 'isin': '', 'realized': 2.0},
        {'category': 'STK', 'isin': '', 'realized': 3.5}]}
    assert office_bridge.statement_total(report) == 3.5
    report['office_statement_summary'] = report['office_statement_summary'][2:]
    assert office_bridge.statement_total(report) == 3.5
    assert office_bridge.statement_total({'office_statement_summary': []}) is None


# Rechenbeispiele anderer Tests: Modul, Test und der erwartete Posten.
SCENARIOS = (
    ('test_prior_year_transaction_tax',
     'test_tax_of_the_purchase_year_reduces_the_gain_of_the_sale',
     'Anschaffungsnebenkosten', -9.0),
    ('test_cross_year_call_short', 'test_fund_is_corrected_in_kap_inv',
     'Investmenterträge', -559.2),
    ('test_kap_inv_put_roc_basis',
     'test_cross_year_qdte_uses_the_same_full_basis', 'Investmenterträge', 395.87),
    ('test_stock_split_assignments',
     'test_anlage_so_cross_year_partial_sale_uses_full_assignment',
     'Private Veräußerungsgeschäfte', -600.0),
    ('test_qyld_and_special_products',
     'test_put_premium_turns_gain_into_loss_in_the_bucket_of_the_product',
     '', None),
    ('test_option_transfers', 'test_buyback_in_following_year',
     'Stillhalterprämien bei Depotübertrag', -474.05),
    ('test_cross_year_series',
     'test_future_option_assignments_correct_only_embedded_future_pnl', '', None),
    ('test_cross_year_series',
     'test_cross_year_future_assignment_corrects_only_current_close',
     'Stillhalterprämien bei Andienung', -200.0),
)


def _statement_rows(folder, report):
    """Übersicht des Kontoauszugs aus IBKRs Ergebnis je Geschäft nachgebildet."""
    rows = [{'category': 'CASH', 'isin': '', 'realized': row['realized']}
            for row in report['currency_bookings']]
    for trade in calculate_tax_report.load_csv(os.path.join(folder, 'trades.csv')):
        day = calculate_tax_report.parse_date(
            trade.get('reportDate') or trade.get('dateTime'))
        if day and day.year == report['tax_year'] and trade['assetCategory'] != 'CASH':
            rows.append({
                'category': trade['assetCategory'],
                'isin': (trade.get('isin') or '').strip(),
                'realized': float(trade.get('fifoPnlRealized') or 0)
                * float(trade.get('fxRateToBase') or 1)})
    return rows


def _bridges_of_scenario(module, name):
    """Alle Überleitungen, die ein vorhandenes Rechenbeispiel ergibt."""
    found, lines = [], []
    original = calculate_tax_report.calculate_tax

    def calculate(folder, *args, **options):
        report = original(folder, *args, **options)
        shown = {**report, 'office_statement_summary': _statement_rows(folder, report)}
        for zufluss, invstg, tageskurs in itertools.product((True, False), repeat=3):
            toggles = {'zufluss': zufluss, 'invstg': invstg, 'tageskurs': tageskurs}
            found.append((toggles, office_bridge.build_bridge(
                shown, ui_model.build_final_values(shown, toggles), toggles)))
            for years in ((), (report['tax_year'],)):  # Formular neu und alt
                with mock.patch.object(ui_model, 'YEARS_WITH_LINE_24', years):
                    final = ui_model.build_final_values(shown, toggles)
                lines.append((toggles, final))
        return report

    loaded = importlib.import_module(module)
    patches = [mock.patch.object(target, 'calculate_tax', calculate)
               for target in (calculate_tax_report, loaded)
               if hasattr(target, 'calculate_tax')]
    with contextlib.ExitStack() as stack, contextlib.redirect_stdout(io.StringIO()):
        for patch in patches:
            stack.enter_context(patch)
        cases = [case for case in vars(loaded).values() if isinstance(case, type)
                 and issubclass(case, unittest.TestCase) and hasattr(case, name)]
        if cases:
            result = unittest.TestResult()
            cases[0](name).run(result)
            assert result.wasSuccessful(), result.errors + result.failures
        else:
            getattr(loaded, name)()
    assert found, (module, name)
    return found, lines


def test_every_correction_of_the_calculation_has_an_item():
    for module, name, label, amount in SCENARIOS:
        bridges, lines = _bridges_of_scenario(module, name)
        for toggles, bridge in bridges:
            assert office_bridge.is_explained(bridge), (name, toggles, bridge)
        for toggles, final in lines:
            items = line_bridge.line_items(final)
            for line, end in line_bridge.form_values(final).items():
                total = sum(amount for _, amount in items[line])
                assert abs(total - end) < 0.006, (name, toggles, line, total, end)
        if label:
            shown = [step[1] for toggles, bridge in bridges
                     for step in bridge['steps'] if step[0].startswith(label)]
            assert amount in shown, (name, shown)


def test_missing_or_partial_overview_is_no_zero():
    body = _body().replace('totalRealizedPnl', 'other')
    halves = [make_xml(body=_body(), to_date='2025-06-30'),
              make_xml(body='', from_date='2025-07-01')]
    full = [make_xml(body=_body(), to_date='2025-06-30'),
            make_xml(body=_body(), from_date='2025-07-01')]
    without = [xml.replace('totalRealizedPnl', 'other') for xml in full]
    for xmls in ([make_xml(body=body)], halves, without, [full[0], without[1]]):
        cache = _export(xmls).session_state['export_cache']
        assert 'keine Gesamtsumme in Euro' in cache['tax_office']
        assert cache['unexplained'] == []


def _report(switched_off=(), variante_b=False, period=None, **audit):
    """Aufstellung nur aus den angegebenen Belegen."""
    details = {'account_ids': ['U1'], 'prior_zufluss_details': [],
               'stillhalter_details': [], 'zufluss_details': [], **audit}
    bookings = [
        {'kind': kind, 'date': '2025-03-04', 'description': kind, 'currency': 'EUR',
         'amount': 1.0, 'amount_eur': 1.0}
        for kind in ('fund_dividend', 'fund_tax', 'domestic_dividend',
                     'domestic_tax', 'unassigned_tax')]
    return _direct({}, switched_off=set(switched_off), period=period, statements=[{
        'account_id': 'U1', 'final': {'topf_1': 0, 'topf_2': 0},
        'toggles': {'invstg': 'invstg' not in switched_off,
                    'variante_b': variante_b},
        'report': {'audit': details, 'income_bookings': bookings,
                   'office_statement_summary': [], 'base_currency': 'EUR'}}])


def test_income_headings_follow_the_settings():
    normal, plain, variant = (
        _report(), _report(switched_off=['invstg']), _report(variante_b=True))
    assert 'Anlage KAP-INV, vor Teilfreistellung' in normal
    assert 'KAP-INV' not in plain and 'nur der Teil' not in plain
    assert 'in Zeile 19 enthalten' in variant and 'in Zeile 19 enthalten' not in normal
    # Deutsche Steuer auf Fonds steht in keiner Formularzeile.
    credited = normal.split('<summary>Inländische Steuer<')[1].split(
        '<details class="group kind"')[0]
    assert 'domestic_tax' in credited and 'unassigned_tax' not in credited


def test_open_premiums_name_partial_periods_and_transfers():
    option = {'symbol': 'XYZ 1', 'strike': '40', 'expiry': '2025-09-19',
              'putCall': 'P', 'quantity': 1, 'premium_raw': 10, 'premium_eur': 10,
              'sell_date': '2025-05-05', 'currency': 'EUR',
              'transferred_quantity': 0}
    full = _report(zufluss_details=[option])
    assert 'am Jahresende noch offen' in full and 'noch 2025 verfallen' in full
    part = _report(zufluss_details=[option], period={'status': 'Teiljahr'})
    assert 'am Ende des Zeitraums noch offen' in part and 'verfallen' not in part
    moved = _report(zufluss_details=[{**option, 'transferred_quantity': 1}])
    assert 'auf ein anderes Konto übertragen' in moved
    assert 'noch offen' not in moved
    partly = _report(zufluss_details=[
        {**option, 'quantity': 3, 'transferred_quantity': 1}])
    assert 'ganz oder teilweise auf ein anderes Konto übertragen' in partly


def test_bridge_to_line_19_is_marked_as_unfit_for_the_form_until_2024():
    """Ihre Zeile 19 zieht die Verluste ab, die bis 2024 in Zeile 24 stehen."""
    from test_statement_bridge import _body as original_body, _export as original
    xml = make_xml(body=original_body())
    for year, expected in (('2022', True), ('2025', False)):
        at = original(xml.replace('2025', year))
        assert at.session_state['export_cache']['statement_bridge'], year
        hint = any(f'Nicht für das Formular {year}' in item.value for item in at.info)
        assert hint is expected, year


def test_statement_values_for_the_report_keep_gaps_visible():
    """Die Aufstellung braucht keine Gesamtzeile, aber jeden Einzelwert."""
    from test_statement_bridge import _body as original_body, _export as original
    body = original_body()
    total, = re.findall(
        r'<FIFOPerformanceSummaryUnderlying(?=[^>]*assetCategory="")[^>]*/>', body)
    page = original(make_xml(body=body.replace(total, ''))).session_state[
        'export_cache']['tax_office']
    assert '>187,00<' in page.split('id="ueberleitung"')[1]
    gap = re.sub(r'(assetCategory="CASH"[^>]*totalRealizedPnl=")[^"]*', r'\1', body)
    assert gap != body
    page = original(make_xml(body=gap)).session_state['export_cache']['tax_office']
    assert 'Übrige Unterschiede' not in page
