"""Einstellungen aus einer beim Start genannten einstellungen.ini."""
import os
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ui_model  # noqa: E402
from etf_classification import (  # noqa: E402
    ETF_CLASSIFICATION, get_classification_catalog,
)
from test_app_ui import all_markdown, make_dataset, make_xml, run_app  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _write(folder, text):
    path = os.path.join(folder, 'einstellungen.ini')
    with open(path, 'w', encoding='utf-8') as handle:
        handle.write(text)
    return path


def _load(text):
    with tempfile.TemporaryDirectory() as folder:
        return ui_model.load_settings(_write(folder, text))['toggles']


def _error(text):
    try:
        _load(text)
    except ui_model.SettingsError as exc:
        return str(exc)
    raise AssertionError('SettingsError erwartet')


def started_with(path):
    """Wie ``streamlit run app.py PFAD``."""
    return patch.object(sys, 'argv', ['app.py', path])


def test_empty_file_means_defaults_but_a_missing_one_is_an_error():
    assert _load('') == _load('[Einstellungen]\n') == ui_model.default_toggles()
    try:
        ui_model.load_settings('/gibt/es/nicht.ini')
    except ui_model.SettingsError as exc:
        assert '/gibt/es/nicht.ini' in str(exc)
    else:
        raise AssertionError('SettingsError erwartet')


def test_former_section_name_still_works():
    assert _load('[Schalter]\ntageskurs_methode = nein\n') == _load(
        '[Einstellungen]\ntageskurs_methode = nein\n')
    assert 'frühere' in _error('[Schalter]\n[Einstellungen]\n')


def test_every_toggle_can_be_preset():
    names = [t['setting'] for t in ui_model.TOGGLE_INVENTORY]
    assert len(set(names)) == len(names) == 6
    for value, expected in (('ja', True), ('Nein', False), ('an', True), ('aus', False)):
        loaded = _load('[Schalter]\n' + ''.join(f'{n} = {value}\n' for n in names))
        assert loaded == {t['key']: expected for t in ui_model.TOGGLE_INVENTORY}


def test_mistakes_are_named_instead_of_ignored():
    assert 'fx_saldo' in _error('[Schalter]\nfx_saldo = nein\n')
    assert 'vielleicht' in _error('[Schalter]\nfx_saldo_korrektur = vielleicht\n')
    assert 'Schaltr' in _error('[Schaltr]\nfx_saldo_korrektur = nein\n')
    assert _error('fx_saldo_korrektur = nein\n')
    assert _error('[Schalter]\ninvstg = ja\ninvstg = nein\n')


def test_example_file_matches_the_defaults():
    example = ui_model.load_settings(
        os.path.join(ROOT, 'einstellungen.beispiel.ini'))
    assert example == ui_model.default_settings()


def test_app_starts_with_the_presets():
    with tempfile.TemporaryDirectory() as folder:
        path = _write(folder, '[Schalter]\ntageskurs_methode = nein\n')
        with started_with(path):
            at = run_app(make_dataset([('a.xml', make_xml())]))
            assert not at.exception
            domain, = at.session_state['domain'].values()
            assert domain['toggles'] == {
                **ui_model.default_toggles(), 'tageskurs': False}
            assert any('einstellungen.ini' in c.value for c in at.caption)


def test_app_stops_with_a_message_on_a_broken_file():
    with tempfile.TemporaryDirectory() as folder:
        path = _write(folder, '[Schalter]\nfx_saldo = nein\n')
        with started_with(path):
            at = run_app(make_dataset([('a.xml', make_xml())]))
            assert not at.exception
            assert 'fx_saldo' in all_markdown(at)
            assert 'snapshot' not in at.session_state


def test_unreadable_file_is_not_treated_as_missing():
    with tempfile.TemporaryDirectory() as folder:
        try:
            ui_model.load_settings(folder)  # Ordner statt Datei
        except ui_model.SettingsError as exc:
            assert 'gelesen' in str(exc)
        else:
            raise AssertionError('SettingsError erwartet')


def test_default_section_is_rejected():
    assert 'DEFAULT' in _error('[DEFAULT]\nfx_saldo_korrektur = nein\n')


def test_messages_are_german():
    assert '[Einstellungen]' in _error('fx_saldo_korrektur = nein\n')
    assert 'doppelt' in _error('[Schalter]\ninvstg_klassifizierung = ja\n'
                               'invstg_klassifizierung = nein\n')


UNKNOWN = 'XS0000000009'  # nicht im Katalog, Prüfziffer gültig


def _products(text):
    with tempfile.TemporaryDirectory() as folder:
        return ui_model.load_settings(_write(folder, text))['products']


def _product_error(text):
    try:
        _products(text)
    except ui_model.SettingsError as exc:
        return str(exc)
    raise AssertionError('SettingsError erwartet')


def test_products_can_be_assigned():
    assert _products('[Schalter]\ntageskurs_methode = ja\n') == {}
    for name in ui_model.PRODUCT_KINDS:
        assert _products(f'[Wertpapiere]\n{UNKNOWN.lower()} = {name.upper()}\n'
                         ) == {UNKNOWN: name}


def test_wrong_isin_or_kind_is_named():
    assert 'XS0000000008' in _product_error(
        '[Wertpapiere]\nXS0000000008 = Aktienfonds\n')  # Prüfziffer
    assert 'Aktie' in _product_error(f'[Wertpapiere]\n{UNKNOWN} = Aktie\n')


