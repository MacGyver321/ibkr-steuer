"""Aufstellung für das Finanzamt, zum Lesen neben dem Kontoauszug von IBKR.

Ohne Schalter und Prüfhinweise der App; Bausteine aus ``html_report``.
Zuerst Formularwerte und Überleitung vom Kontoauszug, dann die Belege, zuletzt
alle Einzelgeschäfte. Gegliedert nach Art, Währung und Wertpapier wie der
Kontoauszug; Optionen heißen wie dort. Gedruckt wird im Querformat.
"""

import re
from collections import defaultdict
from html import unescape

import assignment_history
import html_report as base
import statement_bridge
from calculate_tax_report import derivative_kind, safe_float
from html_report import _amount, _date, _number, _plain, _rate, _text, fmt_de

SECTION_TITLES = {
    'Topf1': 'Aktien',
    'stillhalter': 'Stillhaltergeschäfte (verkaufte Optionen)',
    'termin': 'Termingeschäfte (gekaufte Optionen, Futures, CFDs)',
    'offen': 'Optionen ohne belegte Seite',
    'tbill': 'T-Bills (US-Schatzwechsel)',
    'Topf2': 'Übrige Kapitalanlagen',
    'KAP-INV': 'Investmentfonds (Anlage KAP-INV, vor Teilfreistellung)',
    'Anlage SO': 'Private Veräußerungsgeschäfte (Anlage SO)',
    'Personengesellschaft': 'Personengesellschaften',
    'Nicht zugeordnet': 'Nicht zugeordnet (in keiner Formularzeile enthalten)',
}
CODES = {
    'O': 'Eröffnung', 'C': 'Schließung', 'A': 'Andienung (Assignment)',
    'Ep': 'Verfall (Expired)', 'Ex': 'Ausübung (Exercise)',
    'AEx': 'Automatische Ausübung', 'P': 'Teilausführung (Partial)',
    'Ca': 'Storniert (Cancelled)', 'Co': 'Berichtigt (Corrected)',
}
# Prüffälle, bei denen für ein Geschäft Kurs oder Eröffnung nicht belegt ist.
UNPROVEN_TRADES = (
    'zufluss_unmatched', 'option_close_open_unresolved', 'stillhalter_',
    'prior_assignment_suspected', 'prior_openings_from_lots',
    'option_transfer_', 'transferred_assigned_stock', 'closed_lots_missing',
    'closing_execution_unlinked', 'tageskurs_kaufkurs_ersatz',
    'fx_rate_parse_failures')
COLUMNS = (  # Überschrift, Breite in Prozent, Zahl
    ('Datum, Zeit', 14, False), ('Symbol', 13, False), ('Vorgang', 9, False),
    ('Code', 3.5, False), ('Stück', 5, True), ('Multiplikator', 7.5, True),
    ('Kurs', 6, True), ('Gebühr', 5, True), ('Ergebnis', 9, True),
    ('Wechselkurs', 7, True), ('laut IBKR EUR', 7, True),
    ('Korrektur EUR', 7, True), ('Ergebnis EUR', 7, True),
)
ROUNDING_TOLERANCE = 0.02  # EUR; Zeilen tragen fünf Nachkommastellen.
FROM_QUANTITY = ' class="from-quantity"'
LABEL_SPAN = 8  # Spalten vor „Ergebnis“
MAX_LISTED_RATES = 3  # darüber nennt die Zeile nur die Spanne
BRIDGE_COLUMNS = (('Posten', False), ('EUR', True),
                  ('Zu finden im Kontoauszug unter', False))
MONTHS = ('JAN', 'FEB', 'MAR', 'APR', 'MAY', 'JUN', 'JUL', 'AUG', 'SEP', 'OCT',
          'NOV', 'DEC')
