"""Überleitung vom Kontoauszug zu jeder Formularzeile."""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from test_app_ui import assert_no_exception, make_dataset, make_xml, run_app  # noqa: E402
from test_html_report import _option  # noqa: E402
from test_tax_office_report import _stock_sale  # noqa: E402

SOLD, BACK = '2025-03-03 10:00:00', '2025-03-05 11:00:00'
# Verkaufte Optionen +150 und -60, gekaufte Optionen +80 und -200 (EUR).
OPTIONS = ''.join(
    _option('Trade', f'{strike}1', first, 'O', SOLD, sign, 2, 0, strike)
    + _option('Trade', f'{strike}2', second, 'C', BACK, -sign, 1, pnl, strike)
    + _option('Lot', f'{strike}1', second, '', BACK, sign, 0, pnl, strike,
              openDateTime=SOLD)
    for strike, first, second, sign, pnl in (
        (40, 'SELL', 'BUY', -1, 150), (41, 'SELL', 'BUY', -1, -60),
        (42, 'BUY', 'SELL', 1, 80), (43, 'BUY', 'SELL', 1, -200)))


def _summary(option_loss=-260):
    """Übersicht des Kontoauszugs: Aktie +180, Optionen +230 und -260."""
    rows = (('STK', 'ABC', 180, 0), ('OPT', 'XYZ', 230, option_loss))
    return '<FIFOPerformanceSummaryInBase>' + ''.join(
        f'<FIFOPerformanceSummaryUnderlying assetCategory="{category}" '
        f'symbol="{symbol}" conid="{symbol}" realizedSTProfit="{gain}" '
        f'realizedLTProfit="0" realizedSTLoss="{loss}" realizedLTLoss="0" '
        f'totalRealizedPnl="{gain + loss}"/>' for category, symbol, gain, loss in rows
    ) + ('<FIFOPerformanceSummaryUnderlying assetCategory="" symbol="" '
         f'totalRealizedPnl="{410 + option_loss}"/></FIFOPerformanceSummaryInBase>')


def _xml(year, summary, account='U123'):
    body = _stock_sale(lot=True).replace('</Trades>', OPTIONS + '</Trades>') + summary
    return make_xml(body=body).replace('2025-', f'{year}-').replace('U123', account)


def _export(*xmls):
    at = run_app(make_dataset([(f'{i}.xml', xml) for i, xml in enumerate(xmls)]),
                 nav='export')
    assert_no_exception(at, 'Export')
    return at


def _page(at):
    return at.session_state['export_cache']['lines']


def _rows(page, line):
    """Zeilen (Bezeichnung, Betrag) einer Formularzeile in Lesereihenfolge."""
    section = page.split(f'id="zeile-{line}"')[1].split('</details>')[0]
    return re.findall(r'<td>([^<]+)</td><td class="num[^"]*">([^<]+)</td>', section)


def _lines(page):
    return re.findall(r'<details class="group" id="zeile-(\d+)"', page)


def test_lines_of_the_form_until_2024():
    page = _page(_export(_xml(2022, _summary())))
    assert _lines(page) == ['19', '20', '21', '22', '24']
    assert _rows(page, 20) == [
        ('Aktien: Gewinne laut Kontoauszug', '180,00'),
        ('Währungsumrechnung zum Zeitpunkt der Anschaffung und der Veräußerung '
         '(§ 20 Abs. 4 Satz 1 EStG)', '100,00'),
        ('Anlage KAP, Zeile 20', '280,00')]
    assert _rows(page, 21) == [
        ('Aktien- und Indexoptionen: Ergebnis laut Kontoauszug', '-30,00'),
        ('Verluste aus Termingeschäften: stehen in Zeile 24', '200,00'),
        ('Anlage KAP, Zeile 21', '170,00')]
    assert _rows(page, 22) == [
        ('Aktien- und Indexoptionen: Verluste laut Kontoauszug', '260,00'),
        ('Verluste aus Termingeschäften: stehen in Zeile 24', '-200,00'),
        ('Anlage KAP, Zeile 22', '60,00')]
    assert _rows(page, 24) == [
        ('Aktien- und Indexoptionen: Verluste laut Kontoauszug', '260,00'),
        ('Verluste aus Stillhaltergeschäften: stehen in den Zeilen 21 und 22', '-60,00'),
        ('Anlage KAP, Zeile 24', '200,00')]
    assert _rows(page, 19)[0] == (
        'Realisierter Gewinn oder Verlust laut Kontoauszug, alle Vermögenswerte', '150,00')
    assert _rows(page, 19)[-1] == ('Anlage KAP, Zeile 19', '450,00')


