"""Bausteine der HTML-Berichte: Stil, Skript, Zahlen und Beschriftungen.

Das Modul rechnet keine Steuerwerte. Formularwerte kommen aus ``final``
(``ui_model.build_final_values``), Einzelwerte aus den Trade-Details des
Excel-Exports. Die Seiten stehen für sich: keine Verweise ins Netz, ein festes
Skript nur zum Auf- und Zuklappen und für die Kopfleiste.
"""

from collections import defaultdict
from html import escape

from calculate_tax_report import fmt_de, safe_float

# Anlage KAP nach dem Wortlaut des Formulars, ohne „In den Zeilen 18 und 19
# enthaltene“.
LINE_TITLES = {
    '19': 'Ausländische Kapitalerträge',
    '20': 'Gewinne aus Aktienveräußerungen',
    '21': 'Einkünfte aus Stillhalterprämien und Gewinne aus Termingeschäften',
    '22': 'Verluste ohne Verluste aus der Veräußerung von Aktien',
    '23': 'Verluste aus der Veräußerung von Aktien',
    '24': 'Verluste aus Termingeschäften',
}

# IBKR-Codes am Trade, die erklären, wie eine Position endete.
CLOSE_REASONS = (('A', 'Andienung'), ('Ex', 'Ausübung'), ('Ep', 'Verfall'))
OPTION_CATEGORIES = ('OPT', 'FOP', 'FSFOP', 'WAR')
SUMMARY_SOURCES = {
    'pnl_summary': 'Aus der IBKR-Ergebnisübersicht, kein Einzelgeschäft im Export',
    'tbill_maturity': 'Rückzahlung bei Fälligkeit',
}
SUMMARY_ACTIONS = {
    'pnl_summary': 'Ergebnis laut Übersicht',
    'tbill_maturity': 'Rückzahlung',
}
CORRECTION_LABELS = {
    'stillhalter_korrektur': 'Andienung',
    'zufluss_korrektur': 'Prämie aus Vorjahr',
    'tageskurs_korrektur': 'Wechselkurs-Korrektur',
    'cross_year_put_korrektur': 'Korrektur Vorjahres-Andienung',
}


SCRIPT = """
const groups = [...document.querySelectorAll('details.group')];
const button = document.getElementById('toggle-all');
let before = [];
function label() {
  button.textContent = groups.some(g => g.open) ? 'Alles zuklappen' : 'Alles aufklappen';
}
if (groups.length) button.hidden = false;
button.addEventListener('click', () => {
  const open = !groups.some(g => g.open);
  groups.forEach(g => { g.open = open; });
});
groups.forEach(g => g.addEventListener('toggle', () => { label(); follow(); }));
document.addEventListener('click', event => {
  const link = event.target.closest('a[href^="#"]');
  const target = link && document.getElementById(link.hash.slice(1));
  for (let node = target; node; node = node.parentElement) {
    if (node.matches('details')) node.open = true;
  }
});
// Kopfleiste: aktuellen Abschnitt hervorheben, Sprungziele darunter halten.
const bar = document.querySelector('.bar');
const links = [...bar.querySelectorAll('a')];
const space = document.getElementById('space');
function follow() {
  const height = bar.offsetHeight + 12;
  // Unten nur so viel Platz, dass auch der letzte Abschnitt bis unter die
  // Leiste reicht. Sonst bliebe der Sprung dorthin ohne Markierung.
  const last = document.getElementById(links[links.length - 1].hash.slice(1));
  const below = space.getBoundingClientRect().top - last.getBoundingClientRect().top;
  space.style.height = Math.max(0, innerHeight - height - below) + 'px';
  document.documentElement.style.setProperty('--bar', height + 10 + 'px');
  const passed = links.filter(l => document.getElementById(l.hash.slice(1))
    .getBoundingClientRect().top <= height + 14);
  const current = passed[passed.length - 1] || links[0];
  links.forEach(l => l.classList.toggle('current', l === current));
}
addEventListener('scroll', follow, { passive: true });
addEventListener('resize', follow);
follow();
addEventListener('beforeprint', () => {
  before = groups.map(g => g.open);
  groups.forEach(g => { g.open = true; });
});
addEventListener('afterprint', () => groups.forEach((g, i) => { g.open = before[i]; }));
label();
"""