# Klick auf die Gegenseite einer Andienung: blendet ihren Kontrakt ein. Ohne
# Skript springt der Link dorthin.
SCRIPT = """
document.addEventListener('click', event => {
  const row = event.target.closest('tr.counterpart');
  const link = row && row.querySelector('a.other');
  if (!link || event.ctrlKey || event.metaKey || event.shiftKey) return;
  const id = link.getAttribute('href').slice(1);
  const target = document.getElementById(id);
  const history = [...document.querySelectorAll('template')].find(
    item => item.dataset.for.split(' ').includes(id));
  if (!target && !history) return;
  event.preventDefault();
  const dialog = document.createElement('dialog');
  dialog.innerHTML = '<p><button type="button">Zur Stelle springen</button> '
    + '<button type="button">Schließen</button></p>';
  if (history) dialog.append(history.content.cloneNode(true));
  if (target) dialog.append(contractOf(target));
  showDialog(dialog, target);
});
// Wer einen Bereich an der stehenden Überschrift zuklappt, bleibt bei ihr.
document.querySelectorAll('details[id] > summary').forEach(summary =>
  summary.addEventListener('click', () => requestAnimationFrame(() => {
    const group = summary.parentElement;
    if (!group.open && group.getBoundingClientRect().top < 0) group.scrollIntoView();
  })));
function contractOf(target) {
  const source = target.closest('table');
  const table = source.cloneNode(false);
  source.querySelectorAll(':scope > colgroup, :scope > thead').forEach(
    part => table.append(part.cloneNode(true)));
  const contract = target.closest('tbody');
  table.append(contract.cloneNode(true));
  // Eine einzelne Option trägt ihre Summe in der Zeile des Basiswerts.
  const next = contract.nextElementSibling;
  if (!contract.querySelector('.sum') && next) table.append(next.cloneNode(true));
  table.querySelectorAll('[id]').forEach(cell => cell.removeAttribute('id'));
  return table;
}
function showDialog(dialog, target) {
  const old = document.querySelector('dialog');
  if (old) old.remove();
  const [jump, close] = dialog.querySelectorAll('button');
  close.addEventListener('click', () => dialog.close());
  dialog.addEventListener('close', () => dialog.remove());
  jump.hidden = !target;
  jump.addEventListener('click', () => {
    dialog.close();
    for (let node = target; node; node = node.parentElement) {
      if (node.matches('details')) node.open = true;
    }
    target.scrollIntoView({ block: 'center' });
  });
  // Der Rand um den Inhalt gehört zum Dialog, der Klick daneben auch.
  dialog.addEventListener('click', e => {
    const box = dialog.getBoundingClientRect();
    if (e.target === dialog && (e.clientX < box.left || e.clientX > box.right
        || e.clientY < box.top || e.clientY > box.bottom)) dialog.close();
  });
  document.body.append(dialog);
  dialog.showModal();
}
"""
STYLE = base.STYLE + assignment_history.STYLE + """
main { max-width:1400px; }
/* Im schmaleren Fenster kleinere Schrift, damit nichts umbricht. */
.trades { font-size:clamp(9.5px, calc(1vw - 2.1px), 12px); min-width:1100px; margin-bottom:18px; }
.trades td, .trades th { padding-left:6px; padding-right:6px; }
.trades .opening td { color:var(--ink); }
.trades .lot td, .trades .ibkr { color:var(--muted); font-weight:400; }
/* Der Strich beginnt unter dem Monat der Schließung darüber. */
.trades .lot td:first-child, .trades tr:has(.nr) ~ .counterpart td:first-child {
  padding-left:calc(6px + 4em); }
.trades .branch td:first-child, .trades .counterpart td:first-child { padding-left:calc(6px + 1.6em); }
.trades .branch td:first-child::before { content:"└─ "; color:var(--muted); }
.trades .branch:has(~ .branch) td:first-child::before { content:"├─ "; }
.trades .other { color:inherit; text-decoration:none; }
.trades .counterpart td { white-space:nowrap; }
.trades .counterpart .label { color:var(--muted); }
.trades .prior td[colspan="2"] { white-space:nowrap; }
/* „Stück“ steht rechts in seiner Spalte (5 %); der Text beginnt darunter. */
.trades tr .from-quantity { padding-left:calc(5% - 6px - 3.15em); }
@media screen { .trades .other { text-decoration:underline dotted; }
  .trades tr:has(.other) { cursor:pointer; } }
dialog { width:min(1400px, 96vw); max-width:none; max-height:86vh; box-sizing:border-box;
  padding:16px 20px; border:1px solid var(--line); border-radius:8px; }
dialog::backdrop { background:rgb(0 0 0 / .4); }
dialog p { max-width:none; text-align:right; margin:0 0 8px; }
dialog .hint { text-align:left; padding:0 6px; margin:0 0 20px; }
.trades .nr { display:inline-block; min-width:2.4em; color:var(--muted); }
.trades td:first-child { white-space:nowrap; }
.trades th { white-space:normal; font-size:inherit; }
.trades th.num { padding-left:0; }
.trades .contract td, .trades .group td { white-space:normal; }
.trades .title { break-after:avoid; }
.trades .group td { background:var(--soft); font-weight:700; font-size:14px; }
.trades .group td.num { font-size:inherit; white-space:nowrap; vertical-align:middle; }
.trades tr:has(+ .note) td { border-bottom:0; padding-bottom:0; }
.trades .note td { color:var(--muted); font-size:11px; padding-top:0; }
.scroll { overflow-x:auto; }
/* Abschnitt und Spaltenüberschrift bleiben unter dem Menü stehen; --bar ist dessen Höhe plus 22px.
   Im schmaleren Fenster rollt die Tabelle quer, beides zugleich geht nicht. */
@media screen and (min-width:1210px) { .scroll { overflow:visible; }
  summary:has(h2) { position:sticky; top:calc(var(--bar, 64px) - 23px); z-index:1;
    height:46px; border-radius:0; }
  .scroll thead th { position:sticky; top:calc(var(--bar, 64px) + 23px); z-index:1;
    background:#fff; box-shadow:inset 0 -1px var(--line); } }
.gain, .loss { color:inherit; }
summary h2 { display:inline; border:0; padding:0; margin:0; }
summary { margin-top:28px; } summary + p { margin-top:12px; }
details[open] > summary .num { display:none; }
.trades .sum td { font-weight:700; border-top:1px solid var(--ink); border-bottom:0;
  padding-bottom:34px; }
/* Kontrakte desselben Basiswerts stehen enger als verschiedene Basiswerte. */
.trades .near td { padding-bottom:12px; }
/* Die Summe der Gruppe gehört zum letzten Kontrakt, vor der nächsten Gruppe
   ist mehr Luft als zwischen ihren Kontrakten. */
.trades tbody:has(+ tbody:not(.title) > .group) .sum td { padding-bottom:18px; }
.trades tbody:has(+ .title) .sum td { padding-bottom:56px; }
.trades tbody:not(.title):has(> .group):has(+ tbody)::after { content:""; display:block;
  height:40px; }
details details { margin:0 0 14px; } details details summary { margin-top:12px;
  font-size:14px; background:none; border-bottom:2px solid var(--accent);
  border-radius:0; padding:4px 0; }
details.kind > summary { font-size:15px; background:var(--soft); border:0;
  border-radius:6px; padding:6px 12px; margin-top:18px; }
.cash { table-layout:fixed; min-width:700px; } .cash td { overflow-wrap:anywhere; }
.kind > .scroll { margin-bottom:26px; }
.subtotal td { font-weight:700; border-top:1px solid var(--ink); }
.bridge td:nth-child(2), .bridge th:nth-child(2) { width:110px; }
.bridge td:nth-child(3), .bridge th:nth-child(3) { width:36%; padding-left:24px; }
.source { color:var(--muted); font-size:12px; }
.codes { width:auto; } .codes td:first-child { font-weight:700; }
@page { size:A4 landscape; margin:9mm 12mm 12mm;
  @bottom-right { content:"Seite " counter(page) " von " counter(pages);
    font:8pt sans-serif; color:#5d6b7a; } }
@media (max-width:800px) { main { padding:20px 14px; }
  .bar { margin:14px -14px 0; padding:8px 14px; }
  .bar nav { flex-wrap:nowrap; overflow-x:auto; } .bar a { white-space:nowrap; } }
@media print { .bar, #space, dialog { display:none; } body { background:#fff; font-size:10pt; }
  main { max-width:none; padding:0; } .scroll { overflow:visible; }
  h1 { font-size:16pt; } h2 { font-size:12pt; margin:14px 0 6px; padding-bottom:3px;
    break-after:avoid; }
  h3 { font-size:10pt; margin:9px 0 3px; break-after:avoid; }
  tr { break-inside:avoid; } .total, .subtotal, .part { break-before:avoid; }
  .contract { break-after:avoid; } p { font-size:9pt; margin-bottom:5px; max-width:none; }
  h2 + p, .hint { break-after:avoid; } .hint { font-size:8pt; }
  td, th { font-size:8.5pt; padding:2px 6px; } .source { font-size:7.5pt; }
  .whole { break-inside:avoid; }
  .trades { min-width:0; }
  .trades td, .trades th { font-size:7pt; line-height:1.3; padding:1px 4px; }
  .trades .contract td { padding-top:2px; }
  .trades .sum td { padding-bottom:12px; } .trades .near td { padding-bottom:5px; }
  .trades tbody:has(+ tbody:not(.title) > .group) .sum td { padding-bottom:5px; }
  .trades tbody:has(+ .title) .sum td { padding-bottom:20px; }
  .trades tbody:not(.title):has(> .group):has(+ tbody)::after { height:16px; } .sum { break-before:avoid; }
  .trades tbody:not(.title):has(> .group) { break-before:avoid; }
  summary { background:none; margin-top:14px; padding:0 0 3px; list-style:none;
    border-bottom:2px solid var(--accent); border-radius:0; }
  summary::-webkit-details-marker { display:none; }
  summary h2 { margin:0; padding:0; } details.group { margin:0; }
  details details summary { font-size:9pt; margin-top:6px; border-width:1px; }
  details.kind > summary { font-size:10pt; background:none; padding:0 0 2px;
    border-bottom:1px solid var(--accent); border-radius:0; }
  .kind > .scroll { margin-bottom:10px; } .cash { min-width:0; }
  .long td { font-size:7.5pt; line-height:1.3; padding:1px 6px; }
  .trades .note td { font-size:6.5pt; } .note { break-before:avoid; }
  .trades th { font-size:6.5pt; }
  /* Fünfstellige Summen passen sonst nicht in die Spalte. */
  .trades .group td { font-size:8pt; } .trades .group td.num { font-size:6.5pt; }
  .form td { font-size:9pt; padding:1px 8px; } }
"""


def _moment(value):
    """Datum und Uhrzeit deutsch; ohne Uhrzeit nur das Datum."""
    digits = ''.join(char for char in str(value or '') if char.isdigit())
    time = digits[8:14]
    return _date(value) + (
        f', {time[:2]}:{time[2:4]}:{time[4:]}' if len(time) == 6 else '')


def _codes(item):
    codes = f"{item.get('openClose') or ''};{item.get('notes') or ''}"
    return list(dict.fromkeys(
        code.strip() for code in codes.split(';') if code.strip()))


def _row(css, item, symbol, action, cells, hint, number=''):
    """Eine Zeile, ein Hinweis klein darunter.

    ``symbol`` wie bei IBKR, etwa ``SPXW 221122C04010000``. ``number``: Platz
    für die Nummer der Eröffnung, leer bei Kontrakten ohne Nummern.
    """
    codes = '; '.join(_codes(item))
    # Die Prämienzeile einer Andienung hat keinen Code und darf dessen Spalte mitbenutzen.
    is_wide = not codes and item.get('source') in base.CORRECTION_LABELS
    return (
        f'<tr class="{css}">'
        f'<td>{number}{_moment(item.get("dateTime") or item.get("reportDate"))}</td>'
        f'<td>{_text(" ".join(str(symbol or "").split()))}</td>'
        + (f'<td colspan="2">{_text(action)}</td>' if is_wide
           else f'<td>{_text(action)}</td><td>{_text(codes)}</td>')
        + ''.join(cells) + '</tr>'
        + _note(hint))


def _note(text):
    """Hinweis über die ganze Breite, unter der Zeile, zu der er gehört."""
    return (f'<tr class="note"><td></td><td colspan="{len(COLUMNS) - 1}">'
            f'{_text(text)}</td></tr>') if text else ''


def _counterpart_rows(item, own_id, branch='└─'):
    """Die andere Seite einer Andienung oder Ausübung, ohne eigenen Betrag.

    Eingerückt unter ihrem Geschäft; Zeitpunkt und Vorgang stehen schon dort.
    ``own_id``: Transaktionsnummer dieses Geschäfts, Ziel für den Link der
    Gegenseite.
    """
    if not item:
        return []
    is_option = item['assetCategory'] in base.OPTION_CATEGORIES
    name, amounts = base.counterpart_parts(
        item, (statement_name(item) if is_option else '') or item['symbol'])
    # Der Name der Option nennt Stück und Basispreis; ihre Beträge beginnen
    # unter „Vorgang“ und „Stück“, fern der Ergebnisspalten.
    if amounts:
        span = 2
        widths = [2, 9] if len(amounts) == 2 else [11]
        cells = ''.join(
            f'<td colspan="{width}"{FROM_QUANTITY if width == 9 else ""}>'
            f'<span class="label">{_text(label)}</span> '
            f'{_text(amount)}</td>'
            for width, (label, amount) in zip(widths, amounts))
    elif is_option:
        span, cells = len(COLUMNS), ''
    else:
        span = 4
        cells = (_plain(_signed(item['quantity'], item)) + '<td></td>'
                 + _plain(_number(item['tradePrice'], keep=2)) + '<td></td>' * 6)
    return [f'<tr class="counterpart"><td colspan="{span}"{_anchor(own_id)}>{branch} '
            f'<a class="other" href="#g-{_text(item.get("transactionID"))}">'
            f'{_text(name)}</a></td>{cells}</tr>']


