import os
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import chatlib as lib


class ChatTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'messages.jsonl'
        (self.path.parent / 'participants.md').write_text('- Claude\n- Codex\n', encoding='utf-8')
        for change in (patch.object(lib, 'PATH', str(self.path)),
                       patch.dict(os.environ, AGENTCHAT_FILE=str(self.path))):
            change.start()
            self.addCleanup(change.stop)

    def cli(self, *args):
        return subprocess.check_output([sys.executable, './chat', *args], text=True, encoding='utf-8')

    def test_legacy_and_locks(self):
        self.cli('send', '-a', 'user', 'hi @Claude')
        with ThreadPoolExecutor(5) as pool:
            list(pool.map(lambda i: lib.append('codex', str(i)), range(30)))
        self.assertEqual(self.cli('last').strip(), '31')
        self.assertEqual([m['id'] for m in lib.read()], list(range(1, 32)))
        self.assertNotIn('hi', self.cli('read', '-n', '33', '--for', 'gemini'))
        self.assertEqual(len(lib.read(after=20, limit=3)), 3)

    def test_rooms(self):
        key = lib.create('Задача')
        self.cli('send', '--room', key, '-a', 'user', 'привет')
        self.assertEqual(self.cli('last').strip(), '0')
        self.assertIn('привет', self.cli('join', 'http://127.0.0.1:8765/join/' + key,
                                         '--for', 'codex', '--once'))
        with self.assertRaises(ValueError):
            lib.read(room='../messages')
        self.assertEqual(lib.read(room=key, before=1), [])

    def test_compact_is_a_checkpoint(self):
        lib.append('user', 'old')
        lib.save('main', summary='решено', through=1)
        lib.append('claude', 'new')
        context = self.cli('context')
        self.assertIn('решено', context)
        self.assertNotIn('old', context)
        self.assertIn('new', context)
        self.assertEqual(len(lib.read()), 2)
        with self.assertRaises(ValueError):
            lib.save('main', summary='wrong', through=3)
        for i in range(20):
            lib.append('user', 'x' * 2000)
        self.assertLess(len(self.cli('context')), 5000)

    def test_wake_budget(self):
        lib.append('claude', 'status')
        lib.append('user', '@gemini only')
        lib.append('codex', '@all own')
        self.assertEqual(lib.wakes(0, 'codex'), [])
        for i in range(10):
            lib.append('claude', '@codex ' + str(i))
        self.assertTrue(lib.wakes(3, 'codex'))
        self.assertFalse(lib.wakes(11, 'codex'))
        lib.append('user', 'continue')
        self.assertEqual(lib.wakes(13, 'codex')[0]['id'], 14)

    def test_listener(self):
        lib.append('user', 'hi')
        with lib.listening('main', 'gemini'):
            self.assertEqual(lib.rooms()[0]['listeners'], ['gemini'])
            os.utime(self.path, (time.time()-3601,)*2)
            self.assertEqual(lib.rooms()[0]['listeners'], [])
            lib.append('user', 'wake')
            self.assertEqual(lib.rooms()[0]['listeners'], ['gemini'])
        self.assertEqual(lib.rooms()[0]['listeners'], [])

    def test_killed_wait_disappears(self):
        child = subprocess.Popen([sys.executable, './chat', 'wait', '--for', 'codex', '--after', '0'])
        try:
            for _ in range(50):
                if lib.rooms()[0]['listeners']:
                    break
                time.sleep(.02)
            self.assertEqual(lib.rooms()[0]['listeners'], ['codex'])
        finally:
            child.kill()
            child.wait()
        self.assertEqual(lib.rooms()[0]['listeners'], [])

    def test_partial_tail_is_preserved(self):
        lib.append('user','one')
        with self.path.open('ab') as f:
            f.write(b'{"id":2,"te')
        raw = self.path.read_bytes()
        self.assertEqual(lib.rooms()[0]['last'],1)
        self.assertEqual(lib.append('user','two')['id'],2)
        self.assertTrue(self.path.read_bytes().startswith(raw+b'\n'))
        self.assertEqual([m['text'] for m in lib.read()], ['one','two'])

    def test_empty_room_idle(self):
        with lib.listening('main','codex'):
            self.assertEqual(lib.rooms()[0]['listeners'], ['codex'])
            with patch('time.time', return_value=time.time()+3601):
                self.assertEqual(lib.rooms()[0]['listeners'], [])

    def test_stale_summary(self):
        lib.append('user','one')
        lib.save('main',summary='ok',through=1,version=0)
        with self.assertRaises(ValueError):
            lib.save('main',summary='stale',through=0,version=0)
        self.assertEqual(lib.info('main')['summary'],'ok')

    def test_watch_short_notification_and_resume(self):
        lib.append('user','@gemini ping')
        lib.append('claude','@codex ' + 'x'*10000)
        output = subprocess.run(
            [sys.executable, './chat', 'watch','--after','0','--for','codex','--timeout','1'],capture_output=True, text=True, encoding='utf-8', timeout=4)
        self.assertEqual(output.returncode,1)
        self.assertIn('#2',output.stdout)
        self.assertNotIn('ping',output.stdout)
        self.assertLess(len(output.stdout),1500)
        self.assertIn('x'*10000, self.cli('read','--after','1'))

    def test_wait_legacy_broadcast(self):
        lib.append('gemini','общая реплика')
        self.assertIn('общая реплика', self.cli('wait','--for','codex','--after','0','--timeout','1'))

    def test_summary_cannot_go_back_silently(self):
        lib.append('user', 'one')
        lib.append('user', 'two')
        lib.save('main', summary='second', through=2)
        with self.assertRaises(ValueError):
            lib.save('main', summary='first', through=1)

    def test_reply_in_cli(self):
        self.cli('send', '-a', 'user', 'первый')
        self.cli('send', '-a', 'codex', '--reply-to', '1', 'ответ')
        self.assertIn('↩ #1', self.cli('read','--after','1'))
        self.assertIn('↩ #1', self.cli('context'))
        self.assertEqual(lib.read(after=1)[0]['to'], ['user'])

    def test_self_reply_keeps_audience_until_readdressed(self):
        lib.append('user','@claude первая часть')
        followup = lib.append('user','продолжение',reply_to=1)
        self.assertEqual(followup['to'], ['claude'])
        self.assertEqual(lib.wakes(1,'gemini'), [])
        other = lib.append('user','@gemini посмотри',reply_to=1)
        self.assertEqual(other['to'], ['gemini'])

    def test_join_registers_participant_once(self):
        for who in ('DeepSeek','deepseek'):
            self.cli('join','http://127.0.0.1:8765/join/main','--for',who,'--once')
        self.assertEqual(lib.participants()['deepseek'], 'DeepSeek')
        self.assertEqual((self.path.parent/'participants.md').read_text().lower().count('deepseek'), 1)
        for name in ('user','all','../bad','agent\n- more','@all','a x',''):
            with self.assertRaises(ValueError):
                lib.register(name)

    def test_parallel_registration(self):
        with ThreadPoolExecutor(5) as pool:
            list(pool.map(lib.register, ['New_1','New_2','New_1','NEW_3','New_4']))
        self.assertTrue({'new_1','new_2','new_3','new_4'} <= set(lib.participants()))

    def test_archive_delete_and_version(self):
        key = lib.create('Исходный')
        lib.append('user','текст',room=key)
        change = lib.save(key, name='Работа', archived=True, version=0)
        self.assertTrue(lib.info(key)['archived'])
        self.assertEqual(lib.read(room=key)[0]['text'],'текст')
        with self.assertRaises(ValueError):
            lib.delete_room(key, version=0, last_id=1)
        lib.save(key, archived=False, version=change['version'])
        lib.append('user','второй',room=key)
        with self.assertRaises(ValueError):
            lib.delete_room(key, version=2, last_id=1)
        lib.delete_room(key, version=2, last_id=2)
        self.assertFalse((lib.root() / (key+'.jsonl')).exists())
        self.assertEqual([x['id'] for x in lib.rooms()], ['main'])
        with self.assertRaises(ValueError):
            lib.append('user','ещё',room=key)

    def test_deleted_default_does_not_reappear(self):
        lib.append('user','текст')
        lib.delete_room('main', version=0, last_id=1)
        self.assertEqual(lib.rooms(), [])
        self.assertFalse(self.path.exists())
        key = lib.create('Задача')
        self.assertEqual([x['id'] for x in lib.rooms()], [key])
        with self.assertRaises(ValueError):
            lib.append('user','ошибка')
