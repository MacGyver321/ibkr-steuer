"""Überleitung vom Kontoauszug zu jeder Formularzeile, als eigene Seite.

``statement_bridge`` führt zum Saldo der Anlage KAP. Dieses Modul zeigt
denselben Weg für die einzelnen Zeilen: Gewinne und Verluste laut Kontoauszug,
dann jede Änderung durch das deutsche Steuerrecht. Es rechnet nichts neu,
sondern liest die Ergebnisse von ``calculate_tax`` und ``build_final_values``.
"""

import statement_bridge
import tax_office_report as office
from calculate_tax_report import derivative_kind, safe_float
from html_report import LINE_TITLES, _amount, _text

CATEGORY_LABELS = {
    'STK': 'Aktien', 'OPT': 'Aktien- und Indexoptionen',
    'FOP': 'Optionen auf Futures', 'FSFOP': 'Optionen auf Futures',
    'FUT': 'Futures', 'CFD': 'CFDs', 'BILL': 'T-Bills', 'BOND': 'Anleihen',
    'WAR': 'Optionsscheine', 'CASH': 'Devisen',
}
DERIVATIVES = ('OPT', 'FOP', 'FSFOP', 'FUT', 'CFD')


def _gain(value):
    return max(value, 0.0)


def _loss(value):
    """Verlust als positiver Betrag, wie ihn das Formular verlangt."""
    return max(-value, 0.0)


def _net(value):
    return value


def _stages(row):
    """Ergebnis einer Schließung laut IBKR und nach jeder Korrektur, in Euro."""
    rate = safe_float(row.get('fxRateToBase'), 1.0)
    after_tax = safe_float(row.get('pnl_eur'), 0.0)
    after_transfer = after_tax - safe_float(row.get('transaction_tax_eur'), 0.0)
    after_assignment = after_transfer + rate * safe_float(
        row.get('transfer_adjustment_raw'), 0.0)
    booked = after_assignment + rate * safe_float(
        row.get('stillhalter_adjustment_raw'), 0.0)
    return booked, after_assignment, after_transfer, after_tax


def _corrections(rows, side):
    """Wirkung jeder Korrektur auf eine Seite (Gewinn, Verlust oder Saldo).

    Je Zeile gerechnet: Eine Korrektur kann aus einem Gewinn einen Verlust
    machen und verschiebt dann beide Seiten.
    """
    stages = [[side(value) for value in _stages(row)] for row in rows]
    return [(label, sum(row[number + 1] - row[number] for row in stages))
            for number, label in enumerate((
                statement_bridge.ASSIGNMENT, statement_bridge.TRANSFER,
                statement_bridge.PURCHASE_TAX))]


def _booked(rows, side):
    return sum(side(_stages(row)[0]) for row in rows)


def _stock_rows(report):
    return [row for row in report['trade_details']
            if row.get('assetCategory') == 'STK'
            and row.get('source') in ('trades', 'pnl_summary')]


def _booked_stocks(report, pool, side):
    """Ergebnis der Papiere eines Topfs, die im Kontoauszug Aktien heißen.

    Papiere ohne Geschäft im Export stehen nur mit ihrem Saldo in den Zeilen;
    Gewinn und Verlust nennt dann allein die Übersicht.
    """
    rows = [row for row in _stock_rows(report) if row['topf'] == pool]
    isins = {row['isin'] for row in rows if row['source'] == 'pnl_summary'}
    return (_booked([row for row in rows if row['source'] == 'trades'], side)
            + sum(side(value) for row in report['statement_summary']
                  if row['category'] == 'STK' and row['isin'] in isins
                  for value in (row['gain'], row['loss'])))


def _statement_rows(report, side, is_included, word):
    """Startzeilen: Beträge je Kategorie, wie sie im Kontoauszug stehen."""
    totals = {}
    for row in report['statement_summary']:
        if row['category'] and is_included(row['category']):
            amount = {_gain: row['gain'], _loss: -row['loss'],
                      _net: row['gain'] + row['loss']}[side]
            label = CATEGORY_LABELS.get(row['category'], row['category'])
            totals[label] = totals.get(label, 0.0) + amount
    return [(f'{label}: {word} laut Kontoauszug', amount)
            for label, amount in totals.items()]


def _stock_line(report, toggles, side, adjustment, word):
    """Zeile 20 oder 23."""
    pools = ['Topf1'] + ([] if toggles.get('invstg') else ['KAP-INV'])
    elsewhere = {
        'KAP-INV': statement_bridge.FUNDS,
        'Anlage SO': statement_bridge.PRIVATE_SALES,
        'Topf2': 'Zertifikate und Personengesellschaften: zählen nicht als Aktien',
    }
    steps = [(label, -_booked_stocks(report, pool, side))
             for pool, label in elsewhere.items() if pool not in pools]
    steps += _corrections(
        [row for row in _stock_rows(report) if row['topf'] in pools], side)
    if toggles.get('tageskurs'):
        sign = -1 if side is _loss else 1
        steps.append((statement_bridge.DAILY_RATE, sign * sum(
            report[adjustment].get(pool, 0.0) for pool in pools)))
    return _statement_rows(report, side, lambda name: name == 'STK', word), steps