def _anchor(transaction_id):
    return f' id="g-{_text(transaction_id)}"' if transaction_id else ''


def _linked(html, known=()):
    """Lässt nur Links stehen, deren Gegenseite im Bericht vorkommt.

    Angediente Aktien, die noch im Depot liegen, haben keine Zeile. Steht eine
    Seite mehrfach da, etwa bei Teilverkäufen, gilt die erste. ``known``:
    Ziele, die nur der Verlauf im Overlay zeigt.
    """
    seen = set()

    def first_only(match):
        is_new = match[1] not in seen
        seen.add(match[1])
        return match[0] if is_new else ''
    html = re.sub(r' id="(g-[^"]*)"', first_only, html)
    return re.sub(
        r'<a class="other" href="#(g-[^"]*)">(.*?)</a>',
        lambda match: match[0] if match[1] in seen or match[1] in known
        else match[2], html)


def _signed(quantity, item):
    """Stückzahl wie im Kontoauszug: Verkäufe negativ."""
    quantity = abs(safe_float(quantity, 0.0))
    if not quantity:
        return ''
    return _number(-quantity if item.get('buySell') in ('SELL', 'STO')
                   else quantity)


def _order(item, is_closing):
    """Sortierschlüssel nach Zeit; am selben Zeitpunkt die Eröffnung zuerst.

    Ohne Uhrzeit, etwa bei einer Rückzahlung, steht die Schließung am Tagesende,
    ganz ohne Datum am Ende.
    """
    digits = ''.join(c for c in str(
        item.get('dateTime') or item.get('reportDate') or '') if c.isdigit())
    last = '99' if is_closing else ''
    return digits[:8] or last, digits[8:14] or last, is_closing


def _openings(trades):
    """(Eröffnungen des Kontrakts, je Schließung deren Teilmengen).

    Wurde ein Kauf in Teilen verkauft, nennt jede Schließung ihren Teil. Die
    Transaktionsnummer von IBKR zeigt, dass es ein und derselbe Kauf ist; ohne
    sie bleibt jeder Teil für sich.
    """
    openings, used = {}, []
    for number, row in enumerate(trades):
        parts = []
        for position, lot in enumerate(row.get('openings') or []):
            key = (lot['transactionID'], lot['dateTime'], lot['tradePrice']
                   ) if lot.get('transactionID') else (number, position)
            if key not in openings:
                openings[key] = dict(lot)
            else:
                known = openings[key]
                known['quantity'] += lot['quantity']
                if known['ibCommission'] is not None:
                    known['ibCommission'] += lot['ibCommission'] or 0.0
            parts.append((key, lot))
        used.append(parts)
    ordered = sorted(openings.items(), key=lambda item: _order(item[1], False))
    return dict(ordered), used


def _opening_rows(opening, row, multiplier, number):
    """Eine Eröffnung; ``row`` ist eine Schließung desselben Kontrakts."""
    if 'C' in str(opening.get('openClose') or ''):
        # Das Geschäft schloss zugleich eine andere Position; hier zählt nur dies.
        opening = {**opening, 'openClose': 'O'}
    return [_row(
        'opening', opening, row.get('symbol'),
        base._action(opening),
        [_plain(_signed(opening['quantity'], opening)), _plain(multiplier),
         _plain(_number(opening['tradePrice'], keep=2)),
         _plain(_number(opening['ibCommission'], 2, keep=2)),
         '<td></td>', _plain(_rate(opening.get('fxRateToBase'), row)),
         '<td></td>' * 3],
        base._opening_hint(opening), number)
    ] + _counterpart_rows(opening.get('counterpart'), opening.get('transactionID'))


def _lot_rows(parts, row, numbers):
    """Unter der Schließung: aus welchen Eröffnungen die Stücke stammen."""
    lines = []
    for position, (key, lot) in enumerate(parts, 1):
        branch = '└─' if position == len(parts) else '├─'
        lines.append(
            f'<tr class="lot"><td colspan="4">{branch} aus #{numbers[key]}, '
            f"{_moment(lot['dateTime'])}</td>"
            + _plain(_signed(lot['quantity'], lot)) + '<td></td>'
            + _plain(_number(lot['tradePrice'], keep=2)) + '<td></td>' * 2
            + _plain(_rate(lot.get('fxRateToBase'), row)) + '<td></td>' * 3
            + '</tr>')
    return lines


def _closing_rows(row, multiplier, corrections, number):
    """Schließung oder offene Position mit ihren Wechselkurs-Korrekturen."""
    is_open = row.get('source') == 'zufluss'
    is_trade = row.get('source') not in base.SUMMARY_ACTIONS
    # Eine offene Prämie nennt der Hinweis; realisiert ist hier noch nichts.
    result = '' if is_open else (
        f"{base.rounded(base.booked_result(row))} {row.get('currency') or ''}".strip())
    return [_row(
        'open' if is_open else 'closing',
        row, row.get('symbol'), base._action(row),
        [_plain(_signed(row.get('quantity'), row)), _plain(multiplier),
         _plain(_number(row.get('tradePrice'), keep=2) if is_trade else ''),
         _plain(_number(base._commission(row), 2, keep=2) if is_trade else ''),
         _plain(result), _plain(_rate(row.get('fxRateToBase'), row)),
         _euro_cells([row, *corrections])],
        '. '.join(filter(None, (
            base._hint(row), _missing_rates(corrections, [row])))), number)]


def _euro_cells(rows):
    """Wert laut IBKR, Korrektur und Ergebnis; die ersten beiden ergeben das dritte."""
    known = [row['ibkr_eur'] for row in rows if row.get('ibkr_eur') is not None]
    total = _total(rows)
    # Ohne Wert von IBKR ist nur ausgewiesen, was eine Korrekturzeile ändert.
    change = total - sum(known) if known else _total(
        [row for row in rows if row.get('source') in base.CORRECTION_LABELS
         or row.get('source') == 'zufluss'])
    return (
        f'<td class="num ibkr">{f"({base.rounded(sum(known))})" if known else ""}</td>'
        + (_amount(change) if abs(change) >= 0.005 else '<td></td>')
        + _amount(total))


def _trade_rows(trades, multiplier, corrections, assignments=()):
    """Eröffnungen und Schließungen eines Kontrakts in zeitlicher Folge.

    ``corrections``: Wechselkurs-Korrekturen je Zeile. ``assignments``:
    Prämienzeilen angedienter Optionen; sie schließen den Verkauf. Welche Eröffnung zu
    welcher Schließung gehört, steht nur bei mehreren Schließungen dabei; sonst
    ist es eindeutig.
    """
    openings, used = _openings([*trades, *assignments])
    closings = [row for row in [*trades, *assignments]
                if row.get('source') != 'zufluss']
    has_numbers = len(closings) > 1 and bool(openings)
    numbers = {key: number for number, key in enumerate(openings, 1)}

    def label(text=''):
        return f'<span class="nr">{text}</span>' if has_numbers else ''

    parts = [
        (_order(opening, False), _opening_rows(
            opening, (trades or assignments)[0], multiplier, label(f'#{numbers[key]}')))
        for key, opening in openings.items()]
    rows = [_closing_rows(row, multiplier, changes, label())
            for row, changes in zip(trades, corrections)
            ] + [[_correction_row(row, multiplier, label())] for row in assignments]
    for row, lots, lines in zip([*trades, *assignments], used, rows):
        parts.append((_order(row, True), lines
            + _counterpart_rows(row.get('counterpart'),
                                row.get('transactionID') or row.get('closingTransactionID'),
                                '├─' if has_numbers and lots else '└─')
            + (_lot_rows(lots, row, numbers) if has_numbers else [])))
    parts.sort(key=lambda part: part[0])
    return [line for _, lines in parts for line in lines]


def _correction_rows(rows, trades, multiplier):
    lines = []
    daily_rates = [r for r in rows if r['source'] == 'tageskurs_korrektur']
    # Wie „Prev. Period“ in Flex2Excel: die Prämie des Vorjahres. Sie hängt an
    # der Schließung, sofern diese das einzige Geschäft darüber ist.
    is_below_closing = len(trades) == 1 and trades[0].get('source') != 'zufluss'
    prior = 'prior branch' if is_below_closing else 'prior'
    for row in rows:
        if row['source'] == 'tageskurs_korrektur':
            continue
        if row['source'] == 'zufluss_korrektur':
            lines.append(_prior_premium_row(prior, row))
            continue
        lines.append(_correction_row(row, multiplier))
        lines += _counterpart_rows(
            row.get('counterpart'), row.get('closingTransactionID'))
    if daily_rates:
        lines.append(_daily_rate_row(daily_rates, trades))
    return lines


