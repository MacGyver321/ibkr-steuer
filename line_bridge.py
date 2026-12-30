"""Zusammensetzung jeder Formularzeile ab Zeile 19, als eigene Seite.

Beantwortet, aus welchen Posten der Betrag im Formular besteht. Den Vergleich
mit dem Kontoauszug zeigt die Überleitung der Einzelaufstellung. Das Modul
rechnet nichts neu, sondern liest nur die Endwerte aus ``build_final_values``.
"""

import tax_office_report as office
from html_report import LINE_TITLES, _amount, _text, fmt_de

WRITTEN, BOUGHT = 'Stillhaltergeschäfte (verkaufte Optionen)', (
    'Termingeschäfte (gekaufte Optionen, Futures, CFDs)')
CURRENCY, OTHER = 'Fremdwährung', 'Übrige Kapitalanlagen'
T_BILLS = office.SECTION_TITLES['tbill']


def form_values(final):
    """Zeilen des Formulars, das für das Steuerjahr gilt."""
    values = {f'{line}': final[f'zeile_{line}'] for line in (19, 20, 22, 23)}
    for key, value in (final['form_until_2024'] or {}).items():
        values[key.removeprefix('zeile_')] = value
    return {line: round(values[line], 2) for line in sorted(values)}


def line_items(final, with_funds=False):
    """Posten (Bezeichnung, Betrag) je Formularzeile.

    Verluste der Zeilen 22 bis 24 sind positiv, wie im Formular. Die Posten
    einer Zeile ergeben ihren Betrag; auf Cent gerundet kann ein Rest bleiben.
    ``with_funds``: Fonds zählen wie Aktien, weil das InvStG ausgeschaltet ist.
    """
    is_old_form = bool(final['form_until_2024'])
    other_gain, other_loss = office._results(final)[office.SECTION_TITLES['Topf2']]
    stocks = 'Aktien und Fonds' if with_funds else 'Aktien'
    other = OTHER + (', einschließlich Optionen ohne belegte Seite'
                     if final['derivatives_open'] > 0.005 else '')
    # Prämien aus Vorjahren können die Gewinne des Jahres übersteigen.
    written_gains = f'{WRITTEN}: Gewinne' + (
        ', nach Abzug der Prämien aus Vorjahren'
        if final['stillhalter_gain'] < -0.005 else '')
    # Bis 2024 stehen Verluste aus Termingeschäften allein in Zeile 24.
    bought_loss = 0 if is_old_form else final['termin_loss']
    return {
        '19': [
            (stocks, final['stocks_gain'] + final['stocks_loss']),
            (WRITTEN, final['stillhalter_gain'] + final['stillhalter_loss']),
            (BOUGHT + (': nur Gewinne' if is_old_form else ''),
             final['termin_gain'] + bought_loss),
            (CURRENCY, final['fx_gain'] + final['fx_loss']),
            (T_BILLS, final['tbill_gain'] + final['tbill_loss']),
            (other, other_gain + other_loss),
            ('Dividenden und Ausschüttungen', final['dividends']),
            ('Zinsen', final['interest'])],
        '20': [(f'{stocks}: Gewinne', final['stocks_gain'])],
        '21': [
            (written_gains, final['stillhalter_gain']),
            (f'{WRITTEN}: Verluste', final['stillhalter_loss']),
            (f'{BOUGHT}: Gewinne', final['termin_gain'])],
        '22': [(f'{label}: Verluste', -loss) for label, loss in (
            (WRITTEN, final['stillhalter_loss']), (BOUGHT, bought_loss),
            (CURRENCY, final['fx_loss']), (T_BILLS, final['tbill_loss']),
            (other, other_loss))],
        '23': [(f'{stocks}: Verluste', -final['stocks_loss'])],
        '24': [(f'{BOUGHT}: Verluste', -final['termin_loss'])],
    }


def _table(line, items, end, is_share):
    """Tabelle eines Kontos für eine Zeile."""
    rows = [(label, round(amount, 2)) for label, amount in items
            if abs(amount) >= 0.005]
    rest = round(end - sum(amount for _, amount in rows), 2)
    if rest:
        rows.append(('Rundung', rest))
    return (
        '<table class="bridge whole">'
        + office._head((('Posten', False), ('EUR', True))) + '<tbody>'
        + ''.join(f'<tr><td>{_text(label)}</td>{_amount(amount)}</tr>'
                  for label, amount in rows)
        + f'<tr class="total"><td>Anlage KAP, Zeile {line}'
        + (', Anteil dieses Kontos' if is_share else '')
        + f'</td>{_amount(end)}</tr></tbody></table>')


def _section(line, final, accounts, with_funds):
    """Bereich einer Zeile; zugeklappt steht ihr Betrag daneben."""
    total, is_share = form_values(final)[line], len(accounts) > 1
    body = f'<h2 id="zeile-{line}">Zeile {line}: {LINE_TITLES[line]}</h2>'
    body += office._sum(total)
    for name, values in accounts:
        end = form_values(values)[line]
        items = line_items(values, with_funds)[line]
        if is_share and not any(abs(amount) >= 0.005 for _, amount in items):
            continue
        body += f'<h3>Konto {_text(name)}</h3>' + _table(line, items, end, is_share)
    if is_share:
        body += '<h3>Alle Konten zusammen</h3>' + _table(
            line, line_items(final, with_funds)[line], total, False)
    if line == '19' and final['form_until_2024'] and final['termin_loss'] <= -0.005:
        body += (
            f"<p class=\"hint\">Nicht enthalten: {fmt_de(-final['termin_loss'])} EUR "
            'Verluste aus Termingeschäften. Sie stehen nur in Zeile 24.</p>')
    return body


def build_line_report(context):
    """Die Seite als HTML-Text, '' wenn keine Zeile einen Betrag hat."""
    final = context['final']
    accounts = [(item['account_id'], item['final']) for item in context['statements']]
    body, navigation = '', []
    for line in form_values(final):
        if not any(abs(amount) >= 0.005 for values in (final, *(v for _, v in accounts))
                   for _, amount in line_items(values)[line]):
            continue
        navigation.append((f'zeile-{line}', f'Zeile {line}'))
        body += _section(line, final, accounts, 'invstg' in context['switched_off'])
    if not body:
        return ''
    reviews = [notice['title'] for notice in context['notices']
               if notice['class'] == 'prueffall']
    text = (
        '<p>Die Tabellen zeigen, aus welchen Posten jede Zeile der Anlage KAP '
        'besteht. Die Geschäfte dahinter stehen in der Einzelaufstellung, '
        'ebenso der Vergleich mit dem Kontoauszug. Verluste stehen in den '
        'Zeilen 22, 23 und 24 wie im Formular ohne Minuszeichen.</p>')
    if reviews:
        text += ('<p><strong>Offene Prüffälle, Beträge können sich noch ändern:'
                 '</strong></p><ul>'
                 + ''.join(f'<li>{_text(title)}</li>' for title in reviews) + '</ul>')
    return office.page(
        f"Zusammensetzung je Formularzeile {context['tax_year']}",
        'Interactive Brokers · Anlage zur Aufstellung der Kapitalerträge'
        f" · erstellt am {context['created_at']}", navigation, text + body,
        context['period'] or final['fx_incomplete'])
