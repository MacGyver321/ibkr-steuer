"""Welcher Verkauf wurde angedient? IBKRs Closed Lot geht vor, sonst die Zeit."""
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
from test_delivery_counterpart import DELIVERED, _stock  # noqa: E402
from test_html_report import _option  # noqa: E402

FIRST, SECOND = '2025-03-03 10:00:00', '2025-03-04 10:00:00'
EARLY, BACK = '2025-03-10 10:00:00', '2025-03-12 10:00:00'


def _sale(tid, when, quantity, price):
    return _option('Trade', tid, 'SELL', 'O', when, -quantity, price, 0, 40)


def _close(tid, when, quantity, price, pnl, opened, notes=''):
    """Schließung samt Closed Lots; ``opened``: (Verkauf, Menge, Zeitpunkt)."""
    return _option('Trade', tid, 'BUY', 'C', when, quantity, price, pnl, 40,
                   notes=notes) + ''.join(
        _option('Lot', sale, 'BUY', '', when, -lot_quantity, 0, pnl, 40,
                openDateTime=sold)
        for sale, lot_quantity, sold in opened)


def _assigned(tid, when, quantity, opened):
    return _close(tid, when, quantity, 0, 0, opened, notes='A') + _stock(
        'Trade', 'S' + tid, 'BUY', 'O', when, quantity * 100, 40, 0, notes='A')


def _without_lots(body):
    return re.sub(r'<Lot [^>]*/>', '', body)


def _report(transfers='', **years):
    """Ergebnis des letzten Jahres, frühere Jahre als eigene XML-Dateien."""
    with tempfile.TemporaryDirectory() as tmp:
        paths = []
        for name, body in years.items():
            year = name[1:]
            paths.append(os.path.join(tmp, f'{year}.xml'))
            with open(paths[-1], 'w', encoding='utf-8') as file:
                file.write(make_xml(body=f'<Trades>{body}</Trades>{transfers}',
                                    from_date=f'{year}-01-01',
                                    to_date=f'{year}-12-31'))
        with contextlib.redirect_stdout(io.StringIO()):
            extract(paths, os.path.join(tmp, 'out'))
            return calculate_tax(os.path.join(tmp, 'out'))


def _premiums(report):
    return [(item['quantity'], round(item['premium_eur'], 2), item['orig_sell_year'])
            for item in report['audit']['stillhalter_details']]


def _form(report):
    toggles = ui_model.effective_toggles(
        ui_model.default_toggles(), ui_model.toggle_availability(report))
    return ui_model.build_final_values(report, toggles)


def _line_19(report):
    return round(_form(report)['zeile_19'], 2)


def _assigned_before_buyback():
    return (_sale('1', FIRST, 1, 2.5) + _sale('2', SECOND, 1, 5)
            + _assigned('3', EARLY, 1, [('1', 1, FIRST)])
            + _close('4', BACK, 1, 1, 398, [('2', 1, SECOND)]))


def test_assignment_before_a_buyback_takes_the_named_sale():
    report = _report(y2025=_assigned_before_buyback())
    assert _premiums(report) == [(1, 249.0, 2025)]
    assert _line_19(report) == 249 + 398


def test_without_closed_lots_the_order_of_time_decides():
    report = _report(y2025=_without_lots(_assigned_before_buyback()))
    assert _premiums(report) == [(1, 249.0, 2025)]
    assert _line_19(report) == 249 + 398


def test_expiry_of_the_other_contract_in_the_same_second():
    for assignment_first in (True, False):
        parts = [_assigned('3', DELIVERED, 1, [('1', 1, FIRST)]),
                 _close('4', DELIVERED, 1, 0, 499, [('2', 1, SECOND)], notes='Ep')]
        body = _sale('1', FIRST, 1, 2.5) + _sale('2', SECOND, 1, 5) + ''.join(
            parts if assignment_first else parts[::-1])
        report = _report(y2025=body)
        assert _premiums(report) == [(1, 249.0, 2025)], assignment_first
        assert _line_19(report) == 249 + 499, assignment_first