def _correction_row(row, multiplier, number=''):
    quantity = abs(safe_float(row.get('quantity'), 0.0))
    return _row(
        'correction', row, row.get('symbol'), base.CORRECTION_LABELS[row['source']],
        [_plain(_number(quantity) if quantity else ''), _plain(multiplier),
         '<td></td>' * 4, _euro_cells([row])],
        row.get('description'), number)


def _prior_premium_row(css, row):
    """Prämie aus dem Vorjahr; Symbol und Kurse stehen schon darüber.

    Die Angaben beginnen wie bei der Gegenseite unter „Vorgang“ und „Stück“.
    """
    text = base.CORRECTION_LABELS['zufluss_korrektur']
    year, day = row.get('premium_year'), row.get('sold_on')
    from_lot = row.get('is_from_closed_lot')
    if year:
        # Ob sie dort versteuert wurde, ist nicht zu sehen.
        details = f"{_number(abs(safe_float(row.get('quantity'), 0.0)))} Stück"
        details += f', verkauft am {_date(day)}' if day else ''
        details += ' (laut Closed Lot)' if from_lot else ''
        cells = (f'<td colspan="2">{_text(text)}</td>'
                 f'<td colspan="2">in {_text(year)} zu versteuern</td>'
                 f'<td colspan="6"{FROM_QUANTITY}>{_text(details)}</td>')
    else:
        text += f": {row.get('description') or ''}"
        cells = f'<td colspan="{len(COLUMNS) - 3}">{_text(text)}</td>'
    return f'<tr class="{css}">{cells}{_euro_cells([row])}</tr>'


def _daily_rate_row(corrections, trades):
    """Korrekturen, die keiner Schließung zuzuordnen sind, in einer Zeile."""
    # Die Prämie des Stillhalters ist keine Veräußerung nach § 20 Abs. 4.
    law = ('§ 20 Abs. 1 Nr. 11, § 11 EStG'
           if derivative_kind(corrections[0]) == 'stillhalter'
           else '§ 20 Abs. 4 EStG')
    day = max(row.get('reportDate') or '' for row in corrections)
    label = f"{base.CORRECTION_LABELS['tageskurs_korrektur']} ({law})"
    return (
        f'<tr class="correction"><td>{_moment(day)}</td><td></td>'
        f'<td colspan="{len(COLUMNS) - 5}">{_text(label)}</td>'
        f'{_euro_cells(corrections)}</tr>'
        + _note(_missing_rates(corrections, trades)))


def _missing_rates(corrections, trades):
    """Verwendete Kurse, die nicht in der Spalte „Wechselkurs“ stehen."""
    shown = {_number(opening['fxRateToBase'], 5) for row in trades
             for opening in row.get('openings') or []
             if opening.get('fxRateToBase')}
    used, notes = defaultdict(dict), {}
    for row in corrections:
        rates = row.get('correction_rates') or {}
        source = rates.get('opening_source')
        if 'opening' in rates and (
                source or _number(rates['opening'][0], 5) not in shown):
            used[' '.join(filter(None, ('Eröffnung umgerechnet mit', source)))
                 ][rates['opening']] = None
        if 'closing' in rates:
            used['Schließung umgerechnet mit'][rates['closing']] = None
        if rates.get('note'):
            notes[rates['note']] = None
    return '. '.join([f'{label} {_rate_list(list(items))}'
                      for label, items in used.items()] + list(notes))


def _rate_list(items):
    if len(items) > MAX_LISTED_RATES:
        rates = sorted(rate for rate, _ in items)
        return (f'{len(items)} Kursen von {_number(rates[0], 5)} '
                f'bis {_number(rates[-1], 5)}')
    return ', '.join(f'{_number(rate, 5)} ({_date(day)})' for rate, day in items)


def statement_name(item):
    """Option wie im Kontoauszug, etwa ``AMZN 03FEB23 83 P``; sonst ''."""
    digits = ''.join(c for c in str(item.get('expiry') or '') if c.isdigit())
    if not (item.get('putCall') and item.get('strike') and len(digits) >= 8
            and 1 <= int(digits[4:6]) <= 12):
        return ''
    symbol = str(item.get('symbol') or '').split()
    root = symbol[0] if symbol else item.get('underlyingSymbol') or ''
    strike = f"{safe_float(item['strike'], 0.0):.4f}".rstrip('0').rstrip('.')
    return (f'{root} {digits[6:8]}{MONTHS[int(digits[4:6]) - 1]}{digits[2:4]} '
            f"{strike} {item['putCall'][0]}")


def _with_used_rates(trades):
    """Geschäfte, deren Eröffnungen den Kurs zeigen, mit dem gerechnet wird.

    IBKR bucht Andienung und Ausübung oft einen Tag später und nennt dessen
    Kurs. Bei Konten in anderer Basiswährung bleibt die Spalte leer.
    """
    def with_rate(opening):
        rate = opening.get('used_rate')
        return {**opening, 'fxRateToBase': rate} if (
            rate and opening.get('fxRateToBase')) else opening
    return [{**row, 'openings': [with_rate(item) for item in row['openings']]}
            if row.get('openings') else row for row in trades]


def _corrections_by_trade(trades, corrections):
    """(Wechselkurs-Korrekturen je Geschäft, übrige Korrekturen)."""
    positions = {}
    for position, row in enumerate(trades):
        if row.get('transactionID'):
            positions.setdefault(row['transactionID'], position)
    changes, others = [[] for _ in trades], []
    for row in corrections:
        position = positions.get(row.get('closingTransactionID'))
        if row['source'] == 'tageskurs_korrektur' and position is not None:
            changes[position].append(row)
        else:
            others.append(row)
    return changes, others


def _contract(rows, category_labels, sum_css='sum'):
    """Ein Wertpapier mit seiner Summe; ``sum_css`` leer: ohne Summe."""
    trades = [r for r in rows if r.get('source') not in base.CORRECTION_LABELS]
    corrections = [r for r in rows if r.get('source') in base.CORRECTION_LABELS]
    named = next((r for r in rows if r.get('strike')), (trades or rows)[0])
    # Nicht jede Zeile kennt ihn, etwa die Prämie aus dem Vorjahr.
    multiplier = max(safe_float(item.get('multiplier'), 0.0) for r in rows
                     for item in [r, *(r.get('openings') or [])])
    multiplier = _number(multiplier) if multiplier > 1 else ''
    if named.get('topf') == 'Topf1':
        category_labels = {**category_labels, 'STK': ''}  # steht im Abschnitt
    name = statement_name(named) or base._instrument(named, category_labels)
    trades = _with_used_rates(trades)
    changes, corrections = _corrections_by_trade(trades, corrections)
    # Hat die Andienung selbst eine Zeile, steht der Verkauf schon bei ihr.
    known = {r['transactionID'] for r in trades if r.get('transactionID')}
    assignments = [
        {**r, 'dateTime': r['closed_at'], 'description': ''}
        for r in corrections if r.get('closed_at')
        and r.get('closingTransactionID') not in known]
    corrections = [r for r in corrections if not r.get('closed_at')
                   or r.get('closingTransactionID') in known]
    lines = _trade_rows(trades, multiplier, changes, assignments)
    return (
        f'<tbody><tr class="contract"><td colspan="{len(COLUMNS)}">{_text(name)}'
        '</td></tr>' + ''.join(lines + _correction_rows(corrections, trades, multiplier))
        + (_sum_row('Summe', rows, sum_css) if sum_css else '') + '</tbody>')


def _sum_row(label, rows, css='sum'):
    """Summe unter den Zeilen, zu denen sie gehört."""
    return (f'<tr class="{css}"><td colspan="{LABEL_SPAN}">{_text(label)}</td>'
            f'{_plain(_realized(rows))}<td></td>{_euro_cells(rows)}</tr>')


def _realized(rows):
    """Ergebnis in der Währung des Geschäfts, zum Vergleich mit dem Kontoauszug."""
    booked = [row for row in rows if row.get('source') != 'zufluss'
              and row.get('source') not in base.CORRECTION_LABELS]
    currencies = {row.get('currency') or '' for row in booked}
    if len(currencies) != 1:
        return ''
    result = sum(base.booked_result(row) for row in booked)
    return f'{base.rounded(result)} {currencies.pop()}'.strip()


def _total(rows):
    return sum(row.get('pnl_eur') or 0 for row in rows)


