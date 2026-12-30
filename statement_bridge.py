"""Überleitung vom Ergebnis im Kontoauszug zum Wert in der Anlage KAP.

Der Kontoauszug von Interactive Brokers nennt einen realisierten Gewinn, die
Steuererklärung einen anderen. Dieses Modul zerlegt den Unterschied je Konto in
benannte Posten. Es rechnet nichts neu, sondern liest nur die Werte, die
``calculate_tax`` und ``build_final_values`` schon ermittelt haben.
"""

from calculate_tax_report import safe_float

# Bis zu diesem Betrag ist ein Rest Rundung der angezeigten Cent-Beträge.
ROUNDING_LIMIT = 0.05
PERFORMANCE = 'Übersicht zur realisierten und unrealisierten Performance'

# Bezeichnungen der Posten, gemeinsam mit der Überleitung je Formularzeile.
FUNDS = 'Investmenterträge: stehen in der Anlage KAP-INV'
PRIVATE_SALES = ('Private Veräußerungsgeschäfte (Edelmetalle): stehen in der '
                 'Anlage SO')
PRIOR_PREMIUMS = 'Stillhalterprämien, Zufluss bereits im Vorjahr'
ASSIGNMENT = ('Stillhalterprämien bei Andienung: getrennt von der Aktie '
              'angesetzt (§ 20 Abs. 1 Nr. 11 EStG)')
TRANSFER = ('Stillhalterprämien bei Depotübertrag: beim abgebenden Konto '
            'angesetzt')
DAILY_RATE = ('Währungsumrechnung zum Zeitpunkt der Anschaffung und der '
              'Veräußerung (§ 20 Abs. 4 Satz 1 EStG)')
CURRENCY = ('Fremdwährungsgewinne und -verluste: abweichend vom Kontoauszug '
            'angesetzt')
PURCHASE_TAX = 'Anschaffungsnebenkosten: Transaktionssteuer beim Kauf'


def open_premiums_label(audit):
    """Posten der Prämien, deren Option im Steuerjahr nicht geschlossen wurde."""
    has_transfers = any(row.get('transferred_quantity')
                        for row in audit['zufluss_details'])
    return ('Stillhalterprämien aus noch offenen'
            + (' oder übertragenen' if has_transfers else '')
            + ' Optionen, Zufluss im Steuerjahr')


def statement_total(report):
    """Realisiertes Ergebnis laut IBKR, None ohne vollständige Sektion.

    Mehrere Teilexporte eines Jahres liefern mehrere Zeilen je Kategorie. Die
    Gesamtzeile trägt keine Kategorie; ohne sie zählt die Summe der übrigen.
    """
    rows = report.get('statement_summary') or []
    if not rows or any(row['realized'] is None for row in rows):
        return None
    totals = [row['realized'] for row in rows if not row['category']]
    return sum(totals or [row['realized'] for row in rows])


def _realized(report, condition):
    return sum(row['realized'] for row in report['statement_summary']
               if row['category'] and condition(row))


def _row_corrections(report, pools):
    """Korrekturen an den Geschäften der Anlage KAP, je Ursache in Euro.

    Aus den Zeilen statt aus den Summen des Audits: Nur die Zeile weiß, ob ihr
    Wertpapier in die Anlage KAP gehört. Fonds und Edelmetalle stehen mit ihrem
    ganzen Ergebnis schon in einem eigenen Posten.
    """
    totals = {'assignment': 0.0, 'transfer': 0.0, 'tax': 0.0}
    for row in report['trade_details']:
        if row.get('topf') not in pools:
            continue
        rate = safe_float(row.get('fxRateToBase'), 1.0)
        totals['assignment'] -= rate * safe_float(
            row.get('stillhalter_adjustment_raw'), 0.0)
        totals['transfer'] -= rate * safe_float(
            row.get('transfer_adjustment_raw'), 0.0)
        totals['tax'] += safe_float(row.get('transaction_tax_eur'), 0.0)
    return totals


def _daily_rate_adjustment(report, toggles, pools):
    if not toggles.get('tageskurs'):
        return 0.0
    return sum(report[key].get(pool, 0.0) for pool in pools
               for key in ('fx_corr_gain_adj', 'fx_corr_loss_adj'))


def build_bridge(report, final, toggles):
    """Posten der Überleitung für ein Konto.

    Parameter: Einzelreport des Kontos, seine Endwerte und die wirksamen
    Schalter. Rückgabe: ``None`` ohne Summe des Kontoauszugs oder bei einer
    anderen Basiswährung als Euro, sonst ``start``, ``steps`` (Bezeichnung,
    Betrag, Fundstelle im Kontoauszug), ``rest`` und ``end``. Die auf Cent
    gerundeten Posten samt ``rest`` ergeben genau ``end``.
    """
    start = statement_total(report)
    if start is None or report['base_currency'] != 'EUR':
        return None
    audit = report['audit']
    fund_isins = set(report['kap_inv']['etf_by_isin']
                     ) if toggles.get('invstg') else set()
    private_sale_isins = set(report['anlage_so'].get('by_isin') or ())
    pools = ['Topf1', 'Topf2'] + ([] if toggles.get('invstg') else ['KAP-INV'])
    corrections = _row_corrections(report, pools)
    prior_premiums = (final['zufluss_shift']
                      - max(audit['prior_zufluss_correction_eur'], 0))
    currency = final['fx_gain'] + final['fx_loss'] - _realized(
        report, lambda row: row['category'] == 'CASH')
    steps = [
        (FUNDS,
         -_realized(report, lambda row: row['isin'] in fund_isins),
         PERFORMANCE),
        (PRIVATE_SALES,
         -_realized(report, lambda row: row['isin'] in private_sale_isins),
         PERFORMANCE),
        ('Dividenden' + (', ohne Ausschüttungen der Fonds' if fund_isins else ''),
         final['dividends'], 'Dividenden'),
        ('Habenzinsen und Zinserträge', final['interest'], 'Zinsen'),
        (open_premiums_label(audit), audit['zufluss_premium_eur'], 'Offene Positionen'),
        (PRIOR_PREMIUMS, prior_premiums, 'Kontoauszug des Vorjahres'),
        (ASSIGNMENT,
         audit['stillhalter_premium_eur'] + corrections['assignment'],
         'Transaktionen, Code A'),
        (TRANSFER, corrections['transfer'], 'Transfers'),
        (DAILY_RATE, _daily_rate_adjustment(report, toggles, pools),
         'nicht enthalten'),
        (CURRENCY, currency,
         f'{PERFORMANCE}, Devisen'),
        (PURCHASE_TAX, corrections['tax'],
         'Transaktionsgebühren'),
    ]
    steps = [(label, round(amount, 2), source)
             for label, amount, source in steps if abs(amount) >= 0.005]
    end = round(final['topf_1'] + final['topf_2'], 2)
    start = round(start, 2)
    rest = round(end - start - sum(amount for _, amount, _ in steps), 2)
    return {'start': start, 'steps': steps, 'rest': rest, 'end': end}


def is_explained(bridge):
    """Ob der Rest nur aus gerundeten Cent-Beträgen besteht."""
    return abs(bridge['rest']) <= ROUNDING_LIMIT
