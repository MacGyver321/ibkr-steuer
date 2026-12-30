"""Einstand beim Verkauf niedriger als bezahlt: Hinweis auf Kapitalrückzahlung.

IBKR stuft Dividenden manchmal nachträglich als Kapitalrückzahlung ein und
senkt den Einstand, ohne die Dividende zu stornieren (Issue #58). Der Ablauf
stammt aus einem echten Export, die Zahlen sind erfunden.
"""
import contextlib
import io
import os
import re
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ui_model  # noqa: E402
from calculate_tax_report import calculate_tax  # noqa: E402
from helpers import extract  # noqa: E402
from test_app_ui import make_xml  # noqa: E402
from test_html_report import _export  # noqa: E402

BOUGHT, SOLD = '2024-10-02 10:00:00', '2025-02-13 10:00:00'


def _row(tag, tid, side, code, when, quantity, cost, kind='ExchTrade', **extra):
    fields = {
        'accountId': 'U123', 'assetCategory': 'STK', 'subCategory': 'COMMON',
        'symbol': 'XYZ', 'description': 'XYZ AG', 'conid': '9',
        'isin': 'US0000000009', 'currency': 'EUR', 'fxRateToBase': '1',
        'multiplier': '1', 'tradeID': tid, 'transactionID': tid,
        'buySell': side, 'openCloseIndicator': code, 'dateTime': when,
        'tradeDate': when[:10], 'reportDate': when[:10],
        'quantity': quantity, 'tradePrice': '20', 'proceeds': -quantity * 20,
        'cost': cost, 'fifoPnlRealized': '0', 'ibCommission': '0',
        'notes': '', 'transactionType': kind,
        'levelOfDetail': 'CLOSED_LOT' if tag == 'Lot' else 'EXECUTION', **extra}
    return f'<{tag} ' + ' '.join(f'{k}="{v}"' for k, v in fields.items()) + '/>'


def _buy(quantity=100, cost=2000, **extra):
    return _row('Trade', '1', 'BUY', 'O', BOUGHT, quantity, cost, **extra)


def _sale(quantity, lot_cost, **extra):
    return (_row('Trade', '2', 'SELL', 'C', SOLD, -quantity, -lot_cost)
            + _row('Lot', '1', 'SELL', '', SOLD, quantity, lot_cost,
                   openDateTime=BOUGHT, **extra))


def _section(rows=''):
    return f'<CorporateActions>{rows}</CorporateActions>'


def _report(prior, current, actions='', prior_year=2024, section=_section):
    with tempfile.TemporaryDirectory() as tmp:
        paths = []
        for year, trades, other in ((prior_year, prior, ''),
                                    (2025, current, actions)):
            if not trades:
                continue
            paths.append(os.path.join(tmp, f'{year}.xml'))
            with open(paths[-1], 'w', encoding='utf-8') as file:
                file.write(make_xml(
                    body=f'<Trades>{trades}</Trades>{section(other)}',
                    from_date=f'{year}-01-01', to_date=f'{year}-12-31'))
        with contextlib.redirect_stdout(io.StringIO()):
            extract(paths, os.path.join(tmp, 'out'))
            return calculate_tax(os.path.join(tmp, 'out'))


def _reductions(*args, **kwargs):
    rows = _report(*args, **kwargs)['audit']['reduced_cost_bases']
    return [(row['symbol'], row['quantity'], row['reduction']) for row in rows]


def test_lower_basis_than_paid_is_reported():
    assert _reductions(_buy(), _sale(100, 1975)) == [('XYZ', 100.0, 25.0)]


def test_partial_sale_reports_its_share():
    assert _reductions(_buy(), _sale(40, 790)) == [('XYZ', 40.0, 10.0)]


def test_unchanged_higher_or_rounded_basis_is_silent():
    for cost in (2000, 2003, 1999.96):
        assert _reductions(_buy(), _sale(100, cost)) == []


def test_missing_purchase_is_silent():
    assert _reductions('', _sale(100, 1975)) == []


def test_assigned_shares_are_silent():
    """Dort mindert die Optionsprämie den Einstand, das rechnet das Tool heraus."""
    assert _reductions(_buy(kind='BookTrade', notes='A'), _sale(100, 1975)) == []