STYLE = """
:root { --ink:#1c2733; --muted:#5d6b7a; --line:#dde3ea; --soft:#f4f7fa;
  --accent:#1e4d7b; --gain:#13693a; --loss:#a8261c; --warn:#8a5a00; }
* { box-sizing:border-box; }
html { -webkit-print-color-adjust:exact; print-color-adjust:exact; }
body { margin:0; background:#e9eef3; color:var(--ink);
  font:14px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif; }
main { max-width:1180px; margin:0 auto; background:#fff; padding:36px 44px 48px; }
h1 { font-size:30px; line-height:1.2; margin:0 0 6px; }
h2 { font-size:20px; margin:40px 0 12px; padding-bottom:6px;
  border-bottom:2px solid var(--accent); color:var(--accent); }
h3 { font-size:15px; margin:22px 0 8px; }
p { margin:0 0 10px; max-width:85ch; }
a { color:var(--accent); }
.muted, .hint { color:var(--muted); }
.hint { font-size:12px; }
.bar { position:sticky; top:0; z-index:2; display:flex; align-items:center;
  gap:12px; margin:18px -44px 0; padding:10px 44px; background:#fff;
  border-bottom:1px solid var(--line); box-shadow:0 3px 8px #1c27330f; }
.bar nav { display:flex; flex-wrap:wrap; gap:4px 6px; flex:1; }
.bar a { padding:4px 10px; border-radius:6px; font-size:13px; text-decoration:none; }
.bar a:hover, .bar a.current { background:var(--accent); color:#fff; }
#toggle-all { font:inherit; font-size:13px; padding:4px 12px; cursor:pointer;
  white-space:nowrap; color:var(--accent); background:#fff;
  border:1px solid var(--accent); border-radius:6px; }
[id] { scroll-margin-top:var(--bar, 64px); }
table { width:100%; border-collapse:collapse; font-variant-numeric:tabular-nums; }
th { text-align:left; font-size:12px; font-weight:600; color:var(--muted);
  border-bottom:1px solid var(--line); padding:6px 8px; vertical-align:bottom; }
td { padding:5px 8px; border-bottom:1px solid var(--line); vertical-align:top; }
.num { text-align:right; white-space:nowrap; }
.gain { color:var(--gain); } .loss { color:var(--loss); }
.total td { font-weight:700; border-top:2px solid var(--ink); border-bottom:0; }
.form td { font-size:16px; padding:9px 8px; }
.form .line { width:92px; font-weight:700; color:var(--accent); white-space:nowrap; }
.form .num { font-weight:700; }
details.group { margin:0 0 18px; }
summary { cursor:pointer; background:var(--soft); border-radius:6px;
  padding:8px 12px; font-size:16px; font-weight:700; break-after:avoid; }
summary .num { float:right; }
.trades { font-size:13px; table-layout:fixed; min-width:820px; }
.trades td { overflow-wrap:anywhere; }
.trades .contract td { font-weight:700; padding-top:12px;
  border-bottom:1px solid var(--ink); }
.trades tbody { break-inside:avoid; }
.trades .opening td { color:var(--muted); }
.trades .correction td, .trades .correction + .note td { background:#fffbef; }
.trades .counterpart td, .trades .open td, .trades .prior td,
.trades .open + .note td { background:#ffe3c7; print-color-adjust:exact;
  -webkit-print-color-adjust:exact; }
"""


def _text(value):
    return escape(str(value if value is not None else ''), quote=True)