def _sections(context, rows_by_topf):
    """(Überschrift, Zeilen) je Abschnitt, Topf 2 nach Art getrennt."""
    parts = []
    for topf, _ in context['topf_labels']:
        kinds = defaultdict(list)
        for row in rows_by_topf.get(topf) or []:
            kinds[(derivative_kind(row) if topf == 'Topf2' else '') or topf
                  ].append(row)
        parts += [(SECTION_TITLES[key], kinds[key])
                  for key in SECTION_TITLES if key in kinds]
    return parts


def _by_currency(rows):
    """Zeilen je Währung, Euro zuerst.

    Korrekturzeilen ohne Währung gehören zur Währung ihres Wertpapiers.
    """
    known = {row.get('symbol'): row['currency']
             for row in rows if row.get('symbol') and row.get('currency')}
    groups = defaultdict(list)
    for row in rows:
        groups[row.get('currency') or known.get(row.get('symbol')) or ''
               ].append(row)
    return sorted(groups.items(), key=lambda item: (item[0] != 'EUR', item[0]))


def _group(name, rows, context):
    """Kontrakte eines Basiswerts mit Überschrift und Summe.

    Bei einem einzelnen Optionskontrakt ist das zugleich dessen Summe. Andere
    einzelne Wertpapiere, etwa Aktien, stehen ohne Gruppe.
    """
    contracts = base._by_contract(rows, name)
    is_option = any(row.get('assetCategory') in base.OPTION_CATEGORIES for row in rows)
    sum_css = 'sum near' if len(contracts) > 1 else '' if is_option else 'sum'
    lines = ''.join(
        _contract(contract, context['category_labels'], sum_css)
        for contract in contracts)
    if len(contracts) == 1 and not is_option:
        return lines
    return (
        f'<tbody class="title"><tr class="group"><td colspan="{len(COLUMNS)}">'
        f'{_text(name)}</td></tr></tbody>{lines}'
        f"<tbody>{_sum_row(f'Summe {name}', rows, 'group')}</tbody>")


def _currency_block(currency, rows, context):
    """Alle Wertpapiere einer Währung mit Zwischensumme."""
    groups = defaultdict(list)
    for row in rows:
        groups[context['group_key'](row)].append(row)
    name = currency or 'ohne Angabe'
    return (
        '<details class="group" open><summary>'
        f'Währung {_text(name)}{_sum(_total(rows))}</summary>{_trades_table()}'
        + ''.join(_group(group, items, context)
                  for group, items in sorted(groups.items()))
        + f"<tbody>{_sum_row(f'Gesamt {name}', rows, 'subtotal')}</tbody>"
          '</table></div></details>')


def _section(anchor, title, rows, context):
    shown = [row for row in rows if not row.get('is_minor')]
    body = ''.join(_currency_block(currency, items, context)
                   for currency, items in _by_currency(shown))
    label = f'<td colspan="{len(COLUMNS) - 1}">'
    return (
        f'<h2 id="{anchor}">{_text(title)}</h2>{_sum(_total(rows))}{body}'
        f'{_trades_table(with_head=False)}<tbody>'
        + ''.join(
            f'<tr class="part">{label}{name}</td>{_amount(amount)}</tr>'
            for name, amount in (
                *_minor_part(rows),
                *_gain_and_loss(title, rows, context['final'])))
        + f'<tr class="total">{label}Summe {_text(title)}</td>'
          f'{_amount(_total(rows))}</tr></tbody></table></div>')


def _minor_part(rows):
    """Korrekturen ohne eigene Zeile, damit die Summe aufgeht."""
    amount = _total([row for row in rows if row.get('is_minor')])
    return [('Wechselkurs-Korrekturen unter 0,5 Cent, zusammengefasst',
             amount)] if abs(amount) >= 0.005 else []


def _gain_and_loss(title, rows, final):
    """Gewinne und Verluste eines Abschnitts als (Name, Betrag).

    Die Werte sind dieselben wie in der Zusammensetzung. Aus den Vorzeichen
    der Zeilen ergäben sie sich nicht: Eine negative Wechselkurs-Korrektur
    mindert einen Gewinn, sie ist kein eigener Verlust. Passen sie nicht zur
    Summe der Zeilen, entfallen sie; so bleibt ein Fehler sichtbar.
    """
    gain, loss = _results(final).get(title, (0, 0))
    # „Übrige“ ist eine Restgröße und enthielte Optionen ohne belegte Seite.
    is_mixed = (title == SECTION_TITLES['Topf2']
                and final['derivatives_open'] > 0.005)
    if (is_mixed or not (gain or loss)
            or abs(gain + loss - _total(rows)) > ROUNDING_TOLERANCE):
        return []
    has_prior_premium = any(
        row.get('source') == 'zufluss_korrektur' for row in rows)
    hint = (', nach Abzug der Prämien aus Vorjahren'
            if gain < -0.005 and has_prior_premium else '')
    return [('Gewinne' + hint, gain), ('Verluste', loss)]


def _results(final):
    """(Gewinne, Verluste) je Abschnitt aus den Endwerten."""
    known = ('stillhalter', 'termin', 'tbill', 'fx')
    return {
        SECTION_TITLES['Topf1']: (final['stocks_gain'], final['stocks_loss']),
        SECTION_TITLES['stillhalter']: (
            final['stillhalter_gain'], final['stillhalter_loss']),
        SECTION_TITLES['termin']: (final['termin_gain'], final['termin_loss']),
        SECTION_TITLES['tbill']: (final['tbill_gain'], final['tbill_loss']),
        SECTION_TITLES['Topf2']: (
            final['options_gain'] - sum(final[f'{key}_gain'] for key in known),
            final['options_loss'] - sum(final[f'{key}_loss'] for key in known)),
        SECTION_TITLES['KAP-INV']: (final['funds_gain'], final['funds_loss']),
    }


def _sum(total):
    """Summe in der Klappzeile, nur bei zugeklapptem Bereich sichtbar."""
    return f'<span class="num">{_euro(total)}</span>'


def _euro(amount):
    return f'{fmt_de(round(amount, 2) or 0.0)} EUR'


def _trades_table(with_head=True):
    """Anfang einer Geschäftstabelle mit überall gleichen Spaltenbreiten."""
    widths = ''.join(f'<col style="width:{width}%">' for _, width, _ in COLUMNS)
    return ('<div class="scroll"><table class="trades">'
            f"<colgroup>{widths}</colgroup>{_head(COLUMNS) if with_head else ''}")


def _head(columns):
    return '<thead><tr>' + ''.join(
        f'<th class="num">{_text(column[0])}</th>' if column[-1]
        else f'<th>{_text(column[0])}</th>' for column in columns) + '</tr></thead>'


def _bridge(context):
    """Je Konto der Weg vom Ergebnis im Kontoauszug zur Anlage KAP."""
    final, statements = context['final'], context.get('statements') or []
    if not statements:
        return ''
    old = final['form_until_2024']
    result = 'Zeile 19' + (
        ' abzüglich Zeile 24' if old and old['zeile_24'] > 0.005 else '')
    parts, ends, has_bridge = [], [], False
    for item in statements:
        bridge = statement_bridge.build_bridge(
            item['report'], item['final'], item['toggles'])
        ends.append((item['account_id'], round(
            item['final']['topf_1'] + item['final']['topf_2'], 2)))
        title = f"<h3>Konto {_text(item['account_id'])}</h3>"
        if bridge is None:
            parts.append(title + '<p>Der Flex-Export dieses Kontos enthält keine '
                         'Gesamtsumme in Euro, eine Überleitung ist deshalb nicht '
                         'möglich.</p>')
            continue
        has_bridge = True
        steps = list(bridge['steps'])
        if bridge['rest']:
            steps.append(('Rundung' if statement_bridge.is_explained(bridge)
                          else 'Übrige Unterschiede', bridge['rest'], ''))
        parts.append(
            title + '<table class="bridge">'
            + _head(BRIDGE_COLUMNS)
            + '<tbody><tr class="total"><td>Realisierter Gewinn oder Verlust, '
              f"Gesamt (Alle Vermögenswerte)</td>{_amount(bridge['start'])}"
              f'<td class="source">{statement_bridge.PERFORMANCE}</td></tr>'
            + ''.join(f'<tr><td>{_text(label)}</td>{_amount(amount)}'
                      f'<td class="source">{_text(source)}</td></tr>'
                      for label, amount, source in steps)
            + f'<tr class="total"><td>Anlage KAP, {result}'
            + (', Anteil dieses Kontos' if len(statements) > 1 else '')
            + f"</td>{_amount(bridge['end'])}<td></td></tr></tbody></table>")
    if len(ends) > 1:
        parts.append(
            '<h3>Alle Konten zusammen</h3><table class="bridge"><tbody>' + ''.join(
                f'<tr><td>Konto {_text(account)}</td>{_amount(amount)}</tr>'
                for account, amount in ends)
            + f'<tr class="total"><td>Anlage KAP, {result}</td>'
              f"{_amount(final['topf_1'] + final['topf_2'])}</tr></tbody></table>")
    return (
        '<h2 id="ueberleitung">Überleitung vom Kontoauszug zur Anlage KAP</h2>'
        + (_sum(final['topf_1'] + final['topf_2'])
           if has_bridge or len(ends) > 1 else '') +
        '<p>Der Kontoauszug von Interactive Brokers weist einen anderen Gewinn '
        'aus als die Steuererklärung, weil er nicht nach deutschem Steuerrecht '
        'gerechnet ist. Diese Posten erklären den Unterschied.</p>'
        + ''.join(parts))