def test_form_values_carry_the_titles_of_the_form():
    cache = _export(_xml(2022, _summary())).session_state['export_cache']
    for title in ('Gewinne aus Aktienveräußerungen',
                  'Einkünfte aus Stillhalterprämien und Gewinne aus Termingeschäften',
                  'Verluste ohne Verluste aus der Veräußerung von Aktien',
                  'Verluste aus der Veräußerung von Aktien'):
        assert f'<td>{title}</td>' in cache['tax_office'], title


def test_form_since_2025_has_no_lines_21_and_24():
    page = _page(_export(_xml(2025, _summary())))
    assert _lines(page) == ['19', '20', '22']
    assert _rows(page, 19)[-1] == ('Anlage KAP, Zeile 19', '250,00')
    assert _rows(page, 22)[-1] == ('Anlage KAP, Zeile 22', '260,00')
    assert 'stehen in Zeile 24' not in page


def test_unexplained_difference_is_shown_on_the_page_and_in_the_app():
    at = _export(_xml(2022, _summary(option_loss=-250)))
    assert ('Übrige Unterschiede', '10,00') in _rows(_page(at), 22)
    warning, = [item.value for item in at.warning if 'Zeile 22' in item.value]
    assert 'Zeile 22: 10,00 EUR' in warning and 'Zeile 24: 10,00 EUR' in warning


def test_accounts_add_up_in_every_line():
    page = _page(_export(
        _xml(2022, _summary()), _xml(2022, _summary(), account='U456')))
    assert _rows(page, 24)[-3:] == [
        ('Konto U123', '200,00'), ('Konto U456', '200,00'),
        ('Anlage KAP, Zeile 24', '400,00')]


def test_statement_without_gains_and_losses_gives_no_page():
    summary = re.sub(r'realizedST(Profit|Loss)="[^"]*" ', '', _summary())
    at = _export(_xml(2022, summary))
    assert _page(at) == ''
    assert not any('je Formularzeile' in button.label
                   for button in at.get('download_button'))


def _overview_only(isin, gain, loss):
    """Papier ohne Geschäft im Export, nur in der Übersicht des Kontoauszugs."""
    row = ('<FIFOPerformanceSummaryUnderlying assetCategory="STK" subCategory="ETF" '
           f'symbol="ONLY" conid="9" isin="{isin}" realizedSTProfit="{gain}" '
           f'realizedLTProfit="0" realizedSTLoss="{loss}" realizedLTLoss="0" '
           f'totalRealizedPnl="{gain + loss}"/>')
    return _summary().replace(
        '<FIFOPerformanceSummaryUnderlying', row + '<FIFOPerformanceSummaryUnderlying',
        1).replace('totalRealizedPnl="150"', f'totalRealizedPnl="{150 + gain + loss}"')


def test_papers_only_in_the_overview_are_explained():
    note = _page(_export(_xml(2025, _overview_only('US06748M1962', 0, -50))))
    assert _rows(note, 22)[1] == (
        'Zertifikate und Personengesellschaften: im Kontoauszug unter Aktien', '50,00')
    assert _rows(note, 22)[-1] == ('Anlage KAP, Zeile 22', '310,00')
    fund = _page(_export(_xml(2025, _overview_only('US78462F1030', 125, -25))))
    assert ('Investmenterträge: stehen in der Anlage KAP-INV', '-125,00') in _rows(fund, 20)
    assert ('Investmenterträge: stehen in der Anlage KAP-INV', '-25,00') in _rows(fund, 23)
    assert 'Übrige Unterschiede' not in note + fund


def test_missing_long_term_fields_are_no_zero():
    summary = re.sub(r'realizedLT(Profit|Loss)="[^"]*" ', '', _summary())
    assert _page(_export(_xml(2022, summary))) == ''


def test_page_opens_without_download():
    frames = [f.proto.srcdoc for f in _export(_xml(2022, _summary())).main
              if f.type == 'iframe']
    assert any('Überleitung je Formularzeile im Browser öffnen' in f for f in frames)