def _date(value):
    """Datum deutsch; Eingaben sind JJJJ-MM-TT oder JJJJMMTT."""
    raw = str(value or '')
    digits = raw[:10].replace('-', '')[:8]
    if len(digits) == 8 and digits.isdigit():
        return f'{digits[6:]}.{digits[4:6]}.{digits[:4]}'
    return _text(raw)


def _amount(value, css=''):
    """Betrag in EUR als Zelle, Gewinn und Verlust auch am Vorzeichen."""
    value = round(safe_float(value, 0.0), 2)
    color = 'gain' if value > 0 else 'loss' if value < 0 else ''
    classes = ' '.join(part for part in ('num', color, css) if part)
    return f'<td class="{classes}">{fmt_de(value or 0.0)}</td>'


def _number(value, digits=4, keep=0):
    """Zahl deutsch, leer bei fehlendem Wert.

    ``digits`` Nachkommastellen, davon entfallen Nullen ab der Stelle ``keep``.
    """
    if value in (None, ''):
        return ''
    whole, _, decimals = f'{safe_float(value, 0.0):,.{digits}f}'.partition('.')
    decimals = decimals[:keep] + decimals[keep:].rstrip('0')
    return whole.replace(',', '.') + (f',{decimals}' if decimals else '')


def _instrument(row, category_labels):
    """Lesbarer Name: Basiswert, Art, Basispreis und Verfall statt OCC-Kürzel."""
    if row.get('putCall') and row.get('strike') and row.get('expiry'):
        kind = 'Call' if row['putCall'] == 'C' else 'Put'
        symbol = str(row.get('symbol') or '').split()
        base = row.get('underlyingSymbol') or (symbol[0] if symbol else '')
        return (f"{base} {kind} {_number(row['strike'])}, "
                f"Verfall {_date(row['expiry'])}")
    is_fund = row.get('topf') == 'KAP-INV' or row.get('is_fund')
    label = 'Fonds' if is_fund else category_labels.get(
        row.get('assetCategory'), row.get('assetCategory'))
    name = row.get('description') if row.get('source') == 'trades' else ''
    return ' · '.join(str(part) for part in (
        row.get('symbol'), name, row.get('isin'), label) if part)


def _close_reason(row):
    codes = {code.strip() for code in str(row.get('notes') or '').split(';')}
    return next((label for code, label in CLOSE_REASONS if code in codes), '')


def _action(row):
    """Vorgang in Worten: wie die Position geschlossen wurde."""
    if row.get('source') in SUMMARY_ACTIONS:
        return SUMMARY_ACTIONS[row['source']]
    if row.get('source') == 'zufluss':
        return ('Übertragene Position' if row.get('is_transferred')
                else 'Teils übertragene Position'
                if row.get('is_partly_transferred')
                else 'Position offen')
    # Kauf oder Verkauf zeigt auch dann das Vorzeichen der Stückzahl.
    reason = _close_reason(row)
    if reason:
        return reason
    return 'Kauf' if row.get('buySell') == 'BUY' else 'Verkauf'


