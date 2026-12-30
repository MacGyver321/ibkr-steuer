"""Zusammensetzung jeder Zeile der Anlage KAP ab Zeile 19."""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import line_bridge  # noqa: E402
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


def _xml(year, account='U123'):
    body = _stock_sale(lot=True).replace('</Trades>', OPTIONS + '</Trades>')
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


WRITTEN = 'Stillhaltergeschäfte (verkaufte Optionen)'
BOUGHT = 'Termingeschäfte (gekaufte Optionen, Futures, CFDs)'


def test_lines_of_the_form_until_2024():
    page = _page(_export(_xml(2022)))
    assert _lines(page) == ['19', '20', '21', '22', '24']
    assert _rows(page, 19) == [
        ('Aktien', '280,00'), (WRITTEN, '90,00'), (f'{BOUGHT}: nur Gewinne', '80,00'),
        ('Anlage KAP, Zeile 19', '450,00')]
    assert 'Nicht enthalten: 200,00 EUR Verluste aus Termingeschäften.' in page
    assert _rows(page, 20) == [
        ('Aktien: Gewinne', '280,00'), ('Anlage KAP, Zeile 20', '280,00')]
    assert _rows(page, 21) == [
        (f'{WRITTEN}: Gewinne', '150,00'), (f'{WRITTEN}: Verluste', '-60,00'),
        (f'{BOUGHT}: Gewinne', '80,00'), ('Anlage KAP, Zeile 21', '170,00')]
    assert _rows(page, 22) == [
        (f'{WRITTEN}: Verluste', '60,00'), ('Anlage KAP, Zeile 22', '60,00')]
    assert _rows(page, 24) == [
        (f'{BOUGHT}: Verluste', '200,00'), ('Anlage KAP, Zeile 24', '200,00')]


def test_form_values_carry_the_titles_of_the_form():
    cache = _export(_xml(2022)).session_state['export_cache']
    for title in ('Gewinne aus Aktienveräußerungen',
                  'Einkünfte aus Stillhalterprämien und Gewinne aus Termingeschäften',
                  'Verluste ohne Verluste aus der Veräußerung von Aktien',
                  'Verluste aus der Veräußerung von Aktien'):
        assert f'<td>{title}</td>' in cache['tax_office'], title


def test_form_since_2025_has_no_lines_21_and_24():
    page = _page(_export(_xml(2025)))
    assert _lines(page) == ['19', '20', '22']
    assert _rows(page, 19) == [
        ('Aktien', '280,00'), (WRITTEN, '90,00'), (BOUGHT, '-120,00'),
        ('Anlage KAP, Zeile 19', '250,00')]
    assert _rows(page, 22) == [
        (f'{WRITTEN}: Verluste', '60,00'), (f'{BOUGHT}: Verluste', '200,00'),
        ('Anlage KAP, Zeile 22', '260,00')]
    assert 'Nicht enthalten' not in page


def test_accounts_add_up_in_every_line():
    page = _page(_export(_xml(2022), _xml(2022, account='U456')))
    assert _rows(page, 24) == [
        (f'{BOUGHT}: Verluste', '200,00'),
        ('Anlage KAP, Zeile 24, Anteil dieses Kontos', '200,00')] * 2 + [
        (f'{BOUGHT}: Verluste', '400,00'), ('Anlage KAP, Zeile 24', '400,00')]


def test_special_cases_are_named():
    names = ('stocks', 'stillhalter', 'termin', 'fx', 'tbill', 'options')
    final = {f'{name}_{side}': 0.0 for name in names for side in ('gain', 'loss')}
    final.update(form_until_2024=None, dividends=0.0, interest=0.0, funds_gain=0.0,
                 funds_loss=0.0, derivatives_open=50.0, stillhalter_gain=-300.0)
    items = line_bridge.line_items(final, with_funds=True)
    assert items['20'][0][0] == 'Aktien und Fonds: Gewinne'
    assert items['21'][0][0].endswith('Gewinne, nach Abzug der Prämien aus Vorjahren')
    assert 'Übrige Kapitalanlagen, einschließlich Optionen ohne belegte Seite' in dict(
        items['19'])


def test_page_opens_without_download():
    frames = [f.proto.srcdoc for f in _export(_xml(2022)).main
              if f.type == 'iframe']
    assert any('Zusammensetzung je Formularzeile im Browser öffnen' in f for f in frames)
