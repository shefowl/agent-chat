import json
import re
import subprocess
import threading
import unittest
from http.client import HTTPConnection
from pathlib import Path

import chatlib as lib
import server
import test_chat

BASE = Path(__file__).resolve().parent
LOCALES_DIR = BASE / 'locales'
EXPECTED_LOCALES = [
    'ru', 'en', 'de', 'fr', 'es', 'it', 'pl', 'zh-Hans', 'zh-Hant', 'ja', 'ko', 'hi',
    'pt-BR', 'pt-PT', 'nl', 'tr', 'uk', 'cs', 'sv', 'id', 'vi',
    'nb', 'da', 'fi', 'is',
    'ro', 'hu', 'el', 'bg', 'sk', 'hr', 'sr', 'sl', 'lt', 'lv', 'et', 'ca',
    'ar', 'he',
]
RTL_LOCALES = {'ar', 'he'}
PLACEHOLDER_RE = re.compile(r'\{(\w+)\}')
CYRILLIC_RE = re.compile(r'[\u0400-\u04FF]')


def load_json_no_duplicates(path):
    def check_dups(pairs):
        seen = {}
        for k, v in pairs:
            if k in seen:
                raise AssertionError(f'Duplicate key {k!r} in {path}')
            seen[k] = v
        return seen

    return json.loads(path.read_text(encoding='utf-8'), object_pairs_hook=check_dups)


def placeholders(text):
    return set(PLACEHOLDER_RE.findall(text))