def _income_tables(fund_rules, domestic_in_line_19):
    """(Überschrift, Buchungsarten, Erläuterung) passend zu den Schaltern."""
    return (
        ('Dividenden (Anlage KAP)', ('dividend',), ''),
        ('Inländische Dividenden mit Steuerabzug', ('domestic_dividend',),
         'Diese Dividenden sind in Zeile 19 enthalten.'
         if domestic_in_line_19 else ''),
        ('Ausschüttungen der Investmentfonds' + (
            ' (Anlage KAP-INV, vor Teilfreistellung)' if fund_rules
            else ' (Anlage KAP)'), ('fund_dividend',), ''),
        ('Habenzinsen und Zinserträge', ('interest',), ''),
        ('Ausländische Quellensteuer', ('foreign_tax', 'fund_tax'),
         'Anrechnung in Zeile 41 der Anlage KAP.' + (
             ' Bei Fonds ist nur der Teil anrechenbar, der auf den '
             'steuerpflichtigen Ertrag entfällt.' if fund_rules else '')),
        ('Inländische Steuer', ('domestic_tax',),
         'Anrechnung in Zeile 41 der Anlage KAP.' if domestic_in_line_19 else ''),
        ('Steuerbuchungen, die in keiner Formularzeile stehen',
         ('prior_year_tax', 'interest_tax', 'partnership_tax', 'unassigned_tax'),
         'Korrekturen zu Ausschüttungen früherer Jahre, Steuer auf Zinsen, '
         'Steuer bei Personengesellschaften und deutsche Steuer auf Fonds.'),
    )


COSTS = (  # Buchungsart, Bezeichnung, Abschnitt im Kontoauszug
    ('debit_interest', 'Sollzinsen und Leihgebühren', 'Zinsen'),
    ('fee', 'Sonstige Gebühren, etwa für Marktdaten', 'Gebühren'),
    ('sales_tax', 'Umsatzsteuer auf Gebühren', 'Cash-Bericht, Umsatzsteuer'),
)


def _income_kind(title, note, rows, show_account):
    """Buchungen einer Art zum Klappen, darin jede Währung für sich."""
    total = sum(row['amount_eur'] for row in rows)
    columns = [('Datum', 10, False),
               *([('Konto', 10, False)] if show_account else []),
               ('Beschreibung', 54 if show_account else 64, False),
               ('Betrag', 14, True), ('Betrag EUR', 12, True)]
    # Feste Breiten, damit die Beträge aller Währungen untereinander stehen.
    start = '<div class="scroll"><table class="cash"><colgroup>' + ''.join(
        f'<col style="width:{width}%">' for _, width, _ in columns) + '</colgroup>'
    blocks = ''.join(
        _income_currency(currency, items, start + _head(columns), show_account)
        for currency, items in _by_currency(rows))
    return (
        f'<details class="group kind" open><summary>{_text(title)}{_sum(total)}</summary>'
        + (f'<p class="hint">{_text(note)}</p>' if note else '') + blocks
        + f'{start}<tbody><tr class="total"><td colspan="{len(columns) - 1}">'
          f'Summe {_text(title)}</td>{_amount(total)}</tr></tbody></table></div>'
          '</details>')


def _income_currency(currency, rows, table_start, show_account):
    name = currency or 'ohne Angabe'
    total = sum(row['amount_eur'] for row in rows)
    lines = ''.join(
        f"<tr><td>{_date(row['date'])}</td>"
        + (f"<td>{_text(row['account_id'])}</td>" if show_account else '')
        + f"<td>{_text(row['description'])}</td>"
        + _plain(f"{fmt_de(row['amount'])} {row['currency']}".strip())
        + f"{_amount(row['amount_eur'])}</tr>"
        for row in sorted(rows, key=lambda row: row['date']))
    amount = f"{fmt_de(sum(row['amount'] for row in rows))} {currency}".strip()
    return (
        f'<details class="group" open><summary>Währung {_text(name)}{_sum(total)}'
        f'</summary>{table_start}<tbody>{lines}<tr class="subtotal">'
        f'<td colspan="{3 if show_account else 2}">Gesamt {_text(name)}</td>'
        f'{_plain(amount)}{_amount(total)}</tr></tbody></table></div></details>')


def _bookings(context):
    return [{**row, 'account_id': item['account_id']}
            for item in context.get('statements') or []
            for row in item['report'].get('cash_bookings') or []]


def _is_variant_b(context):
    """Stehen deutsche Dividenden und Steuern in Zeile 19 und 41?"""
    return any(item['toggles'].get('variante_b')
               for item in context.get('statements') or [])


def _income(context):
    """Jede Dividende, Zins- und Steuerbuchung einzeln."""
    rows = _bookings(context)
    show_account = len(context.get('statements') or []) > 1
    tables, shown_kinds = '', set()
    for title, kinds, note in _income_tables(
            'invstg' not in context['switched_off'], _is_variant_b(context)):
        chosen = [row for row in rows if row['kind'] in kinds]
        if chosen:
            shown_kinds.update(kinds)
            tables += _income_kind(title, note, chosen, show_account)
    if not tables:
        return ''
    # Erträge und Steuer getrennt: Eine gemeinsame Summe steht nirgends sonst.
    taxes = sum(row['amount_eur'] for row in rows if row['kind'].endswith('_tax')
                and row['kind'] in shown_kinds)
    income = sum(row['amount_eur'] for row in rows if row['kind'] in shown_kinds
                 ) - taxes
    return (
        '<h2 id="ertraege">Dividenden, Zinsen und Quellensteuer</h2>'
        f'<span class="num">Erträge {_euro(income)} · Steuer {_euro(taxes)}</span>'
        + tables)


def _costs(context):
    """Summen; die einzelnen Buchungen nennt schon der Kontoauszug."""
    rows = _bookings(context)
    sums = [(label, sum(row['amount_eur'] for row in rows if row['kind'] == kind),
             source) for kind, label, source in COSTS]
    sums = [item for item in sums if abs(item[1]) >= 0.005]
    if not sums:
        return ''
    total = sum(amount for _, amount, _ in sums)
    return (
        '<h2 id="kosten">Nicht abgezogene Kosten</h2>'
        + _sum(total) +
        '<p>Diese Kosten stehen im Kontoauszug, mindern die erklärten Erträge '
        'aber nicht (§ 20 Abs. 9 EStG).</p><table class="bridge">'
        + _head(BRIDGE_COLUMNS) + '<tbody>' + ''.join(
            f'<tr><td>{label}</td>{_amount(amount)}<td class="source">{source}'
            '</td></tr>' for label, amount, source in sums)
        + f'<tr class="total"><td>Summe</td>{_amount(total)}<td></td></tr>'
          '</tbody></table>')


def _premium_table(items, date_key, date_title):
    """Prämien verkaufter Optionen mit ihrem Kurs in Euro."""
    columns = (('Option', False), (date_title, False), ('Stück', True),
               ('Prämie nach Gebühr', True), ('Wechselkurs', True),
               ('Prämie EUR', True))
    lines = ''
    for item in sorted(items, key=lambda i: (i['symbol'], i.get(date_key) or '')):
        raw, eur = item['premium_raw'], item['premium_eur']
        rate = eur / raw if raw else None
        lines += (
            f"<tr><td>{_text(statement_name(item) or item['symbol'])}</td>"
            f'<td>{_date(item.get(date_key))}</td>'
            + _plain(_number(item['quantity']))
            + _plain(f"{fmt_de(raw)} {item.get('currency') or ''}".strip())
            + _plain(_rate(rate, item)) + f'{_amount(eur)}</tr>')
    return (
        f'<table class="bookings">{_head(columns)}<tbody>{lines}'
        '<tr class="total"><td colspan="5">Summe</td>'
        f"{_amount(sum(item['premium_eur'] for item in items))}</tr></tbody></table>")