def test_assignments_follow_the_limits_of_the_app():
    catalogued = next(isin for isin, entry in ETF_CLASSIFICATION.items()
                      if entry[2] == 'aktienfonds')
    settings = {UNKNOWN: 'Mischfonds', 'XS0000000017': 'kein Investmentfonds',
                'XS0000000025': 'Anlage SO', catalogued: 'Mischfonds',
                'XS0000000033': 'Anlage SO'}
    report = {'all_traded_etf_isins': list(settings)[:4]}
    assert ui_model.product_overrides(settings, report) == {
        'etf_overrides': {UNKNOWN: 0.15},
        'no_invstg_overrides': ['XS0000000017'],
        'anlage_so_overrides': ['XS0000000025']}


def test_suggested_lines_can_be_read_back():
    lines = ui_model.product_setting_lines(ui_model.domain_products({
        'etf_overrides': {UNKNOWN: 0.3, 'XS0000000017': 0.0},
        'no_invstg_overrides': [UNKNOWN], 'anlage_so_overrides': []}))
    assert _products('[Wertpapiere]\n' + '\n'.join(lines)) == {
        UNKNOWN: 'kein Investmentfonds', 'XS0000000017': 'Sonstiger Fonds'}


def test_catalogue_shows_a_confirmed_fund_as_assigned():
    confirmed, = get_classification_catalog([UNKNOWN], {UNKNOWN: 'aktienfonds'})
    assert confirmed['tfs_label'] == '30 %'
    assert confirmed['evidence_status'] == 'user_assigned'
    unknown, = get_classification_catalog([UNKNOWN])
    assert 'Anlage KAP-INV' in unknown['decision_reason']
    assert 'Prüffälle' in unknown['decision_reason']


def _fund_xml(sub_category='ETF'):
    sale = ''.join(
        f'<Trade accountId="U123" assetCategory="STK" subCategory="{sub_category}" '
        f'symbol="FND" description="FUND" conid="7" isin="{UNKNOWN}" '
        f'tradeID="{tid}" transactionID="{tid}" dateTime="{day} 10:00:00" '
        f'tradeDate="{day}" reportDate="{day}" buySell="{side}" currency="EUR" '
        f'openCloseIndicator="{code}" quantity="{quantity}" multiplier="1" '
        f'tradePrice="10" closePrice="10" proceeds="0" cost="0" '
        f'fifoPnlRealized="{pnl}" fxRateToBase="1" ibCommission="0" '
        f'levelOfDetail="EXECUTION" />'
        for tid, day, side, code, quantity, pnl in (
            (1, '2025-02-03', 'BUY', 'O', 10, 0),
            (2, '2025-06-03', 'SELL', 'C', -10, 100)))
    return make_xml(body=f'<Trades>{sale}</Trades>')


def test_assignment_from_the_file_reaches_the_form():
    """Ohne Eintrag blockiert, mit Eintrag gerechnet, ohne Klick in der App."""
    for kind, taxable, line_19 in ((None, 0, 0), ('Aktienfonds', 70, 0),
                                   ('kein Investmentfonds', 0, 100)):
        entry = f'[Wertpapiere]\n{UNKNOWN} = {kind}\n' if kind else ''
        with tempfile.TemporaryDirectory() as folder:
            with started_with(_write(folder, entry)):
                for page in ('prueffaelle', 'kap_inv'):
                    at = run_app(make_dataset([('a.xml', _fund_xml())]), nav=page)
                    assert not at.exception, at.exception
                    report = at.session_state['snapshot']['payload']['merged']
                    domain, = at.session_state['domain'].values()
                    report = ui_model.confirm_funds(
                        report, domain['etf_overrides'])
                    final = ui_model.build_final_values(
                        report, ui_model.default_toggles())
                    assert round(final['etf_net_taxable']) == taxable, kind
                    assert round(final['zeile_19']) == line_19, kind
                    shown = any(f'{UNKNOWN} = {kind}' in c.value for c in at.code)
                    if page == 'prueffaelle':
                        assert shown is bool(kind), kind


def test_a_share_is_never_reassigned():
    for kind in ('Aktienfonds', 'kein Investmentfonds', 'Anlage SO'):
        with tempfile.TemporaryDirectory() as folder:
            path = _write(folder, f'[Wertpapiere]\n{UNKNOWN} = {kind}\n')
            with started_with(path):
                at = run_app(make_dataset([('a.xml', _fund_xml('COMMON'))]))
                assert not at.exception, at.exception
                report = at.session_state['snapshot']['payload']['merged']
                final = ui_model.build_final_values(
                    report, ui_model.default_toggles())
                assert round(final['zeile_20']) == 100, kind
                assert any(UNKNOWN in w.value for w in at.warning), kind


def test_deselecting_an_assignment_from_the_file_lasts():
    for kind in ('kein Investmentfonds', 'Anlage SO'):
        with tempfile.TemporaryDirectory() as folder:
            path = _write(folder, f'[Wertpapiere]\n{UNKNOWN} = {kind}\n')
            with started_with(path):
                at = run_app(make_dataset([('a.xml', _fund_xml())]),
                             nav='prueffaelle')
                picker, = [m for m in at.multiselect if m.value]
                picker.set_value([]).run()
                at.run()
                assert not at.exception, at.exception
                assert not any(m.value for m in at.multiselect), kind