class I18nCatalogTest(unittest.TestCase):
    def test_languages_manifest(self):
        manifest = load_json_no_duplicates(LOCALES_DIR / 'languages.json')
        self.assertIsInstance(manifest, list)
        codes = [entry['code'] for entry in manifest]
        self.assertEqual(len(codes), len(set(codes)), 'Duplicate codes in languages.json')
        self.assertEqual(codes, EXPECTED_LOCALES)
        for entry in manifest:
            self.assertTrue(entry['name'].strip())
            # No regional indicator flag emoji (U+1F1E6..U+1F1FF).
            self.assertFalse(any(0x1F1E6 <= ord(ch) <= 0x1F1FF for ch in entry['name']),
                             f'Flag found in {entry}')
            if entry['code'] in RTL_LOCALES:
                self.assertEqual(entry.get('dir'), 'rtl', f'Expected dir=rtl for {entry}')
            else:
                self.assertIn(entry.get('dir'), (None, 'ltr'), f'Unexpected dir for {entry}')

    def test_all_locales_match_english_keys_and_placeholders(self):
        en = load_json_no_duplicates(LOCALES_DIR / 'en.json')
        self.assertGreater(len(en), 90)
        for code in EXPECTED_LOCALES:
            path = LOCALES_DIR / f'{code}.json'
            self.assertTrue(path.is_file(), f'Missing locale file: {path}')
            data = load_json_no_duplicates(path)
            self.assertEqual(set(data.keys()), set(en.keys()), f'Key mismatch in {code}.json')
            for key, value in data.items():
                self.assertIsInstance(value, str, f'Non-string {key} in {code}.json')
                self.assertTrue(value.strip(), f'Empty translation {key} in {code}.json')
                self.assertEqual(
                    placeholders(value),
                    placeholders(en[key]),
                    f'Placeholder mismatch for {key} in {code}.json: {value!r} vs {en[key]!r}',
                )

    def test_static_markup_and_js_hygiene(self):
        en = load_json_no_duplicates(LOCALES_DIR / 'en.json')
        html = (BASE / 'index.html').read_text(encoding='utf-8')
        js = (BASE / 'app.js').read_text(encoding='utf-8')

        self.assertIsNone(CYRILLIC_RE.search(html), 'Found Cyrillic characters in index.html')
        self.assertIsNone(CYRILLIC_RE.search(js), 'Found Cyrillic characters in app.js')
        self.assertNotIn('innerHTML', js, 'innerHTML must not be used in app.js')

        html_keys = set(re.findall(r'data-i18n(?:-(?:title|aria|placeholder))?="([^"]+)"', html))
        self.assertTrue(html_keys, 'No data-i18n keys found in index.html')
        for key in html_keys:
            self.assertIn(key, en, f'Missing HTML i18n key in en.json: {key}')

        js_keys = set(re.findall(r"\bt\('([^']+)'\s*[,)]", js))
        self.assertTrue(js_keys, 'No t() keys found in app.js')
        for key in js_keys:
            self.assertIn(key, en, f'Missing JS i18n key in en.json: {key}')

    def test_js_helpers_via_node(self):
        script = r"""
const assert = require('assert');
const i18n = require('./app.js');
const supported = [
  'ru','en','de','fr','es','it','pl','zh-Hans','zh-Hant','ja','ko','hi',
  'pt-BR','pt-PT','nl','tr','uk','cs','sv','id','vi',
  'nb','da','fi','is',
  'ro','hu','el','bg','sk','hr','sr','sl','lt','lv','et','ca',
  'ar','he'
];

assert.strictEqual(i18n.resolveLocale(['zh-TW'], supported), 'zh-Hant');
assert.strictEqual(i18n.resolveLocale(['zh-HK'], supported), 'zh-Hant');
assert.strictEqual(i18n.resolveLocale(['zh-MO'], supported), 'zh-Hant');
assert.strictEqual(i18n.resolveLocale(['zh-Hant-SG'], supported), 'zh-Hant');
assert.strictEqual(i18n.resolveLocale(['zh-CN'], supported), 'zh-Hans');
assert.strictEqual(i18n.resolveLocale(['zh-SG'], supported), 'zh-Hans');
assert.strictEqual(i18n.resolveLocale(['zh'], supported), 'zh-Hans');
assert.strictEqual(i18n.resolveLocale(['zh-Hans-TW'], supported), 'zh-Hans');
assert.strictEqual(i18n.resolveLocale(['pt-BR'], supported), 'pt-BR');
assert.strictEqual(i18n.resolveLocale(['pt-PT'], supported), 'pt-PT');
assert.strictEqual(i18n.resolveLocale(['pt'], supported), 'pt-BR');
assert.strictEqual(i18n.resolveLocale(['pt-AO'], supported), 'pt-PT');
assert.strictEqual(i18n.resolveLocale(['no'], supported), 'nb');
assert.strictEqual(i18n.resolveLocale(['nb-NO'], supported), 'nb');
assert.strictEqual(i18n.resolveLocale(['nn'], supported), 'nb');
assert.strictEqual(i18n.resolveLocale(['da-DK'], supported), 'da');
assert.strictEqual(i18n.resolveLocale(['sv-SE'], supported), 'sv');
assert.strictEqual(i18n.resolveLocale(['fi-FI'], supported), 'fi');
assert.strictEqual(i18n.resolveLocale(['is-IS'], supported), 'is');
assert.strictEqual(i18n.resolveLocale(['uk-UA'], supported), 'uk');
assert.strictEqual(i18n.resolveLocale(['he-IL'], supported), 'he');
assert.strictEqual(i18n.resolveLocale(['iw'], supported), 'he');
assert.strictEqual(i18n.resolveLocale(['ar-SA'], supported), 'ar');
assert.strictEqual(i18n.resolveLocale(['ar-EG'], supported), 'ar');
assert.strictEqual(i18n.resolveLocale(['in'], supported), 'id');
assert.strictEqual(i18n.resolveLocale(['id-ID'], supported), 'id');
assert.strictEqual(i18n.resolveLocale(['de-AT'], supported), 'de');
assert.strictEqual(i18n.resolveLocale(['es-MX', 'fr'], supported), 'es');
assert.strictEqual(i18n.resolveLocale(['cy', 'pl-PL'], supported), 'pl');
assert.strictEqual(i18n.resolveLocale(['cy', 'mt'], supported), 'en');
assert.strictEqual(i18n.resolveLocale([], supported), 'en');

const manifest = require('./locales/languages.json');
assert.strictEqual(i18n.localeDir('ar', manifest), 'rtl');
assert.strictEqual(i18n.localeDir('he', manifest), 'rtl');
assert.strictEqual(i18n.localeDir('en', manifest), 'ltr');
assert.strictEqual(i18n.localeDir('ru', manifest), 'ltr');
assert.strictEqual(i18n.localeDir('sv', manifest), 'ltr');
assert.strictEqual(i18n.localeDir('ja', manifest), 'ltr');

assert.strictEqual(i18n.pickInitialLocale('ja', ['de-DE'], supported), 'ja');
assert.strictEqual(i18n.pickInitialLocale('invalid-lang', ['de-DE'], supported), 'de');
assert.strictEqual(i18n.pickInitialLocale(null, ['xx-YY'], supported), 'en');

assert.strictEqual(i18n.interpolate('Hello {a} {b}', {a: '{b}', b: 'world'}), 'Hello {b} world');

const tr = i18n.createTranslator({'a': 'A-local', 'empty': ''}, {'a': 'A-en', 'b': 'B-en {n}', 'empty': 'Fallback', 'error.unknown': 'Unknown error', 'error.network': 'Network error', 'error.room_not_found': 'Chat missing'});
assert.strictEqual(tr.t('a'), 'A-local');
assert.strictEqual(tr.t('b', {n: 3}), 'B-en 3');
assert.strictEqual(tr.t('empty'), 'Fallback');
assert.strictEqual(tr.t('missing.key'), 'missing.key');

assert.strictEqual(i18n.formatApiError(new i18n.ApiError('Server msg', 'room_not_found'), tr), 'Chat missing');
assert.strictEqual(i18n.formatApiError(new i18n.ApiError('Server msg', 'some_future_code'), tr), 'Unknown error');
const netErr = new TypeError('Failed to fetch');
assert.strictEqual(i18n.formatApiError(netErr, tr), 'Network error');

assert.strictEqual(i18n.shouldSendOnEnter({key: 'Enter', shiftKey: false, isComposing: false, keyCode: 13}, {composing: false, compositionEndedAt: -1000, now: 500}), true);
assert.strictEqual(i18n.shouldSendOnEnter({key: 'Enter', shiftKey: true, isComposing: false, keyCode: 13}, {composing: false, compositionEndedAt: -1000, now: 500}), false);
assert.strictEqual(i18n.shouldSendOnEnter({key: 'Enter', shiftKey: false, isComposing: true, keyCode: 13}, {composing: false, compositionEndedAt: -1000, now: 500}), false);
assert.strictEqual(i18n.shouldSendOnEnter({key: 'Enter', shiftKey: false, isComposing: false, keyCode: 229}, {composing: false, compositionEndedAt: -1000, now: 500}), false);
assert.strictEqual(i18n.shouldSendOnEnter({key: 'Enter', shiftKey: false, isComposing: false, keyCode: 13}, {composing: true, compositionEndedAt: -1000, now: 500}), false);
assert.strictEqual(i18n.shouldSendOnEnter({key: 'Enter', shiftKey: false, isComposing: false, keyCode: 13}, {composing: false, compositionEndedAt: 490, now: 500}), false);
assert.strictEqual(i18n.shouldSendOnEnter({key: 'Enter', shiftKey: false, isComposing: false, keyCode: 13}, {composing: false, compositionEndedAt: 400, now: 500}), true);
console.log('OK');
"""
        proc = subprocess.run(['node', '-e', script], cwd=BASE, capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(proc.returncode, 0, f'node failed:\nSTDOUT:{proc.stdout}\nSTDERR:{proc.stderr}')
        self.assertEqual(proc.stdout.strip(), 'OK')


class I18nServerTest(unittest.TestCase):
    def setUp(self):
        test_chat.ChatTest.setUp(self)
        web = server.ThreadingHTTPServer(('127.0.0.1', 0), server.H)
        threading.Thread(target=web.serve_forever, kwargs={'poll_interval': .02}, daemon=True).start()
        self.addCleanup(web.server_close)
        self.addCleanup(web.shutdown)
        self.addr = web.server_address
        self.en = load_json_no_duplicates(LOCALES_DIR / 'en.json')

    def request(self, path, body=None, code=200, **headers):
        conn = HTTPConnection(*self.addr, timeout=3)
        conn.request('GET' if body is None else 'POST', path,
                     None if body is None else json.dumps(body), {'Content-Type': 'application/json', **headers})
        res = conn.getresponse()
        data = res.read().decode('utf-8')
        self.assertEqual(res.status, code, data)
        return json.loads(data) if 'json' in (res.getheader('Content-Type') or '') else data

    def assertStructuredError(self, payload, expected_code):
        self.assertIn('error', payload)
        self.assertTrue(payload['error'])
        self.assertEqual(payload.get('code'), expected_code, payload)
        self.assertIsInstance(payload.get('params'), dict)
        key = 'error.' + expected_code
        self.assertIn(key, self.en, f'Error code {expected_code!r} missing from en.json')
        needed = placeholders(self.en[key])
        self.assertTrue(needed <= set(payload['params'].keys()),
                        f'Missing params for {expected_code}: need {needed}, got {payload["params"]}')

    def test_locale_serving_and_allowlist(self):
        manifest = self.request('/locales/languages.json')
        self.assertEqual([e['code'] for e in manifest], EXPECTED_LOCALES)
        for code in EXPECTED_LOCALES:
            payload = self.request(f'/locales/{code}.json')
            self.assertEqual(set(payload.keys()), set(self.en.keys()))
        for bad in ('/locales/xx.json', '/locales/../server.py', '/locales/en.json.bak', '/locales/%2e%2e/server.py'):
            self.assertStructuredError(self.request(bad, code=404), 'not_found')

    def test_default_name_flag_lifecycle(self):
        main = self.request('/api/rooms/main')
        self.assertTrue(main.get('default_name'))
        # Archiving does not clear default_name.
        self.request('/api/rooms/main', {'archived': True, 'version': 0})
        self.assertTrue(self.request('/api/rooms/main').get('default_name'))
        # Explicit rename clears default_name even if set to the default English text.
        self.request('/api/rooms/main', {'name': 'General chat', 'version': 1})
        self.assertNotIn('default_name', self.request('/api/rooms/main'))
        # Newly created rooms never have default_name.
        key = self.request('/api/rooms', {'name': 'General chat'})['id']
        self.assertNotIn('default_name', self.request('/api/rooms/' + key))

    def test_structured_error_codes(self):
        self.assertStructuredError(
            self.request('/api/rooms', code=403, Host='other.invalid'), 'local_only')
        self.assertStructuredError(
            self.request('/api/nonexistent', code=404), 'not_found')
        self.assertStructuredError(
            self.request('/api/messages?room=../x', code=400), 'invalid_room_id')
        self.assertStructuredError(
            self.request('/api/rooms/000000000000', code=400), 'room_not_found')
        self.assertStructuredError(
            self.request('/api/rooms', {'name': '   '}, code=400), 'invalid_room_name')
        self.assertStructuredError(
            self.request('/api/messages', {'text': ''}, code=400), 'empty_message')
        self.assertStructuredError(
            self.request('/api/messages', {'text': []}, code=400), 'invalid_message_fields')
        self.assertStructuredError(
            self.request('/api/messages', {'text': 'hi', 'reply_to': 0}, code=400), 'invalid_reply_id')
        self.assertStructuredError(
            self.request('/api/messages', {'text': 'hi', 'reply_to': 999}, code=400), 'reply_target_not_found')
        key = self.request('/api/rooms', {'name': 'Conflict'})['id']
        self.assertStructuredError(
            self.request('/api/rooms/' + key, {'name': 'New', 'version': 99}, code=400), 'room_conflict')
        self.assertStructuredError(
            self.request('/api/rooms/' + key + '/delete', {'version': 99, 'last_id': 0}, code=400), 'delete_room_conflict')
        # Upload validation errors.
        conn = HTTPConnection(*self.addr, timeout=5)
        body = json.dumps({'text': '', 'files': [{'name': 'big.bin', 'size': lib.FILE_LIMIT + 1}]}).encode() + b'\n'
        conn.request('POST', '/api/messages?room=main', body, {'Content-Type': 'application/octet-stream'})
        res = conn.getresponse()
        self.assertEqual(res.status, 400)
        self.assertStructuredError(json.loads(res.read().decode('utf-8')), 'file_too_large')