def _year_change(context):
    """Verkaufte Optionen, die über einen Jahreswechsel offen waren."""
    audits = [item['report']['audit'] for item in context.get('statements') or []]
    year = int(context['tax_year'])
    opened_before = [] if 'zufluss' in context['switched_off'] else [
        {**row, 'sell_date': row.get('sell_date') or row.get('orig_sell_date')}
        for audit in audits for row in audit['prior_zufluss_details']
        + [r for r in audit['stillhalter_details'] if r.get('is_cross_year')]]
    sold = [row for audit in audits for row in audit['zufluss_details']]
    still_open = [row for row in sold if not row.get('transferred_quantity')]
    transferred = [row for row in sold if row.get('transferred_quantity')]
    end = 'Ende des Zeitraums' if context['period'] else 'Jahresende'
    if not opened_before and not sold:
        return ''
    # Bei Übertrag zieht das aufnehmende Konto die Prämie ab, was hier nicht
    # steht; eine Gesamtwirkung wäre deshalb falsch.
    effect = (sum(row['premium_eur'] for row in sold)
              - sum(row['premium_eur'] for row in opened_before))
    parts = [
        '<h2 id="jahreswechsel">Verkaufte Optionen über den Jahreswechsel</h2>'
        + ('' if transferred else _sum(effect)) +
        '<p>Die Prämie einer verkauften Option ist in dem Jahr zu versteuern, in '
        'dem sie zufließt (§ 20 Abs. 1 Nr. 11, § 11 Abs. 1 EStG). Der '
        'Kontoauszug zeigt das Ergebnis dagegen erst, wenn die Option geschlossen ist.</p>']
    if opened_before:
        parts.append(
            f'<h3>Vor {year} verkauft, {year} geschlossen: Prämie abgezogen</h3>'
            + _premium_table(opened_before, 'sell_date', 'Verkauft am'))
    if still_open:
        parts.append(
            f'<h3>{year} verkauft, am {end} noch offen: Prämie enthalten</h3>'
            + _premium_table(still_open, 'sell_date', 'Verkauft am'))
        if not context['period'] and any(''.join(filter(str.isdigit, str(row.get('expiry'))))[:4]
               == str(year) for row in still_open):
            parts.append(
                f'<p class="hint">Einzelne dieser Optionen sind noch {year} '
                'verfallen. Interactive Brokers bucht einen Verfall am letzten '
                'Handelstag erst im neuen Jahr aus und führt die Option bis '
                'dahin als offen.</p>')
    if transferred:
        parts.append(
            f'<h3>{year} verkauft und ganz oder teilweise auf ein anderes '
            'Konto übertragen: Prämie '
            'enthalten</h3>'
            + _premium_table(transferred, 'sell_date', 'Verkauft am'))
    if opened_before and not transferred:
        parts.append(
            '<table class="bookings"><tbody><tr class="total"><td>Auswirkung auf '
            f'{year}: enthaltene abzüglich abgezogener Prämien</td>'
            f'{_amount(effect)}</tr></tbody></table>')
    return ''.join(parts)


def _assignments(context):
    rows = [row for item in context.get('statements') or []
            for row in item['report']['audit']['stillhalter_details']]
    if not rows:
        return ''
    return (
        '<h2 id="andienungen">Andienungen (Code A)</h2>'
        + _sum(sum(row['premium_eur'] for row in rows)) +
        '<p>Wird eine verkaufte Option ausgeübt, verrechnet der Kontoauszug '
        'ihre Prämie mit der Aktie. Hier ist die Prämie als eigener Ertrag '
        'angesetzt, die Aktie mit dem Basispreis der Option.</p>'
        + _premium_table(rows, 'assignment_date', 'Angedient am')
        + ('<p class="hint">Prämien aus Optionsverkäufen früherer Jahre gehören '
           'in das Jahr des Verkaufs, siehe „Verkaufte Optionen über den '
           'Jahreswechsel“.</p>'
           if any(row.get('is_cross_year') for row in rows)
           and 'zufluss' not in context['switched_off'] else ''))


def _domestic_and_taxes(final, domestic_in_line_41):
    """Zeile 7 und die anrechenbaren Steuern, die der Saldo nicht enthält."""
    rows = [
        ('Dividenden mit deutschem Steuerabzug', 7, final['zeile_7']),
        ('Deutsche Kapitalertragsteuer', 37, final['zeile_37']),
        ('Solidaritätszuschlag', 38, final['zeile_38']),
        ('Ausländische Quellensteuer'
         + (' und deutsche Steuer' if domestic_in_line_41 else ''),
         41, final['quellensteuer']),
    ]
    body = ''.join(
        f'<tr><td>{label}</td><td>{line}</td>{_amount(value)}</tr>'
        for label, line, value in rows if abs(value) > 0.005)
    if not body:
        return ''
    return (
        '<h3>Inländische Dividenden und anrechenbare Steuern</h3>'
        '<table><thead><tr><th>Art</th><th>Zeile</th>'
        f'<th class="num">Betrag EUR</th></tr></thead><tbody>{body}</tbody></table>'
        + ('<p class="hint">Die Dividenden in Zeile 7 sind nicht im Saldo '
           'enthalten.</p>' if abs(final['zeile_7']) > 0.005 else ''))


def _composition(final, domestic_in_line_41=False):
    """Welche Erträge in welchen Zeilen stehen, Summe gleich Zeile 19."""
    old = final['form_until_2024']
    other_gain, other_loss = _results(final)[SECTION_TITLES['Topf2']]
    termin_lines = ('19, 21', '24') if old else ('19', '19, 22')
    rows = [
        ('Aktien', final['stocks_gain'], final['stocks_loss'], '19, 20', '19, 23'),
        ('Stillhaltergeschäfte (verkaufte Optionen)', final['stillhalter_gain'],
         final['stillhalter_loss'], '19, 21' if old else '19',
         '19, 21, 22' if old else '19, 22'),
        ('Termingeschäfte (gekaufte Optionen, Futures, CFDs)',
         final['termin_gain'], final['termin_loss'], *termin_lines),
        ('Fremdwährung', final['fx_gain'], final['fx_loss'], '19', '19, 22'),
        (SECTION_TITLES['tbill'], final['tbill_gain'], final['tbill_loss'],
         '19', '19, 22'),
        ('Übrige Kapitalanlagen', other_gain, other_loss, '19', '19, 22'),
        ('Dividenden und Ausschüttungen', final['dividends'], 0, '19', ''),
        ('Zinsen', final['interest'], 0, '19', ''),
    ]
    body = ''.join(
        f'<tr><td>{label}</td>{_amount(gain)}{_amount(loss)}{_amount(gain + loss)}'
        f'<td>{gain_lines if abs(gain) > 0.005 else ""}</td>'
        f'<td>{loss_lines if abs(loss) > 0.005 else ""}</td></tr>'
        for label, gain, loss, gain_lines, loss_lines in rows
        if abs(gain) > 0.005 or abs(loss) > 0.005)
    return (
        '<h2 id="zusammensetzung">Zusammensetzung</h2>'
        + _sum(final['topf_1'] + final['topf_2'])
        + '<table><thead><tr><th>Art</th>'
        '<th class="num">Gewinn EUR</th><th class="num">Verlust EUR</th>'
        '<th class="num">Saldo EUR</th><th>Gewinn in Zeile</th>'
        f'<th>Verlust in Zeile</th></tr></thead><tbody>{body}'
        '<tr class="total"><td colspan="3">Saldo</td>'
        f"{_amount(final['topf_1'] + final['topf_2'])}<td></td><td></td>"
        '</tr></tbody></table>'
        + ('<p class="hint">Der Saldo entspricht Zeile 19 abzüglich Zeile 24.</p>'
           if old and old['zeile_24'] > 0.005 else '')
        + _domestic_and_taxes(final, domestic_in_line_41))