def test_expiry_and_assignment_of_prior_sales_take_each_premium_out_once():
    """Beide Prämien gehören ins Vorjahr, gleich in welcher Folge IBKR bucht."""
    sold = '2024-12-02 10:00:00', '2024-12-03 10:00:00'
    sales = _sale('1', sold[0], 1, 2.5) + _sale('2', sold[1], 1, 5)
    for assigned, expired, pnl in (('1', '2', 499), ('2', '1', 249)):
        parts = [_assigned('3', DELIVERED, 1, [(assigned, 1, sold[int(assigned) - 1])]),
                 _close('4', DELIVERED, 1, 0, pnl,
                        [(expired, 1, sold[int(expired) - 1])], notes='Ep')]
        for body in (parts, parts[::-1]):
            report = _report(y2024=sales, y2025=''.join(body))
            assert [item[1] for item in _premiums(report)] == [748 - pnl]
            assert round(report['audit']['prior_zufluss_correction_eur'], 2) == pnl
            assert _line_19(report) == 0


def test_part_of_a_sale_is_assigned():
    body = (_sale('1', FIRST, 2, 2.5) + _sale('2', SECOND, 1, 5)
            + _assigned('3', EARLY, 1, [('1', 1, FIRST)])
            + _close('4', BACK, 2, 1, 547.5, [('1', 1, FIRST), ('2', 1, SECOND)]))
    for exported in (body, _without_lots(body)):
        report = _report(y2025=exported)
        assert _premiums(report) == [(1, 249.5, 2025)]
        assert _line_19(report) == 249.5 + 547.5


def test_assignment_across_two_sales_takes_the_named_quantities():
    body = (_sale('1', FIRST, 2, 2.5) + _sale('2', SECOND, 3, 5)
            + _assigned('3', EARLY, 3, [('1', 2, FIRST), ('2', 1, SECOND)])
            + _close('4', BACK, 2, 1, 798.33, [('2', 2, SECOND)]))
    report = _report(y2025=body)
    assert _premiums(report) == [(3, round(499 + 499 + 2 / 3, 2), 2025)]


def test_closed_lot_wins_over_the_order_of_time():
    """Andere Lot-Methode bei IBKR: angedient wurde der jüngere Verkauf."""
    body = (_sale('1', FIRST, 1, 2.5) + _sale('2', SECOND, 1, 5)
            + _assigned('3', EARLY, 1, [('2', 1, SECOND)]))
    report = _report(y2025=body)
    assert _premiums(report) == [(1, 499.0, 2025)]
    # Offen bleibt der andere Verkauf: beide Prämien zählen genau einmal.
    assert round(report['audit']['zufluss_premium_eur'], 2) == 249
    assert _line_19(report) == 748


def test_buyback_without_lots_leaves_the_named_sale_to_the_assignment():
    """Der Vorjahresexport hat keine Lots, das Steuerjahr nennt den Verkauf."""
    prior = (_sale('1', '2024-03-03 10:00:00', 1, 2.5)
             + _sale('2', '2024-03-04 10:00:00', 1, 5)
             + _option('Trade', '4', 'BUY', 'C', '2024-04-03 10:00:00', 1, 1, 398, 40))
    report = _report(y2024=prior, y2025=_assigned(
        '3', EARLY, 1, [('1', 1, '2024-03-03 10:00:00')]))
    assert _premiums(report) == [(1, 249.0, 2024)]


def test_sale_and_assignment_year_count_each_premium_once():
    sales = (_sale('1', '2024-12-02 10:00:00', 1, 2.5)
             + _sale('2', '2024-12-03 10:00:00', 1, 5))
    closes = (_assigned('3', EARLY, 1, [('1', 1, '2024-12-02 10:00:00')])
              + _close('4', BACK, 1, 1, 398, [('2', 1, '2024-12-03 10:00:00')]))
    assert _line_19(_report(y2024=sales)) == 748
    for exported in (closes, _without_lots(closes)):
        report = _report(y2024=sales, y2025=exported)
        assert _premiums(report) == [(1, 249.0, 2024)]
        # Im Steuerjahr zählt nur der Rückkaufpreis samt Gebühr.
        assert round(report['audit']['prior_zufluss_correction_eur'], 2) == 499
        assert _line_19(report) == -101


