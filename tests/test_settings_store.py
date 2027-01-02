"""Einstellungen merken, laden und herunterladen: immer nur eine Quelle."""
import json
import os
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import settings_store  # noqa: E402
import ui_model  # noqa: E402
from test_app_ui import make_dataset, make_xml, run_app  # noqa: E402
from test_settings_file import UNKNOWN, _fund_xml, _write, started_with  # noqa: E402

OTHER = 'XS0000000017'


def _ini(products=None, **toggles):
    return ui_model.settings_text({
        'toggles': {**ui_model.default_toggles(), **toggles},
        'products': products or {}})


def _stored(text, active=True):
    return {'text': json.dumps({'aktiv': active, 'ini': text}), 'error': False}


def _opened(answer=None):
    state = settings_store.new_state()
    _receive(state, answer or {'text': None, 'error': False})
    return state


def _receive(state, answer):
    return settings_store.receive(state, {**answer, 'session': state['session']})


def _domain(state, applied=(), **overrides):
    return {'toggles': dict(state['settings']['toggles']), 'etf_overrides': {},
            'no_invstg_overrides': [], 'anlage_so_overrides': [],
            'products_applied': list(applied), **overrides}


def _written(state):
    return json.loads(state['order']['text'])


def test_text_can_be_read_back():
    settings = {'toggles': {**ui_model.default_toggles(), 'zufluss': False},
                'products': {UNKNOWN: 'Mischfonds', OTHER: 'Anlage SO'}}
    assert ui_model.parse_settings(ui_model.settings_text(settings)) == settings
    assert ui_model.settings_differences(settings) == [
        'Zuflussprinzip: aus', '2 Wertpapiere zugeordnet']
    assert ui_model.settings_differences(ui_model.default_settings()) == []


def test_start_argument():
    read = settings_store.file_from_arguments
    assert read(['app.py']) is None
    assert read(['/x/app.py', 'meine.ini']) == 'meine.ini'
    assert read(['run_tests.py', 'test_x']) is None
    for wrong in (['app.py', 'einstellungen.in'], ['app.py', 'a.ini', 'b.ini']):
        try:
            read(wrong)
        except ui_model.SettingsError as exc:
            assert 'einstellungen.ini' in str(exc)
        else:
            raise AssertionError(wrong)


def test_nothing_is_written_without_consent():
    state = _opened()
    domain = _domain(state)
    domain['toggles']['zufluss'] = False
    settings_store.update(state, domain)
    settings_store.load_file(state, _ini(tageskurs=False).encode())
    assert state['order'] is None
    assert settings_store.source_name(state) is None


def test_remembered_settings_return_and_follow_changes():
    state = _opened()
    settings_store.switch_remember(state, True)
    domain = _domain(state)
    domain['toggles']['zufluss'] = False
    settings_store.update(state, domain)
    written = _written(state)
    assert written['aktiv'] is True
    again = _opened({'text': json.dumps(written), 'error': False})
    assert again['settings'] == state['settings']
    assert again['remember'] and again['epoch'] == 1
    assert settings_store.source_name(again) == 'diesem Browser'
    order = again['order']
    settings_store.update(again, _domain(again))
    assert again['order'] is order, 'ohne Änderung kein neuer Auftrag'


def test_answer_counts_only_once():
    state = _opened()
    assert not _receive(state, _stored(_ini(zufluss=False)))
    assert state['settings'] == ui_model.default_settings()


def test_answer_from_before_a_restart_is_ignored():
    # Der offene Tab schickt der neu gestarteten App zuerst seinen alten Stand.
    state = settings_store.new_state()
    assert state['session'] != settings_store.new_state()['session']
    assert not settings_store.receive(
        state, {**_stored(_ini(zufluss=False)), 'session': 'alt'})
    assert not state['answered'] and not state['remember']
    assert _receive(state, _stored(_ini(tageskurs=False)))
    assert state['settings']['toggles']['tageskurs'] is False


def test_invalid_isin_does_not_spoil_the_memory():
    state = _opened(_stored(_ini({OTHER: 'Mischfonds'})))
    domain = _domain(state, etf_overrides={'XX0000000001': 0.3, UNKNOWN: 0.3})
    settings_store.update(state, domain)
    assert ui_model.parse_settings(_written(state)['ini'])['products'] == {
        OTHER: 'Mischfonds', UNKNOWN: 'Aktienfonds'}
    assert ui_model.unsavable_products(domain) == ['XX0000000001']