def _derivative_rows(report, *kinds):
    return [row for row in report['trade_details']
            if row.get('topf') == 'Topf2' and row['source'] == 'trades'
            and row['assetCategory'] in DERIVATIVES
            and derivative_kind(row) in kinds]


def _split_adjustment(report, toggles, *keys):
    if not toggles.get('tageskurs'):
        return 0.0
    return sum(report['derivative_split'][f'{key}_adj'] for key in keys)


def _line_21(report, final, toggles):
    """Stillhaltergeschäfte und Gewinne aus Termingeschäften bis 2024."""
    audit = report['audit']
    proven = _derivative_rows(report, 'stillhalter', 'termin')
    (_, assignment), *others = _corrections(proven, _net)
    steps = [
        ('Verluste aus Termingeschäften: stehen in Zeile 24',
         -final['termin_loss']),
        ('Optionen ohne belegte Seite: hier nicht enthalten',
         -_booked(_derivative_rows(report, 'offen'), _net)),
        (statement_bridge.open_premiums_label(audit), audit['zufluss_premium_eur']),
        (statement_bridge.PRIOR_PREMIUMS,
         final['zufluss_shift'] - max(audit['prior_zufluss_correction_eur'], 0)),
        (statement_bridge.ASSIGNMENT,
         audit['stillhalter_premium_eur'] + assignment),
        *others,
        (statement_bridge.DAILY_RATE, _split_adjustment(
            report, toggles, 'stillhalter_gain', 'stillhalter_loss',
            'termin_gain', 'termin_loss')),
    ]
    return _statement_rows(
        report, _net, DERIVATIVES.__contains__, 'Ergebnis'), steps


def _line_22(report, final, toggles):
    """Verluste ohne Aktien; bis 2024 ohne die Verluste der Zeile 24."""
    rows = [row for row in report['trade_details']
            if row.get('topf') == 'Topf2' and row['source'] == 'trades']
    booked_currency = -sum(row['loss'] for row in report['statement_summary']
                           if row['category'] == 'CASH')
    steps = [
        ('Zertifikate und Personengesellschaften: im Kontoauszug unter Aktien',
         _booked_stocks(report, 'Topf2', _loss)),
        ('Verluste aus Termingeschäften: stehen in Zeile 24',
         final['termin_loss'] if final['form_until_2024'] else 0.0),
        (statement_bridge.CURRENCY,
         -final['fx_loss'] - booked_currency),
        *_corrections(rows, _loss),
        (statement_bridge.DAILY_RATE, -report['fx_corr_loss_adj'].get('Topf2', 0.0)
         if toggles.get('tageskurs') else 0.0),
    ]
    return _statement_rows(
        report, _loss, lambda name: name != 'STK', 'Verluste'), steps


def _line_24(report, final, toggles):
    """Verluste aus Termingeschäften bis 2024."""
    steps = [
        ('Verluste aus Stillhaltergeschäften: stehen in den Zeilen 21 und 22',
         -_booked(_derivative_rows(report, 'stillhalter'), _loss)),
        ('Optionen ohne belegte Seite: stehen in Zeile 22',
         -_booked(_derivative_rows(report, 'offen'), _loss)),
        *_corrections(_derivative_rows(report, 'termin'), _loss),
        (statement_bridge.DAILY_RATE,
         -_split_adjustment(report, toggles, 'termin_loss')),
    ]
    return _statement_rows(
        report, _loss, DERIVATIVES.__contains__, 'Verluste'), steps


def _line_19(report, final, toggles):
    bridge = statement_bridge.build_bridge(report, final, toggles)
    return ([('Realisierter Gewinn oder Verlust laut Kontoauszug, '
              'alle Vermögenswerte', bridge['start'])],
            [(label, amount) for label, amount, _ in bridge['steps']]
            + [('Verluste aus Termingeschäften: stehen in Zeile 24',
                -final['termin_loss'] if final['form_until_2024'] else 0.0)])


def form_values(final):
    """Zeilen des Formulars, das für das Steuerjahr gilt."""
    values = {f'{line}': final[f'zeile_{line}'] for line in (19, 20, 22, 23)}
    for key, value in (final['form_until_2024'] or {}).items():
        values[key.removeprefix('zeile_')] = value
    return {line: round(values[line], 2) for line in sorted(values)}


