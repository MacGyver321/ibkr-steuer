"""Fremdwährungsbewegungen für das Finanzamt, als eigene Seite.

Belegt das Währungsergebnis der Aufstellung mit den Buchungen, die Interactive
Brokers dafür ausweist. Eigene Seite, weil sie lang ist und nur auf Nachfrage
gebraucht wird.
"""

import re
from collections import defaultdict

import tax_office_report as office
from html_report import _amount, _plain, _rate, _text, fmt_de

CONTRACT = re.compile(r'(\S+)\s+(\d{6})([CP])(\d{8})')
# Kürzel der Kontobuchung zu dem, was IBKR nur „Net cash activity“ nennt
CASH_ACTIVITIES = {
    'DINT': 'Zinsen und Leihgebühren', 'CINT': 'Habenzinsen',
    'DEP': 'Einzahlung', 'WITH': 'Auszahlung'}
OTHER_ACTIVITIES = {
    'Net cash activity': 'Zinsen, Ein- oder Auszahlung',
    'Exercise': 'Ausübung mit Barausgleich', 'CommissAdj#': 'Gebührenkorrektur'}
ROUNDING = 0.005


def _counts(row, includes_debt):
    return includes_debt or not row['debt_repayment']


def _description(row):
    """Buchungstext auf Deutsch; Unbekanntes bleibt, wie IBKR es schreibt."""
    text = ' '.join(row['description'].split())
    if text == 'Net cash activity' and row.get('activity') in CASH_ACTIVITIES:
        return CASH_ACTIVITIES[row['activity']]
    trade = re.fullmatch(r'[A-Z]+: (-?)([\d.]+) (.+)', text)
    if not trade:
        return OTHER_ACTIVITIES.get(text, text)
    sign, count, symbol = trade.groups()
    contract = CONTRACT.fullmatch(symbol)
    if contract:
        root, expiry, kind, strike = contract.groups()
        symbol = office.statement_name({
            'symbol': root, 'expiry': f'20{expiry}', 'putCall': kind,
            'strike': int(strike) / 1000}) or symbol
    return f"{'Verkauf' if sign else 'Kauf'} {count} {symbol}"


def _currency_section(anchor, title, currency, rows, includes_debt, balance):
    """Abschnitt zum Klappen; zugeklappt steht das Ergebnis daneben."""
    booked = [row['realized'] for row in rows if _counts(row, includes_debt)]
    return (f'<h2 id="{anchor}">{_text(title)}</h2>{office._sum(sum(booked))}'
            '<div class="scroll">'
            f'{_currency_table(currency, rows, booked, includes_debt, balance)}</div>')


def _columns(currency, with_balance):
    return (
        ('Datum, Zeit', False), ('Buchung', False), ('Code', False),
        (f'Betrag {currency}', True),
        *(((f'Saldo {currency}', True),) if with_balance else ()),
        ('Wechselkurs', True), ('Betrag EUR', True),
        ('Wert bei Entstehung EUR', True), ('Ergebnis EUR', True))


def _booking_line(row, currency, saldo, includes_debt):
    """Eine Buchung. ``saldo`` None: Anfangsbestand unbekannt, Spalte fehlt.

    IBKR führt den Tageswert bei Abflüssen als Erlös und bei Zuflüssen als
    Kosten; der jeweils andere Wert ist der bei Entstehung des Bestands.
    """
    quantity = row['quantity']
    current, origin = (row['proceeds'], row['cost']) if quantity < 0 else (
        row['cost'], row['proceeds'])
    current, origin = abs(current), abs(origin)
    rate = current / abs(quantity) if quantity else 0
    closes = 'C' in row['code'].split(';') or bool(row['realized'])
    note = '' if _counts(row, includes_debt) else ' (Tilgung, nicht angesetzt)'
    return (
        f"<tr><td style=\"white-space:nowrap\">{office._moment(row['dateTime'])}</td>"
        f"<td>{_text(_description(row) + note)}</td><td>{_text(row['code'])}</td>"
        + _amount(quantity) + ('' if saldo is None else _amount(saldo))
        + _plain(_rate(rate, {'currency': currency}))
        + _amount(-current if quantity < 0 else current)
        + (_plain(fmt_de(origin)) + _amount(row['realized']) if closes
           else '<td></td><td></td>') + '</tr>')