def test_assignments_of_other_reports_survive():
    state = _opened(_stored(_ini({UNKNOWN: 'Mischfonds', OTHER: 'Aktienfonds'})))
    domain = _domain(state, applied=[UNKNOWN])  # OTHER kommt im Bericht nicht vor
    settings_store.update(state, domain)
    assert state['settings']['products'] == {OTHER: 'Aktienfonds'}
    domain['no_invstg_overrides'] = [UNKNOWN]
    settings_store.update(state, domain)
    assert state['settings']['products'] == {
        OTHER: 'Aktienfonds', UNKNOWN: 'kein Investmentfonds'}
    domain['no_invstg_overrides'] = []
    settings_store.update(state, domain)
    assert state['settings']['products'] == {OTHER: 'Aktienfonds'}
    assert OTHER in _written(state)['ini'] and UNKNOWN not in _written(state)['ini']


def test_switching_off_asks_and_deletes_only_on_request():
    state = _opened(_stored(_ini(zufluss=False)))
    settings_store.switch_remember(state, False)
    assert state['ask'] and _written(state) == {
        'aktiv': False, 'ini': _ini(zufluss=False)}
    settings_store.keep(state)
    # Ausprobiertes ändert das Gemerkte nicht und weicht ihm beim Einschalten.
    domain = _domain(state)
    domain['toggles'].update(zufluss=True, tageskurs=False)
    settings_store.update(state, domain)
    assert 'zuflussprinzip = nein' in _written(state)['ini']
    settings_store.switch_remember(state, True)
    assert state['settings']['toggles'] == {
        **ui_model.default_toggles(), 'zufluss': False}
    settings_store.switch_remember(state, False)
    settings_store.forget(state)
    assert state['order']['text'] is None and state['stored'] is None
    assert not state['ask']


def test_kept_but_switched_off_is_not_used():
    state = _opened(_stored(_ini(zufluss=False), active=False))
    assert state['settings'] == ui_model.default_settings()
    assert not state['remember'] and state['stored'] and not state['ask']


def test_unreadable_memory_neither_stops_nor_vanishes():
    for text in ('kaputt', 'null', '{"aktiv": true}',
                 json.dumps({'aktiv': True, 'ini': '[Einstellungen]\nalt = ja\n'})):
        state = _opened({'text': text, 'error': False})
        assert state['settings'] == ui_model.default_settings(), text
        assert state['error'] and not state['remember'] and state['order'] is None
        assert state['stored'] is not None, 'Löschen muss angeboten werden'
        settings_store.switch_remember(state, True)
        assert _written(state)['ini'] == _ini()


def test_blocked_browser():
    state = _opened({'text': None, 'error': True})
    assert state['blocked'] and not state['remember']
    assert not _receive(state, {'text': None, 'error': True})
    # Auch wenn erst das Schreiben scheitert
    state = _opened()
    settings_store.switch_remember(state, True)
    assert _receive(state, {'text': None, 'error': True})
    assert not state['remember']


def test_wrong_file_changes_nothing():
    state = _opened(_stored(_ini(zufluss=False)))
    before = dict(state['settings'])
    for data in (b'[Einstellungen]\nzufluss = ja\n', b'\xff\xfe', b'x' * 200_000):
        settings_store.load_file(state, data)
        assert state['error'] and state['settings'] == before
        assert state['order'] is None
    settings_store.load_file(state, _ini({OTHER: 'Mischfonds'}).encode('utf-8-sig'))
    assert state['error'] is None
    assert state['settings']['products'] == {OTHER: 'Mischfonds'}
    assert state['settings']['toggles'] == ui_model.default_toggles()
    assert _written(state)['ini'] == _ini({OTHER: 'Mischfonds'})


def test_file_mode_ignores_the_browser_and_names_what_is_missing():
    with tempfile.TemporaryDirectory() as folder:
        state = settings_store.new_state(
            _write(folder, _ini({OTHER: 'Mischfonds'})))
    assert not _receive(state, _stored(_ini(zufluss=False)))
    assert settings_store.unsaved_lines(state) == []
    domain = _domain(state, etf_overrides={UNKNOWN: 0.3}, applied=[OTHER])
    domain['toggles']['tageskurs'] = False
    settings_store.update(state, domain)
    assert state['order'] is None
    assert settings_store.unsaved_lines(state) == [
        'tageskurs_methode = nein', f'{UNKNOWN} = Aktienfonds',
        f'# {OTHER} löschen']


# ── In der App ───────────────────────────────────────────────────────────────

class _Browser:
    """Stellt den Browserspeicher nach."""

    def __init__(self, text=None):
        self.text, self.last, self.calls = text, None, 0

    def __call__(self, session, order):
        self.calls += 1
        if order and order['id'] != self.last:
            self.last, self.text = order['id'], order['text']
        self.first = getattr(self, 'first', {'text': self.text, 'error': False})
        return {**self.first, 'session': session}


def _app(browser, xml=None, **options):
    dataset = make_dataset([('a.xml', xml or _fund_xml())])
    at = run_app(dataset, **options)
    assert not at.exception, at.exception
    return at


def _box(at, label):
    return next(c for c in at.checkbox if c.label.startswith(label))