def _hint(row):
    hints = []
    if row.get('source') in SUMMARY_SOURCES:
        hints.append(SUMMARY_SOURCES[row['source']])
    if row.get('source') == 'zufluss':
        premium = safe_float(row.get('fifoPnlRealized'), 0.0)
        hints.append(', '.join(filter(None, (
            row.get('description'),
            f"{fmt_de(premium)} {row.get('currency') or ''}".strip()
            if premium else ''))))
    if row.get('stillhalter_adjusted'):
        premium = (booked_result(row) - safe_float(row.get('fifoPnlRealized'), 0.0)
                   - safe_float(row.get('invstg_basis_adjustment_raw'), 0.0))
        amount = (f"von {fmt_de(premium)} {row.get('currency') or ''}".strip() + ' '
                  if abs(premium) >= 0.005 else '')
        hints.append(f'Optionsprämie {amount}aus der Andienung herausgerechnet, sie '
                     'zählt zu den Stillhaltergeschäften im Jahr des '
                     'Optionsverkaufs')
    if row.get('transfer_adjusted'):
        hints.append('Prämie des übertragenen Shorts beim abgebenden Konto '
                     'zugeflossen')
    reduction = row.get('basis_reduction') or 0.0
    if reduction:
        hints.append(f"IBKR hat den Einstand um {fmt_de(reduction)} "
                     f"{row.get('currency') or ''} gesenkt, vermutlich wegen "
                     'einer Kapitalrückzahlung. Wurde die Zahlung schon als '
                     'Dividende versteuert, zählt sie doppelt')
    tax = safe_float(row.get('transaction_tax_eur'), 0.0)
    if abs(tax) >= 0.005:
        hints.append(f'enthält {fmt_de(tax)} EUR nachträgliche Steuer oder '
                     'Gebühr aus dem Kontoauszug')
    return '. '.join(hints)


def _plain(value):
    return f'<td class="num">{_text(value)}</td>'


def _opening_hint(opening):
    if opening['derived']:
        return 'Aus der Schließung abgeleitet, Kurs nach Gebühr'
    if opening['tradePrice'] is None:
        return 'Kurs der Eröffnung in den geladenen Exporten nicht belegt'
    return ''


def _rate(value, row):
    """Wechselkurs, leer bei Geschäften in Euro und ohne Beleg."""
    return (_number(value, 5, keep=5)
            if value and row.get('currency') != 'EUR' else '')


def _commission(row):
    """Gebühr samt späterer Korrekturen.

    Prämien offener Shorts rechnet ``calculate_tax`` mit der ursprünglichen
    Gebühr; dort bleibt sie stehen, damit Gebühr und Ergebnis zusammenpassen.
    """
    return row.get('commission_booked', row.get('ibCommission'))


def counterpart_parts(item, name):
    """Gegenseite einer Andienung oder Ausübung: (Name, [(Angabe, Betrag)]).

    Nur Optionen tragen Beträge: die Prämie und ihren Steuerwert.
    """
    if item['assetCategory'] not in OPTION_CATEGORIES:
        return f"{'Fonds' if item.get('subCategory') == 'ETF' else 'Aktie'} {name}", []
    premium, taxed = item['premium'], item.get('premium_eur')
    if item.get('quantity', 1) != 1:
        name += f", {_number(item['quantity'])} Stück"
    if premium is None:
        return f'Option {name}', []
    amounts = [('Prämie', f"{fmt_de(premium)} {item.get('currency') or ''}".strip())]
    if taxed is not None and item.get('currency') != 'EUR':
        amounts.append(('steuerlich', f'{fmt_de(taxed)} EUR'))
    return f'Option {name}', amounts


def _by_contract(rows, name):
    """Zeilen je Wertpapier oder Kontrakt, nach Symbol geordnet."""
    contracts = defaultdict(list)
    for row in rows:
        contracts[row.get('symbol') or name].append(row)
    # Der Export füllt das Kürzel teils mit mehreren Leerzeichen auf.
    return [contracts[symbol] for symbol in sorted(
        contracts, key=lambda symbol: ' '.join(str(symbol).split()))]