def test_other_contract_or_currency_is_silent():
    for field in ({'conid': '8'}, {'currency': 'USD'}):
        assert _reductions(_buy(), _sale(100, 1975, **field)) == []


def test_several_lots_of_one_sale_are_listed_separately():
    second = _buy(50, 1000).replace('"1"', '"3"').replace(
        'multiplier="3"', 'multiplier="1"').replace(
        'fxRateToBase="3"', 'fxRateToBase="1"')
    sale = (_row('Trade', '2', 'SELL', 'C', SOLD, -150, -2960)
            + ''.join(_row('Lot', tid, 'SELL', '', SOLD, quantity, cost,
                           openDateTime=BOUGHT)
                      for tid, quantity, cost in (('1', 100, 1975), ('3', 50, 985))))
    assert _reductions(_buy() + second, sale) == [
        ('XYZ', 100.0, 25.0), ('XYZ', 50.0, 15.0)]


def test_lot_without_cost_is_silent():
    assert _reductions(_buy(), _sale(100, 1975).replace('cost="1975"', 'cost=""')
                       ) == []


def test_gap_in_the_exports_is_silent():
    """Ein Split oder eine Abspaltung im fehlenden Jahr bliebe unbemerkt."""
    prior, sale = (text.replace('2024-10-02', '2022-10-04')
                   for text in (_buy(), _sale(100, 200)))
    assert _reductions(prior, sale, prior_year=2022) == []


def test_missing_corporate_actions_section_is_silent():
    assert _reductions(_buy(), _sale(100, 1975), section=str) == []


def _action(day, text, kind):
    return (f'<CorporateAction accountId="U123" assetCategory="STK" conid="77" '
            f'symbol="NEW" type="{kind}" dateTime="{day} 20:25:00" '
            f'reportDate="{day}" actionDescription="{text}" quantity="20" '
            'levelOfDetail="DETAIL"/>')


def test_dividend_rights_do_not_hide_the_reduction():
    rights = _action('2025-01-10',
                     'XYZ(US0000000009) DIVIDEND RIGHTS ISSUE 1 FOR 1', 'DI')
    assert _reductions(_buy(), _sale(100, 1975), rights) == [
        ('XYZ', 100.0, 25.0)]


def test_corporate_action_explains_the_basis():
    """Eine Abspaltung verteilt den Einstand; davor oder danach zählt nicht."""
    def action(day, text='XYZ(US0000000009) SPINOFF 1 FOR 5 (NEW, NEW AG, 1)'):
        return _action(day, text, 'SO')
    assert _reductions(_buy(), _sale(100, 1500), action('2025-01-10')) == []
    for other in (action('2025-03-10'),
                  action('2025-01-10', 'ABC(US0000000008) SPINOFF 1 FOR 5')):
        assert _reductions(_buy(), _sale(100, 1500), other) == [
            ('XYZ', 100.0, 500.0)]


def test_notice_names_symbol_and_amount():
    report = _report(_buy(), _sale(100, 1975))
    notice, = [n for n in ui_model.collect_notices(report)
               if n['id'] == 'reduced_cost_basis']
    assert notice['class'] == 'prueffall' and notice['count'] == 1
    assert 'XYZ' in notice['body'] and '25,00 EUR' in notice['body']
    assert 'doppelt' in notice['body']


def test_statement_names_the_reduction_at_the_sale():
    body = _buy().replace('2024-10-02', '2025-01-02') + _sale(100, 1975).replace(
        '2024-10-02', '2025-01-02')
    html = _export(f'<Trades>{body}</Trades>{_section()}').session_state['export_cache'][
        'tax_office']
    closing, note = re.search(
        r'<tr class="closing">(.*?)</tr><tr class="note[^"]*">(.*?)</tr>',
        html, re.S).groups()
    assert 'Verkauf' in closing
    assert ('IBKR hat den Einstand um 25,00 EUR gesenkt, vermutlich wegen '
            'einer Kapitalrückzahlung') in note
    unchanged = _export('<Trades>' + body.replace('1975', '2000')
                        + '</Trades>' + _section())
    assert 'Einstand um' not in unchanged.session_state['export_cache']['tax_office']
