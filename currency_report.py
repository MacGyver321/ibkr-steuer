"""Fremdwährungsbewegungen für das Finanzamt, als eigene Seite.

Belegt das Währungsergebnis der Aufstellung mit den Buchungen, die Interactive
Brokers dafür ausweist. Eigene Seite, weil sie lang ist und nur auf Nachfrage
gebraucht wird.
"""

from collections import defaultdict

import tax_office_report as office
from html_report import _amount, _plain, _text, fmt_de

COLUMNS = (
    ('Datum, Zeit', False), ('Buchung', False), ('Code', False),
    ('Betrag', True), ('Kaufwert EUR', True), ('Verkaufswert EUR', True),
    ('Ergebnis EUR', True))


def _counts(row, includes_debt):
    return includes_debt or not row['debt_repayment']


def _currency_section(anchor, title, currency, rows, includes_debt):
    """Abschnitt zum Klappen; zugeklappt steht das Ergebnis daneben."""
    booked = [row['realized'] for row in rows if _counts(row, includes_debt)]
    return (f'<h2 id="{anchor}">{_text(title)}</h2>{office._sum(sum(booked))}'
            '<div class="scroll">'
            f'{_currency_table(currency, rows, booked, includes_debt)}</div>')


def _currency_table(currency, rows, booked, includes_debt):
    lines = ''
    for row in sorted(rows, key=lambda item: item['dateTime']):
        note = '' if _counts(row, includes_debt) else ' (Tilgung, nicht angesetzt)'
        lines += (
            f"<tr><td>{office._moment(row['dateTime'])}</td>"
            f"<td>{_text(row['description'] + note)}</td><td>{_text(row['code'])}</td>"
            + _plain(f"{fmt_de(row['quantity'])} {currency}")
            + _plain(fmt_de(abs(row['cost']))) + _plain(fmt_de(abs(row['proceeds'])))
            + f"{_amount(row['realized'])}</tr>")
    totals = (('Gewinne', sum(value for value in booked if value > 0)),
              ('Verluste', sum(value for value in booked if value < 0)),
              (f'Ergebnis {currency}', sum(booked)))
    return (
        f'<table class="long">{office._head(COLUMNS)}<tbody>{lines}</tbody><tbody>'
        + ''.join(f'<tr class="total"><td colspan="6">{_text(label)}</td>'
                  f'{_amount(value)}</tr>' for label, value in totals)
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
                anchor, title, currency, rows, includes_debt)
    if not body:
        return ''
    text = (
        '<p>Jede Zahlung in Fremdwährung ist zugleich ein Kauf oder Verkauf '
        'dieser Währung. Interactive Brokers stellt dafür jedem Abfluss die '
        'ältesten Zuflüsse gegenüber (FIFO) und weist den Unterschied in Euro '
        'aus. Code O eröffnet einen Bestand, Code C schließt ihn. Die Summe '
        'steht im Kontoauszug unter „Devisen“ in der '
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