def test_sales_left_open_at_year_end_are_not_the_assigned_ones():
    """Januar 2 zu 1, März 2 zu 3, im April 2 angedient, 2 bleiben offen."""
    january, march = '2025-01-10 10:00:00', '2025-03-10 10:00:00'
    body = (_sale('1', january, 2, 1) + _sale('2', march, 2, 3)
            + _assigned('3', '2025-04-10 16:20:00', 2, [('1', 2, january)])
            ).replace('ibCommission="-1"', 'ibCommission="0"')
    for exported in (body, _without_lots(body)):
        report = _report(y2025=exported)
        assert _premiums(report) == [(2, 200.0, 2025)]
        assert round(report['audit']['zufluss_premium_eur'], 2) == 600
        assert _line_19(report) == 800


def test_sale_moved_to_another_account_is_not_assigned_here():
    """Der erste Short geht vor der Andienung ins andere Konto."""
    moved = '2025-03-06 09:00:00'
    fields = re.search(r'assetCategory=.*?(?= tradeID)', _sale(
        '1', FIRST, 1, 2.5))[0]
    common = (f'accountId="U123" account="U999" {fields} direction="OUT" '
              f'type="INTERNAL" dateTime="{moved}" date="{moved[:10]}" '
              f'reportDate="{moved[:10]}"')
    transfers = (
        f'<Transfers><Transfer {common} levelOfDetail="TRANSFER" '
        'transactionID="T" quantity="1" cost="-249"/>'
        f'<TransferLot {common} levelOfDetail="LOT" quantity="-1" cost="-249" '
        f'openDateTime="{FIRST}"/></Transfers>')
    body = (_sale('1', FIRST, 1, 2.5) + _sale('2', SECOND, 1, 5)
            + _assigned('3', EARLY, 1, [('2', 1, SECOND)]))
    for exported in (body, _without_lots(body)):
        report = _report(transfers, y2025=exported)
        assert _premiums(report) == [(1, 499.0, 2025)]
        assert _line_19(report) == 748


def test_stock_of_a_prior_assignment_loses_the_premium_of_its_own_sale():
    """Aktienverkauf im Folgejahr: 4500 − 4000, nicht mit fremder Prämie."""
    prior = _assigned_before_buyback().replace('2025-', '2024-')
    delivered, sold = EARLY.replace('2025', '2024'), '2025-04-01 10:00:00'
    sale = _stock('Trade', '7', 'SELL', 'C', sold, -100, 45, 749) + _stock(
        'Lot', 'S3', 'SELL', '', sold, 100, 37.51, 749,
        extra=f'openDateTime="{delivered}" ')
    for exported in (prior, _without_lots(prior)):
        report = _report(y2024=exported, y2025=sale)
        assert round(report['audit']['cross_year_put_total'], 2) == 249
        assert round(_form(report)['topf_1'], 2) == 500


def test_sale_missing_in_the_export_falls_back_to_the_loaded_one():
    """Nennt das Lot eines Vorjahres einen nicht geladenen Verkauf."""
    prior = (_sale('2', '2024-03-04 10:00:00', 1, 5)
             + _assigned('3', '2024-03-10 10:00:00', 1,
                         [('1', 1, '2023-12-04 10:00:00')]))
    sold = '2025-04-01 10:00:00'
    report = _report(y2024=prior, y2025=_stock(
        'Trade', '7', 'SELL', 'C', sold, -100, 45, 999) + _stock(
        'Lot', 'S3', 'SELL', '', sold, 100, 35.01, 999,
        extra='openDateTime="2024-03-10 10:00:00" '))
    assert round(report['audit']['cross_year_put_total'], 2) == 499