def _balance_line(label, amount, saldo):
    """Zeile ohne Buchung: Anfangsbestand, Lücke oder Endbestand."""
    return (f'<tr><td></td><td>{_text(label)}</td><td></td>'
            + ('<td></td>' if amount is None else _amount(amount))
            + _amount(saldo) + '<td></td>' * 4 + '</tr>')


def _currency_table(currency, rows, booked, includes_debt, balance):
    """``balance``: Anfangs- und Endbestand laut Kontoauszug oder None."""
    saldo = balance['opening'] if balance else None
    lines = _balance_line('Anfangsbestand', None, saldo) if balance else ''
    for row in sorted(rows, key=lambda item: item['dateTime']):
        if balance:
            saldo += row['quantity']
        lines += _booking_line(row, currency, saldo, includes_debt)
    if balance and balance['closing'] is not None:
        gap = balance['closing'] - saldo
        if abs(gap) >= ROUNDING:
            lines += _balance_line(
                'In den Devisenbuchungen von Interactive Brokers nicht enthalten',
                gap, balance['closing'])
        lines += _balance_line(
            'Endbestand laut Kontoauszug', None, balance['closing'])
    totals = (('Gewinne', sum(value for value in booked if value > 0)),
              ('Verluste', sum(value for value in booked if value < 0)),
              (f'Ergebnis {currency}', sum(booked)))
    columns = _columns(currency, bool(balance))
    return (
        f'<table class="long">{office._head(columns)}<tbody>{lines}</tbody>'
        '<tbody>'
        + ''.join(f'<tr class="total"><td colspan="{len(columns) - 1}">'
                  f'{_text(label)}</td>{_amount(value)}</tr>'
                  for label, value in totals)
        + '</tbody></table>')


def build_currency_report(context):
    """Die Seite als HTML-Text, '' ohne Währungsbuchungen von IBKR."""
    includes_debt = 'fx_margin' in context['switched_off']
    body, navigation = '', []
    for number, item in enumerate(context['statements']):
        groups = defaultdict(list)
        for row in item['report'].get('currency_bookings') or []:
            groups[row['currency']].append(row)
        for currency, rows in sorted(groups.items()):
            anchor = f'w{number}-{len(navigation)}'
            title = f"Konto {item['account_id']}, {currency}"
            navigation.append((anchor, title))
            body += _currency_section(
                anchor, title, currency, rows, includes_debt,
                (item['report'].get('currency_balances') or {}).get(currency))
    if not body:
        return ''
    text = (
        '<p>Jede Zahlung in Fremdwährung ist zugleich ein Kauf oder Verkauf '
        'dieser Währung. Code O eröffnet einen Bestand, Code C schließt ihn. '
        'Interactive Brokers stellt dafür die ältesten Beträge gegenüber (FIFO).</p>'
        '<p>„Betrag EUR“ ist der Wert am Tag der Buchung. „Wert bei Entstehung“ '
        'ist der frühere Wert derselben Beträge, als sie zuflossen oder als das '
        'Minus entstand. Der Unterschied ist das Ergebnis. Die Summe steht im '
        'Kontoauszug unter „Devisen“ in der '
        f'„{office.statement_bridge.PERFORMANCE}“.</p>')
    text += (
        '<p>Ergebnisse aus der Rückführung zeitweise negativer Salden sind '
        'enthalten.</p>' if includes_debt else
        '<p>Ergebnisse aus der Tilgung von Fremdwährungsschulden sind nicht '
        'angesetzt, die Summe weicht insoweit vom Kontoauszug ab.</p>')
    title = f"Fremdwährungsbewegungen {context['tax_year']}"
    return office.page(
        title, 'Interactive Brokers · Anlage zur Aufstellung der Kapitalerträge'
        f" · erstellt am {context['created_at']}", navigation, text + body,
        context['period'] or context['final']['fx_incomplete'])
