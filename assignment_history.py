"""Verlauf einer Andienung für das Overlay der Aufstellung.

Vom Verkauf der Option über die Lieferung bis zum Verkauf der Aktie, je Schritt
nachrechenbar. Reiner Nachweis aus den Zeilen des Berichts: Gehen die Schritte
nicht im ausgewiesenen Ergebnis auf, entfällt der Verlauf.
"""
from collections import defaultdict

import html_report as base
from calculate_tax_report import safe_float

YEARS_WITH_LINE_21 = range(2021, 2025)  # Formular nennt Stillhalterprämien
TOLERANCE = 0.02  # EUR; wie bei den Summen der Aufstellung
STOCK_COLUMNS = {'Topf1': 'Aktien § 20 Abs. 2 EStG',
                 'KAP-INV': 'Investmentfonds § 16 InvStG'}
PREMIUM_COLUMN = 'Sonstiges § 20 Abs. 1 Nr. 11 EStG'
STYLE = """
.history { margin:0 0 8px; min-width:1000px; font-size:12px; }
.history td, .history th { padding-left:6px; padding-right:6px; white-space:nowrap; }
.history th { white-space:normal; vertical-align:bottom; }
.history .total td { font-weight:700; }
.history caption { text-align:left; font-weight:700; font-size:14px; padding:0 6px 8px; }
"""


def histories(rows_by_topf, context, statement_name):
    """HTML-Verlauf je angedienter Option, Schlüssel ist deren ``transactionID``."""
    rows = [row for items in rows_by_topf.values() for row in items]
    assignments, corrections = defaultdict(list), defaultdict(list)
    for row in rows:
        closing = row.get('closingTransactionID')
        if closing and row.get('source') == 'stillhalter_korrektur':
            assignments[closing].append(row)
        elif closing and row.get('source') == 'tageskurs_korrektur':
            corrections[closing].append(row)
    trades = [row for row in rows if row.get('source') == 'trades'
              and row.get('assetCategory') == 'STK']
    result = {}
    for option_id, items in assignments.items():
        stock = items[0].get('counterpart')
        if not stock or not _is_unambiguous(stock, assignments):
            continue
        steps = _steps(items, stock, trades, corrections)
        if steps:
            result[option_id] = _table(
                steps, stock, statement_name(items[0]), context)
    return result


def _is_unambiguous(stock, assignments):
    """Mehrere gleiche Andienungen: nur, wenn alle dieselben Verkäufe haben."""
    return len({tuple(sorted(
        (sell['transactionID'], sell['quantity'])
        for item in assignments.get(option_id, []) for sell in item['openings']))
        for option_id in stock['candidates']}) == 1


def _amount(item, quantity, price, commission):
    """Zahlung in Handelswährung: Verkauf positiv, Kauf negativ."""
    sign = 1 if item['buySell'] == 'SELL' else -1
    return sign * quantity * price + commission


def _rate(item, currency):
    if currency == 'EUR':
        return 1.0
    return safe_float(item.get('used_rate') or item.get('fxRateToBase')) or None


def _step(kind, item, currency, quantity, commission, rate, multiplier=1):
    money = _amount(item, quantity * multiplier, item['tradePrice'], commission)
    return {'kind': kind, 'when': item.get('dateTime') or '', 'quantity': quantity,
            'multiplier': multiplier, 'price': item['tradePrice'],
            'commission': commission, 'money': money, 'rate': rate,
            'euro': None if rate is None else money * rate, 'currency': currency}


def _steps(items, stock, trades, corrections):
    """Schritte in zeitlicher Folge, None ohne vollständigen Beleg."""
    premiums = _premium_steps(items, stock)
    delivery = next((row for row in trades
                     if row.get('transactionID') == stock['transactionID']), None)
    if not premiums:
        return None
    if delivery:
        # Die Lieferung schließt einen Bestand.
        closed = _closing_steps(delivery, corrections)
        if not closed:
            return None
        closed[-1]['kind'] = 'delivery'
        steps = closed
    else:
        steps = _steps_after_delivery(stock, trades, corrections)
        if not steps:
            return None
    # Zur selben Sekunde steht der Verkauf hinter dem, was er schließt.
    return sorted(premiums + steps, key=lambda step: step['when'])


def _premium_steps(items, stock):
    currency = stock['currency']
    steps = []
    for item in items:
        for sell in item['openings']:
            rate = _rate({'fxRateToBase': sell.get('fxRateToBase')}, currency)
            if rate is None or item.get('currency') != currency:
                return []
            step = _step('premium', sell, currency, sell['quantity'],
                         sell['ibCommission'], rate, safe_float(sell['multiplier']))
            steps.append({**step, 'premium': step['euro']})
    shares = sum(step['quantity'] * step['multiplier'] for step in steps)
    booked = sum(safe_float(item['pnl_eur']) for item in items)
    if (abs(shares - stock['quantity']) > 1e-6
            or abs(sum(step['euro'] for step in steps) - booked) > TOLERANCE):
        return []
    return steps