def build_line_bridges(report, final, toggles):
    """Überleitung je Formularzeile für ein Konto.

    Parameter wie bei ``statement_bridge.build_bridge``. Rückgabe: ``None``,
    wenn der Export die Gewinne und Verluste des Kontoauszugs nicht enthält,
    sonst je Zeile ``start`` und ``steps`` (Bezeichnung, Betrag), ``rest`` und
    ``end``. Die auf Cent gerundeten Posten samt ``rest`` ergeben ``end``.
    """
    if (statement_bridge.statement_total(report) is None
            or report['base_currency'] != 'EUR'
            or any(row['category'] and None in (row['gain'], row['loss'])
                   for row in report['statement_summary'])):
        return None
    parts = {
        '19': _line_19(report, final, toggles),
        '20': _stock_line(report, toggles, _gain, 'fx_corr_gain_adj', 'Gewinne'),
        '21': _line_21(report, final, toggles),
        '22': _line_22(report, final, toggles),
        '23': _stock_line(report, toggles, _loss, 'fx_corr_loss_adj', 'Verluste'),
        '24': _line_24(report, final, toggles),
    }
    bridges = {}
    for line, end in form_values(final).items():
        start, steps = ([(label, round(amount, 2)) for label, amount in items
                         if abs(amount) >= 0.005] for items in parts[line])
        rest = round(end - sum(amount for _, amount in start + steps), 2)
        bridges[line] = {'start': start, 'steps': steps, 'rest': rest, 'end': end}
    return bridges


def unexplained(statements):
    """(Konto, [(Zeile, Betrag)]) je Konto mit nicht ganz erklärten Zeilen."""
    found = []
    for item in statements:
        bridges = build_line_bridges(item['report'], item['final'], item['toggles'])
        lines = [(line, bridge['rest']) for line, bridge in (bridges or {}).items()
                 if not statement_bridge.is_explained(bridge)]
        if lines:
            found.append((item['account_id'], lines))
    return found


def _table(line, bridge, is_share):
    """Tabelle eines Kontos für eine Zeile."""
    steps = list(bridge['steps'])
    if bridge['rest']:
        steps.append(('Rundung' if statement_bridge.is_explained(bridge)
                      else 'Übrige Unterschiede', bridge['rest']))
    return (
        '<table class="bridge whole">' + office._head((('Posten', False), ('EUR', True)))
        + '<tbody>' + ''.join(
            f'<tr><td>{_text(label)}</td>{_amount(amount)}</tr>'
            for label, amount in bridge['start'] + steps)
        + f'<tr class="total"><td>Anlage KAP, Zeile {line}'
        + (', Anteil dieses Kontos' if is_share else '')
        + f"</td>{_amount(bridge['end'])}</tr></tbody></table>")


def _section(line, total, accounts):
    """Bereich einer Zeile; zugeklappt steht ihr Betrag daneben."""
    is_share = len(accounts) > 1
    body = f'<h2 id="zeile-{line}">Zeile {line}: {LINE_TITLES[line]}</h2>'
    body += office._sum(total)
    for name, end, bridge in accounts:
        if is_share and not bridge and not end:
            continue
        body += f'<h3>Konto {_text(name)}</h3>' + (
            _table(line, bridge, is_share) if bridge else
            '<p>Der Flex-Export dieses Kontos enthält die Gewinne und Verluste '
            'des Kontoauszugs nicht, eine Überleitung ist deshalb nicht '
            'möglich.</p>')
    if is_share:
        body += (
            '<h3>Alle Konten zusammen</h3><table class="bridge"><tbody>' + ''.join(
                f'<tr><td>Konto {_text(name)}</td>{_amount(end)}</tr>'
                for name, end, _ in accounts)
            + f'<tr class="total"><td>Anlage KAP, Zeile {line}</td>'
              f'{_amount(total)}</tr></tbody></table>')
    return body


def build_line_report(context):
    """Die Seite als HTML-Text, '' wenn kein Konto eine Überleitung hat."""
    accounts = [
        (item['account_id'], form_values(item['final']), build_line_bridges(
            item['report'], item['final'], item['toggles']))
        for item in context['statements']]
    if not any(bridges for _, _, bridges in accounts):
        return ''
    body, navigation = '', []
    for line, total in form_values(context['final']).items():
        parts = [(name, ends[line], bridges[line] if bridges else None)
                 for name, ends, bridges in accounts]
        # Leer heißt: kein Betrag im Formular und nichts im Kontoauszug.
        if not any(end or (bridge and (bridge['start'] or bridge['steps']))
                   for _, end, bridge in parts):
            continue
        navigation.append((f'zeile-{line}', f'Zeile {line}'))
        body += _section(line, total, parts)
    reviews = [notice['title'] for notice in context['notices']
               if notice['class'] == 'prueffall']
    text = (
        '<p>Jede Tabelle beginnt mit den Beträgen aus der '
        f'„{statement_bridge.PERFORMANCE}“ des Kontoauszugs und führt Posten '
        'für Posten zur Zeile im Formular. Kurz- und langfristige Gewinne '
        'oder Verluste sind zusammengezählt. Verluste stehen in den Zeilen '
        '22, 23 und 24 wie im Formular ohne Minuszeichen.</p>')
    if reviews:
        text += ('<p><strong>Offene Prüffälle, Beträge können sich noch ändern:'
                 '</strong></p><ul>'
                 + ''.join(f'<li>{_text(title)}</li>' for title in reviews) + '</ul>')
    return office.page(
        f"Überleitung je Formularzeile {context['tax_year']}",
        'Interactive Brokers · Anlage zur Aufstellung der Kapitalerträge'
        f" · erstellt am {context['created_at']}", navigation, text + body,
        context['period'] or context['final']['fx_incomplete'])