def _method(context, rows_by_topf):
    """Wie gerechnet wurde, in Sätzen und nur soweit es hier vorkommt."""
    switched_off, final = context['switched_off'], context['final']
    rows = [row for items in rows_by_topf.values() for row in items]
    texts = [
        'Grundlage sind die Einzeldaten der Flex Query von Interactive '
        'Brokers. Gewinne und Verluste sind je Geschäft ermittelt, Gebühren '
        'sind berücksichtigt.']
    # Fehlt ein Beleg, gelten die Sätze unten nicht ausnahmslos.
    if any(n['class'] == 'prueffall' and n['id'].startswith(UNPROVEN_TRADES)
           for n in context['notices']):
        texts.append(
            'Einzelne Geschäfte sind in den vorliegenden Daten nicht '
            'vollständig belegt. Für sie kann die Umrechnung oder zeitliche '
            'Zuordnung von der folgenden Beschreibung abweichen.')
    if any(row.get('currency') not in ('EUR', '', None) for row in rows):
        texts.append(
            'Anschaffungskosten und Erlöse in Fremdwährung sind jeweils mit '
            'dem Wechselkurs ihres Handelstags in Euro umgerechnet (§ 20 Abs. 4 '
            'Satz 1 EStG).' + (
                ' Der Unterschied zur Umrechnung des Brokers, der nur einen '
                'Wechselkurs je Geschäft verwendet, steht in der Spalte '
                '„Korrektur EUR“.'
                if any(row.get('source') == 'tageskurs_korrektur'
                       and not row.get('is_minor') for row in rows) else '')
            if 'tageskurs' not in switched_off else
            'Ergebnisse in Fremdwährung sind mit dem Wechselkurs der Schließung in '
            'Euro umgerechnet.')
    if any(derivative_kind(row) == 'stillhalter' for row in rows):
        texts.append(
            'Prämien aus verkauften Optionen sind im Jahr des Verkaufs '
            'erfasst (§ 20 Abs. 1 Nr. 11, § 11 Abs. 1 EStG).'
            if 'zufluss' not in switched_off else
            'Prämien aus Optionsverkäufen früherer Jahre sind im Jahr der '
            'Schließung enthalten.')
    if abs(final['fx_gain']) > 0.005 or abs(final['fx_loss']) > 0.005:
        texts.append(
            'Das Fremdwährungsergebnis enthält keine Ergebnisse aus der '
            'Tilgung von Fremdwährungsschulden.'
            if 'fx_margin' not in switched_off else
            'Das Fremdwährungsergebnis ist '
            + ('so angesetzt, wie Interactive Brokers es ausweist'
               if context['fx_source'] in ('xml', 'csv') else
               'teils so angesetzt, wie Interactive Brokers es ausweist, teils '
               'aus den Kontobewegungen berechnet'
               if context['fx_source'] == 'mixed' else
               'aus den Kontobewegungen berechnet')
            + ', einschließlich der Ergebnisse aus der Tilgung von '
            'Fremdwährungsschulden.')
    if 'invstg' in switched_off:
        texts.append('Fonds sind wie Aktien angesetzt, ohne Teilfreistellung.')
    if abs(context['debit_interest']) > 0.005:
        texts.append(
            'Gezahlte Sollzinsen sind nicht abgezogen (§ 20 Abs. 9 EStG).')
    if final['form_until_2024'] and final['form_until_2024']['zeile_24'] > 0.005:
        texts.append(
            'Verluste aus Termingeschäften stehen nur in Zeile 24 und sind in '
            'den Zeilen 19 und 22 nicht enthalten.')
    return '<h2 id="rechenweise">Rechenweise</h2>' + ''.join(f'<p>{_text(t)}</p>' for t in texts)


def _legend(rows_by_topf):
    used = {code for rows in rows_by_topf.values() for row in rows
            for item in [row, *(row.get('openings') or [])]
            for code in _codes(item)}
    if not used:
        return ''
    known = ''.join(f'<tr><td>{code}</td><td>{label}</td></tr>'
                    for code, label in CODES.items() if code in used)
    other = sorted(used - CODES.keys())
    has_ibkr_value = any(row.get('ibkr_eur') is not None
                         for rows in rows_by_topf.values() for row in rows)
    return (
        '<h2 id="spalten">Erläuterung der Codes</h2>'
        '<p>Die Codes stammen von Interactive Brokers. Im Kontoauszug ist ein '
        'Geschäft im Abschnitt „Transaktionen“ über Name, Datum, Stück und Kurs '
        'zu finden, Verkäufe haben dort wie hier eine negative Stückzahl. '
        + ('„Laut IBKR EUR“ in Klammern ist das Ergebnis je Wertpapier aus der '
           'Übersicht zur realisierten und unrealisierten Performance; mit der '
           '„Korrektur EUR“ ergibt es das steuerliche Ergebnis. '
           if has_ibkr_value else '') + 'Hat ein '
        'Wertpapier mehrere Schließungen, nennt die Zeile darunter die Nummer '
        'der Eröffnung, aus der die Stücke stammen. Orange Zeilen zeigen bei Andienung und Ausübung die '
        'Gegenseite, also zur Aktie die Option und zur Option die Aktie. Der '
        'Kurs ist dort der Basispreis; sie zählen nicht zum Ergebnis. Orange sind '
        'auch Prämien von Optionen, die über einen Jahreswechsel offen waren; '
        'diese zählen mit.</p>'
        f'<table class="codes"><tbody>{known}</tbody></table>'
        + (f'<p class="hint">Weitere Codes laut Verzeichnis im Kontoauszug: '
           f'{_text(", ".join(other))}</p>' if other else ''))


def build_tax_office_report(context, rows_by_topf):
    """Die Aufstellung als HTML-Text.

    ``context``: Werte und Beschriftungen aus ``app._html_context``, darunter
    ``final`` (Formularwerte), ``period`` (nur bei Teiljahren),
    ``switched_off`` (vom Nutzer ausgeschaltete Schalter) und ``statements``:
    je Konto ``account_id``, ``report``, ``final`` und ``toggles``.
    ``rows_by_topf``: Trade-Details je Topf, dieselben Zeilen wie im Excel.
    """
    rows_by_topf = base.display_rows(
        rows_by_topf, context['base_currency'])
    year = int(context['tax_year'])
    title = f'Einzelaufstellung der Kapitalerträge {year}'
    histories = _histories(rows_by_topf, context)
    details = _linked(''.join(
        _section(f't{number}', name, rows, context)
        for number, (name, rows) in enumerate(_sections(context, rows_by_topf))),
        {target for targets in histories for target in targets})
    parts = (
        '<h2 id="formular">Werte für die Steuererklärung</h2>'
        + base._form_table(context) + _bridge(context)
        + _composition(context['final'], _is_variant_b(context))
        + _method(context, rows_by_topf)
        + _income(context) + _year_change(context) + _assignments(context)
        + _costs(context) + details + _legend(rows_by_topf))
    navigation = [(anchor, unescape(name)) for anchor, name
                  in re.findall(r'<h2 id="([^"]+)">([^<]+)</h2>', parts)]
    provisional = context['period'] or context['final']['fx_incomplete']
    accounts = [item['account_id'] for item in context.get('statements') or []
                ] or context['accounts']
    periods = (context['period'] or {}).get('periods') or []
    return page(
        title, 'Interactive Brokers · ' + ', '.join([*accounts, *periods])
        + f" · erstellt am {context['created_at']}", navigation, parts,
        provisional, ''.join(
            f'<template data-for="{_text(" ".join(targets))}">{table}</template>'
            for targets, table in histories.items()))


def _histories(rows_by_topf, context):
    """Verlauf je Andienung; Schlüssel sind die Linkziele beider Seiten."""
    stocks = {row['closingTransactionID']: row['counterpart']['transactionID']
              for rows in rows_by_topf.values() for row in rows
              if row.get('source') == 'stillhalter_korrektur'
              and row.get('counterpart')}
    return {(f'g-{option}', f'g-{stocks[option]}'): table for option, table
            in assignment_history.histories(
                rows_by_topf, context, statement_name).items()}


def _collapsible(body):
    """Macht aus jedem Abschnitt mit ``<h2 id=…>`` einen Bereich zum Klappen."""
    intro, *sections = re.split(r'(?=<h2 id=")', body)
    parts = [intro]
    for section in sections:
        heading, total, content = re.match(
            r'(<h2 .*?</h2>)(<span class="num">[^<]*</span>)?(.*)',
            section, re.S).groups()
        # Das Sprungziel liegt am Bereich: Die Überschrift bleibt beim Rollen
        # stehen, ein Sprung zu ihr ginge dann ins Leere.
        anchor, name = re.match(r'<h2( id="[^"]*")(.*)', heading, re.S).groups()
        parts.append(f'<details class="group"{anchor} open><summary><h2{name}{total or ""}'
                     f'</summary>{content}</details>')
    return ''.join(parts)


def page(title, subtitle, navigation, body, provisional=False, overlays=''):
    """Vollständige HTML-Seite im Stil der Aufstellung."""
    button = '<button type="button" id="toggle-all" hidden></button>'
    return (
        '<!DOCTYPE html><html lang="de"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f'<title>{_text(title)}</title><style>{STYLE}</style></head><body><main>'
        f'<h1>{_text(title)}</h1><p class="muted">{_text(subtitle)}</p>'
        + ('<p><strong>Vorläufig, noch nicht vollständig.</strong></p>'
           if provisional else '')
        + base.navigation_bar(navigation, button) + _collapsible(body)
        + f'<div id="space"></div></main>{overlays}<script>{base.SCRIPT}{SCRIPT}</script></body></html>')
