"""Woher die Einstellungen kommen und wohin sie gehen.

Es gilt immer genau eine Quelle: die beim Start genannte Datei, der
Browserspeicher oder nur die laufende Sitzung. Gemischt wird nie.

Der Zustand ist ein dict im session_state; alle Funktionen außer ``sync``
arbeiten ohne Streamlit. ``epoch`` steigt, wenn die Einstellungen als Ganzes
ersetzt werden: Die Oberfläche baut ihre Eingaben dann neu auf.
"""

import json
import os
import uuid

import streamlit.components.v1 as components

import ui_model

FILE_NAME = 'einstellungen.ini'
MAX_FILE_BYTES = 100_000
_component = components.declare_component(
    'ibkr_browser_store', path=os.path.join(
        os.path.dirname(os.path.abspath(__file__)), 'assets', 'browser_store'))


def sync(session, order):
    """Auftrag an den Browser geben; liefert dessen Stand beim Öffnen.

    None, solange der Browser noch nicht geantwortet hat. ``session`` sagt ihm,
    wann er es mit einer neu gestarteten App zu tun hat.
    """
    return _component(session=session, order=order, key='_ui_browser_store', default=None)


def file_from_arguments(argv):
    """Pfad aus ``streamlit run app.py einstellungen.ini`` oder None."""
    if not argv or os.path.basename(argv[0]) != 'app.py' or len(argv) == 1:
        return None
    if len(argv) > 2 or not argv[1].lower().endswith('.ini'):
        raise ui_model.SettingsError(
            'Beim Start darf nach app.py nur eine Datei mit der Endung .ini '
            f'stehen, zum Beispiel: streamlit run app.py {FILE_NAME}')
    return argv[1]


def new_state(path=None):
    """Anfangszustand; mit ``path`` gilt nur diese Datei."""
    settings = ui_model.load_settings(path) if path else ui_model.default_settings()
    return {
        'session': uuid.uuid4().hex,
        'path': path, 'settings': settings, 'file_settings': settings if path else None,
        'remember': False,  # Merken eingeschaltet
        'stored': None,     # Text im Browser
        'answered': False,  # Der Browser hat seinen Stand gemeldet
        'blocked': False,   # Der Browser erlaubt kein Speichern
        'ask': False,       # Frage nach Behalten oder Löschen offen
        'error': None, 'order': None, 'epoch': 0,
    }


def _replace(state, settings):
    state['settings'] = settings
    state['epoch'] += 1


def _write(state, text):
    state['stored'] = text
    payload = None if text is None else json.dumps(
        {'aktiv': state['remember'], 'ini': text}, ensure_ascii=False)
    number = state['order']['id'] + 1 if state['order'] else 1
    state['order'] = {'id': number, 'text': payload}


def receive(state, answer):
    """Antwort des Browsers übernehmen. True, wenn sich etwas geändert hat."""
    if state['path'] or not answer:
        return False
    if answer.get('session') != state['session']:
        # Nach einem Neustart der App meldet ein offener Tab zuerst noch den
        # Stand, den er beim Öffnen gelesen hat.
        return False
    if answer.get('error'):
        changed = not state['blocked']
        state.update(answered=True, blocked=True, remember=False, ask=False)
        return changed
    if state['answered']:
        return False
    state['answered'] = True
    if answer.get('text') is None:
        return True
    try:
        stored = json.loads(answer['text'])
        state['stored'] = str(stored['ini'])
        settings = ui_model.parse_settings(state['stored'])
    except (ValueError, KeyError, TypeError):
        broken = 'Der Eintrag ist beschädigt.'
    except ui_model.SettingsError as exc:
        broken = str(exc)
    else:
        if stored.get('aktiv') is True:
            state['remember'] = True
            _replace(state, settings)
        return True
    state['stored'] = state['stored'] or ''
    state['error'] = ('Die im Browser gemerkten Einstellungen sind nicht '
                      f'lesbar und werden nicht benutzt: {broken}')
    return True


def switch_remember(state, wanted):
    """Merken ein- oder ausschalten; Ausschalten löscht nichts."""
    state['remember'], state['error'] = wanted, None
    if not wanted:
        state['ask'] = state['stored'] is not None
        _write(state, state['stored'])
        return
    state['ask'] = False
    if state['stored']:
        try:
            _replace(state, ui_model.parse_settings(state['stored']))
        except ui_model.SettingsError:
            # Unlesbar Gemerktes ersetzt der jetzige Stand.
            state['stored'] = None
    _write(state, state['stored'] or ui_model.settings_text(state['settings']))


def keep(state):
    state['ask'] = False


def forget(state):
    state.update(remember=False, ask=False, error=None)
    _write(state, None)


def load_file(state, data):
    """Hochgeladene Datei anwenden; bei einem Fehler bleibt alles, wie es ist."""
    try:
        if len(data) > MAX_FILE_BYTES:
            raise ui_model.SettingsError('Die Datei ist zu groß.')
        settings = ui_model.parse_settings(ui_model.decode_settings(data))
    except ui_model.SettingsError as exc:
        state['error'] = f'Die Datei wurde nicht geladen: {exc}'
        return
    state['error'] = None
    _replace(state, settings)
    if state['remember']:
        _write(state, ui_model.settings_text(settings))


def update(state, domain):
    """Änderungen aus der Oberfläche übernehmen.

    Der Bericht kennt nur seine eigenen Wertpapiere. Zuordnungen anderer Jahre
    und Konten bleiben deshalb stehen; weg fällt nur, was hier galt und
    abgewählt wurde.
    """
    current = ui_model.domain_products(domain)
    removed = set(domain['products_applied']) - set(current)
    domain['products_applied'] = sorted(current)
    settings = {
        'toggles': {**state['settings']['toggles'], **domain['toggles']},
        'products': {**{isin: kind for isin, kind in state['settings']['products'].items()
                        if isin not in removed}, **current}}
    if settings == state['settings']:
        return
    state['settings'] = settings
    if state['remember']:
        _write(state, ui_model.settings_text(settings))


def source_name(state):
    if state['path']:
        return os.path.basename(state['path'])
    return 'diesem Browser' if state['remember'] else None


def unsaved_lines(state):
    """Was von der beim Start genannten Datei abweicht, als Zeilen zum Kopieren."""
    if not state['path']:
        return []
    saved, now = state['file_settings'], state['settings']
    lines = [line for key, line in ui_model.toggle_setting_lines(now['toggles']).items()
             if now['toggles'][key] != saved['toggles'][key]]
    for isin in sorted(set(saved['products']) | set(now['products'])):
        kind = now['products'].get(isin)
        if kind != saved['products'].get(isin):
            lines.append(f'{isin} = {kind}' if kind else f'# {isin} löschen')
    return lines