def _closing_steps(row, corrections):
    """Käufe und Verkauf einer Schließung; [] , wenn ihr Ergebnis nicht aufgeht."""
    currency = row.get('currency')
    openings = row.get('openings') or []
    quantity = abs(safe_float(row.get('quantity')))
    changes = corrections.get(row.get('transactionID'), [])
    rate = next((change['correction_rates']['closing'][0] for change in changes
                 if 'closing' in (change.get('correction_rates') or {})),
                _rate(row, currency)) if currency != 'EUR' else 1.0
    if (rate is None or row.get('topf') not in STOCK_COLUMNS
            or abs(sum(item['quantity'] for item in openings) - quantity) > 1e-6
            or any(item['tradePrice'] is None or item['ibCommission'] is None
                   or _rate(item, currency) is None for item in openings)):
        return []
    steps = [{**_step('opening', item, currency, item['quantity'],
                      item['ibCommission'], _rate(item, currency)),
              'transactionID': item.get('transactionID'),
              'is_delivery': bool(item.get('counterpart'))} for item in openings]
    closing = _step('closing', row, currency, quantity,
                    base._commission(row) or 0.0, rate)
    total = sum(safe_float(item['pnl_eur']) for item in [row, *changes])
    if abs(sum(step['euro'] for step in [*steps, closing]) - total) > TOLERANCE:
        return []
    return [*steps, {**closing, 'stock': total, 'topf': row['topf']}]


def _has_complete_closings(stock, trades):
    """Ob jede spätere Schließung der Aktie ihre Eröffnungen vollständig nennt.

    Sonst könnte die Lieferung längst verkauft sein, ohne dass man es sieht.
    """
    return all(
        abs(sum(item['quantity'] for item in row.get('openings') or []
                if item.get('transactionID')) - abs(safe_float(row.get('quantity')))
            ) < 1e-6
        for row in trades
        if (row.get('symbol') == stock.get('symbol')
            # Nach einer Umbenennung bleibt oft nur die ISIN gleich.
            or (stock.get('isin') and row.get('isin') == stock['isin']))
        and row.get('openClose') != 'O' and (row.get('dateTime') or '') >= stock['dateTime'])


def _steps_after_delivery(stock, trades, corrections):
    """Die Lieferung eröffnet einen Bestand; dazu, was davon verkauft wurde."""
    if not _has_complete_closings(stock, trades):
        return []
    sales, rate = [], None
    for row in trades:
        if not any(item.get('transactionID') == stock['transactionID']
                   for item in row.get('openings') or []):
            continue
        steps = _closing_steps(row, corrections)
        if not steps:
            return []
        parts = [step for step in steps[:-1]
                 if step['transactionID'] == stock['transactionID']]
        if any(abs(part['price'] - stock['tradePrice']) > 1e-6 for part in parts):
            return []  # Nach einem Aktiensplit zählen beide Seiten verschieden.
        quantity, rate = sum(part['quantity'] for part in parts), parts[0]['rate']
        closing = steps[-1]
        sale = _step('closing', {**row, 'tradePrice': closing['price']},
                     closing['currency'], quantity,
                     closing['commission'] * quantity / closing['quantity'],
                     closing['rate'])
        sales.append({**sale, 'topf': closing['topf'], 'stock': sale['euro']
                      + sum(part['euro'] for part in parts),
                      # Das Formular trennt Gewinn und Verlust je Verkauf.
                      'form': closing['stock']})
    delivery = _step('delivery', stock, stock['currency'], stock['quantity'],
                     stock['commission_booked'] or 0.0,
                     1.0 if stock['currency'] == 'EUR' else rate)
    left = stock['quantity'] - sum(sale['quantity'] for sale in sales)
    if left < -1e-6:
        return []
    rest = [{'kind': 'rest', 'when': '9999', 'quantity': left}] if left > 1e-6 else []
    return [delivery, *sales, *rest]


def _label(step, stock, option):
    if step['kind'] == 'premium':
        return f'Option {option} verkauft'
    bought = (stock['buySell'] == 'BUY') == (step['kind'] == 'delivery')
    name = 'Anteile' if stock.get('subCategory') == 'ETF' else 'Aktien'
    if step['kind'] == 'delivery':
        return f"Andienung, {name} {'erhalten' if bought else 'geliefert'}"
    if step['kind'] == 'opening':
        # Eröffnet wurde gegen die Richtung der Lieferung.
        bought = stock['buySell'] == 'SELL'
        if step['is_delivery']:
            return (f"{name} durch frühere Andienung oder Ausübung "
                    f"{'erhalten' if bought else 'geliefert'}")
    return f"{name} {'gekauft' if bought else 'verkauft'}"