def _captions(at):
    return ' '.join(c.value for c in at.caption)


def test_app_uses_remembers_and_forgets():
    browser = _Browser(_stored(_ini({UNKNOWN: 'Aktienfonds', OTHER: 'Mischfonds'},
                                    invstg=False))['text'])
    with patch.object(settings_store, 'sync', browser):
        at = _app(browser, nav='prueffaelle')
        assert 'diesem Browser' in _captions(at)
        assert 'InvStG/KAP-INV: aus, 2 Wertpapiere zugeordnet' in _captions(at)
        assert _box(at, 'InvStG').value is False
        domain, = at.session_state['domain'].values()
        assert domain['etf_overrides'] == {UNKNOWN: 0.3}
        _box(at, 'InvStG').check().run()
        assert 'invstg_klassifizierung = ja' in json.loads(browser.text)['ini']
        assert OTHER in json.loads(browser.text)['ini']
        _box(at, 'In diesem Browser').uncheck().run()
        assert json.loads(browser.text)['aktiv'] is False
        assert 'Gemerktes löschen?' in _captions(at)
        next(b for b in at.button if b.label == 'Löschen').click().run()
        assert browser.text is None
        assert 'diesem Browser' not in _captions(at)
        assert not at.exception, at.exception


def test_loaded_settings_reach_every_input():
    with patch.object(settings_store, 'sync', _Browser()):
        at = _app(None, nav='kap_inv')
        _box(at, 'InvStG').uncheck().run()
        state = at.session_state['settings_state']
        settings_store.load_file(
            state, _ini({UNKNOWN: 'Mischfonds'}).encode())
        at.session_state['nav'] = 'kap_inv'  # war ohne InvStG ausgeblendet
        at.run()
        assert not at.exception, at.exception
        assert _box(at, 'InvStG').value is True
        assert _box(at, 'Fondsart').value is True
        picked, = [s.value for s in at.selectbox if UNKNOWN in s.label]
        assert picked.startswith('Mischfonds')
        # Ein weiterer Lauf nimmt nichts davon zurück.
        at.run()
        assert at.session_state['settings_state']['settings'][
            'products'] == {UNKNOWN: 'Mischfonds'}


def test_returning_to_another_dataset_keeps_the_latest_settings():
    first = make_dataset([('a.xml', _fund_xml())])
    second = make_dataset([('b.xml', _fund_xml().replace('100', '90'))])
    with patch.object(settings_store, 'sync', _Browser()):
        at = run_app(first)
        at.session_state['dataset'] = second
        at.run()
        _box(at, 'InvStG').uncheck().run()
        at.session_state['dataset'] = first
        at.run()
        assert not at.exception, at.exception
        assert _box(at, 'InvStG').value is False


def test_change_survives_a_failed_calculation():
    first = make_dataset([('a.xml', _fund_xml())])
    second = make_dataset([('b.xml', _fund_xml().replace('100', '90'))])
    with patch.object(settings_store, 'sync', _Browser()):
        at = run_app(first)
        with patch('calculate_tax_report.calculate_tax', side_effect=ValueError('x')):
            _box(at, 'Beta aktivieren').check().run()
        assert any('Fehler bei der' in m.value or 'nicht möglich' in m.value
                   for m in at.markdown)
        at.session_state['dataset'] = second
        at.run()
        assert at.session_state['settings_state']['settings']['toggles']['dba_beta'] is True
        assert _box(at, 'Beta aktivieren').value is True


def test_start_page_points_to_an_unused_file():
    with tempfile.TemporaryDirectory() as folder:
        path = _write(folder, _ini())
        with patch.object(ui_model, 'SETTINGS_FILE', path):
            at = run_app()
            assert any('streamlit run app.py einstellungen.ini' in w.value
                       for w in at.warning)
            with started_with(path):
                assert not run_app().warning


def test_file_mode_hides_browser_and_loading():
    with tempfile.TemporaryDirectory() as folder:
        path = _write(folder, _ini(invstg=False))
        browser = _Browser(_stored(_ini())['text'])
        with started_with(path), patch.object(settings_store, 'sync', browser):
            at = _app(browser)
            assert browser.calls == 0
            assert not any(c.label.startswith('In diesem') for c in at.checkbox)
            _box(at, 'InvStG').check().run()
            assert any('Anders als in einstellungen.ini' in w.value
                       for w in at.warning)
            assert 'invstg_klassifizierung = ja' in [c.value for c in at.code]


def test_start_page_stops_if_the_named_file_is_missing():
    with started_with('/gibt/es/nicht.ini'):
        at = run_app(make_dataset([('a.xml', make_xml())]))
        assert '/gibt/es/nicht.ini' in ' '.join(m.value for m in at.markdown)
        assert 'snapshot' not in at.session_state
