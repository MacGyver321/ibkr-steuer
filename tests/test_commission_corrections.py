"""Nachträglich korrigierte Handelsgebühren (ADJ) zählen nicht zusätzlich.

Im Trade bleibt die alte ``ibCommission``, ``CLOSED_LOT`` und
``fifoPnlRealized`` enthalten die Korrektur aber schon. Beträge erfunden.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from test_asset_category_routing import _assert_close, _fund, _run, _trade  # noqa: E402

TEXT = 'Commission Computed After Trade Reported (XYZ)'


def test_correction_is_not_counted_on_top_of_the_result():
    report = _run([_trade('t1', 'OPT', 100.0, symbol='XYZ')],
                  funds=[{**_fund('f1', 'ADJ', 2.00, TEXT), 'tradeID': 't1'},
                         {**_fund('f2', 'ADJ', -1.50, TEXT), 'tradeID': 't1'}])
    _assert_close(report['zeile_19_netto_eur'], 100.0, 'Zeile 19')


if __name__ == '__main__':
    test_correction_is_not_counted_on_top_of_the_result()