def _year(step):
    return int(str(step['when'])[:4] or 0)


def _cell(value, digits=2, keep=2):
    return f'<td class="num">{base._number(value, digits, keep=keep)}</td>'


def _money(value):
    return f'<td class="num">{base.rounded(value)}</td>' if value is not None else '<td></td>'


def _table(steps, stock, option, context):
    """Alle Schritte als Tabelle; die Steuerspalten füllt nur, was zählt."""
    year = int(context['tax_year'])
    # Ohne Zuflussprinzip zählt die Prämie im Jahr der Andienung.
    is_by_sale = 'zufluss' not in context['switched_off']
    topf = next((step['topf'] for step in steps if step.get('topf')),
                'KAP-INV' if stock.get('subCategory') == 'ETF' else 'Topf1')
    currency = stock['currency']
    head = ''.join(
        f'<th{css}>{base._text(name)}</th>' for name, css in (
            ('Datum', ''), ('Vorgang', ''), *((name, ' class="num"') for name in (
                'Stück', 'Multiplikator', 'Kurs', 'Gebühr', currency,
                'Wechselkurs', 'EUR', STOCK_COLUMNS[topf], PREMIUM_COLUMN))))
    rows = []
    for step in steps:
        if step['kind'] == 'rest':
            rows.append('<tr><td></td><td>Noch im Bestand (Stück bei Lieferung)</td>'
                        f"{_cell(step['quantity'], 4, 0)}{'<td></td>' * 8}</tr>")
            continue
        premium = _money(step.get('premium'))
        if 'premium' in step and is_by_sale and _year(step) != year:
            premium = premium.replace('">', f'">({_year(step)}) ', 1)
        rows.append(
            f"<tr><td>{base._date(step['when'])}</td>"
            f'<td>{base._text(_label(step, stock, option))}</td>'
            + _cell(step['quantity'], 4, 0) + _cell(step['multiplier'], 4, 0)
            + _cell(step['price'], 4) + _cell(step['commission'])
            + _money(step['money']) + _cell(step['rate'], 5, 5)
            + _money(step['euro']) + _money(step.get('stock')) + premium + '</tr>')
    is_complete = all(step['kind'] != 'rest' for step in steps)
    if is_complete:
        rows.append('<tr class="total"><td></td><td>Summe</td>' + '<td></td>' * 4
                    + _money(_sum(steps, 'money')) + '<td></td>'
                    + ''.join(_money(_sum(steps, key))
                              for key in ('euro', 'stock', 'premium')) + '</tr>')
    return (
        f'<table class="history"><caption>Verlauf der Andienung {base._text(option)}'
        f'</caption><thead><tr>{head}</tr></thead><tbody>{"".join(rows)}</tbody>'
        f'</table><p class="hint">{base._text(_form_note(steps, topf, year, is_by_sale))}</p>')


def _sum(steps, key):
    """Summe der gezeigten, also gerundeten Beträge, damit sie nachrechenbar ist."""
    return sum(round(step.get(key) or 0.0, 2) for step in steps)


def _form_note(steps, topf, year, is_by_sale):
    """In welche Zeilen die Beträge gehören, getrennt nach Steuerjahr."""
    sales = [step.get('form', step['stock']) for step in steps if 'stock' in step]
    premiums = [step for step in steps if 'premium' in step]
    parts = []
    if topf == 'Topf1':
        if any(value > 0 for value in sales):
            parts.append('Aktiengewinn in Zeile 19 und 20')
        if any(value < 0 for value in sales):
            parts.append('Aktienverlust in Zeile 19 und 23')
    own = [step for step in premiums if not is_by_sale or _year(step) == year]
    if own:
        parts.append('Prämie in Zeile 19 und 21' if year in YEARS_WITH_LINE_21
                     else 'Prämie in Zeile 19')
    notes = [f"Anlage KAP {year}: {', '.join(parts)}."] if parts else []
    if topf == 'KAP-INV' and sales:
        notes.append(f'Anlage KAP-INV {year}: Ergebnis der Anteile, '
                     'vor Teilfreistellung.')
    other = sorted({_year(step) for step in premiums} - {year}) if is_by_sale else []
    notes += [f'Die Prämie aus {number} gehört in die Steuererklärung {number}.'
              for number in other]
    return ' '.join(notes)