def _form_table(context):
    final = context['final']
    partial = ' (vorläufig, Währungsergebnis fehlt)' if final['fx_incomplete'] else ''
    old = final['form_until_2024'] or {}
    rows = [
        ('7', 'Kapitalerträge mit inländischem Steuerabzug', final['zeile_7'], True),
        ('19', LINE_TITLES['19'] + partial,
         old.get('zeile_19', final['zeile_19']), False),
        ('20', LINE_TITLES['20'], final['zeile_20'], False),
        ('21', LINE_TITLES['21'], old.get('zeile_21', 0), not old),
        ('22', LINE_TITLES['22'] + partial,
         old.get('zeile_22', final['zeile_22']), False),
        ('23', LINE_TITLES['23'], final['zeile_23'], False),
        ('24', LINE_TITLES['24'] + ', in Zeile 19 nicht enthalten',
         old.get('zeile_24', 0), not old),
        ('37', 'Kapitalertragsteuer', final['zeile_37'], True),
        ('38', 'Solidaritätszuschlag', final['zeile_38'], True),
        ('41', 'Anrechenbare ausländische Steuern', final['quellensteuer'], False),
    ]
    tables = [('Anlage KAP', [
        (f'Zeile {line}', label, value) for line, label, value, optional in rows
        if not optional or abs(value) > 0.01])]
    if context['kap_inv_lines']:
        tables.append(('Anlage KAP-INV, vor Teilfreistellung', [
            (f"Zeile {item['line']}", item['fund_type'], item['amount_raw_eur'])
            for item in context['kap_inv_lines']]))
    if context['so_values']:
        taxable, free = context['so_values']
        tables.append(('Anlage SO', [
            ('', 'Steuerpflichtig, Haltedauer bis ein Jahr', taxable),
            ('', 'Steuerfrei, Haltedauer über ein Jahr', free)]))
    return ''.join(
        f'<h3>{_text(title)}</h3><table class="form"><tbody>' + ''.join(
            f'<tr><td class="line">{line}</td><td>{_text(label)}</td>'
            f'<td class="num">{fmt_de(value)} EUR</td></tr>'
            for line, label, value in items) + '</tbody></table>'
        for title, items in tables)


def rounded(value):
    """Betrag mit zwei Stellen, ohne Minus vor der Null."""
    return fmt_de(round(value, 2) or 0.0)


def booked_result(row):
    """Ergebnis in der Währung des Geschäfts, wie der Kontoauszug es zeigt.

    ``fifoPnlRealized`` ist bei angedienten Aktien schon um die Prämie bereinigt.
    """
    return safe_float(
        row.get('pnl_booked_raw', row.get('fifoPnlRealized')), 0.0)


def _ibkr_result(row, base_currency):
    """Ergebnis in Euro, wie der Kontoauszug es zeigt; None, wenn er keines hat.

    Offene Optionen führt IBKR nicht als realisiert, und ein Konto in anderer
    Basiswährung nennt keinen Eurobetrag.
    """
    if (base_currency != 'EUR' or row.get('source') == 'zufluss'
            or row.get('source') in CORRECTION_LABELS
            or row.get('fifoPnlRealized') in (None, '')):
        return None
    rate = 1.0 if row.get('currency') == 'EUR' else row.get('fxRateToBase')
    return booked_result(row) * safe_float(rate, 0.0) if rate else None


def display_rows(rows_by_topf, base_currency):
    """Zeilen, wie die Aufstellung sie zeigt.

    Fonds stehen vor Teilfreistellung, wie Trades und Formular; der
    Excel-Export führt ihre Tageskurs-Korrektur danach. ``fxRateToBase`` ist
    nur bei Konten in Euro ein Eurokurs und entfällt sonst.
    """
    def with_rate(item):
        return item if base_currency == 'EUR' else {**item, 'fxRateToBase': None}

    return {topf: [
        {**with_rate(row), 'topf': topf,
         'ibkr_eur': _ibkr_result(row, base_currency),
         'openings': [with_rate(item) for item in row.get('openings') or []],
         'pnl_eur': row.get('pnl_before_exemption_eur', row.get('pnl_eur') or 0)}
        for row in rows] for topf, rows in rows_by_topf.items()}


def navigation_bar(items, extra=''):
    """Kopfleiste, die beim Blättern stehen bleibt; ``items``: (Anker, Name)."""
    return '<div class="bar"><nav>' + ''.join(
        f'<a href="#{anchor}">{_text(label.split(" (")[0])}</a>'
        for anchor, label in items) + f'</nav>{extra}</div>'
