import json
import os
import shlex
import sys
import threading
from http.client import HTTPConnection

import server
import test_chat
import unittest


class WebTest(unittest.TestCase):
    def setUp(self):
        test_chat.ChatTest.setUp(self)
        web = server.ThreadingHTTPServer(('127.0.0.1', 0), server.H)
        threading.Thread(target=web.serve_forever, kwargs={'poll_interval': .02}, daemon=True).start()
        self.addCleanup(web.server_close)
        self.addCleanup(web.shutdown)
        self.addr = web.server_address

    def request(self, path, body=None, code=200, **headers):
        conn = HTTPConnection(*self.addr, timeout=3)
        conn.request('GET' if body is None else 'POST', path,
                     None if body is None else json.dumps(body), {'Content-Type':'application/json', **headers})
        res = conn.getresponse()
        data = res.read().decode()
        self.assertEqual(res.status, code, data)
        return json.loads(data) if 'json' in res.getheader('Content-Type') else data

    def test_api(self):
        self.request('/api/messages', {'author':'user', 'text':'old'})
        key = self.request('/api/rooms', {'name':'Лаборатория'})['id']
        self.request('/api/messages?room='+key, {'text':'hi'})
        self.assertEqual(self.request('/api/messages')[0]['text'], 'old')
        self.assertEqual(self.request('/api/messages?room='+key)[0]['text'], 'hi')
        self.assertEqual(len(self.request('/api/rooms')), 2)
        command = next(line for line in self.request('/join/'+key).splitlines() if ' join ' in line)
        parts = [p.strip('"') for p in shlex.split(command, posix=os.name != 'nt')]
        if os.name == 'nt':
            self.assertEqual(parts[:3], [sys.executable, str(server.BASE/'chat'), 'join'])
        else:
            self.assertEqual(parts[:2], [str(server.BASE/'chat'), 'join'])
        self.request('/api/rooms/'+key, {'summary':'ready', 'through':1})
        self.assertEqual(self.request('/api/rooms/'+key)['summary'], 'ready')
        self.request('/api/messages?after=abc', code=400)
        self.request('/api/messages?room=../x', code=400)

    def test_local(self):
        self.request('/api/messages', {'text':'hi'}, 403, Origin='https://other.invalid')
        self.request('/api/rooms', code=403, Host='other.invalid')
        self.request('/api/messages', {'text':[]}, 400)
        self.assertEqual(self.request('/api/messages'), [])

    def test_mistral_invitation_and_routing(self):
        self.assertIn('mistral', self.request('/join/main'))
        msg = self.request('/api/messages', {'text':'@mistral @claude проверьте'})
        self.assertEqual(msg['to'], ['claude', 'mistral'])
        self.assertEqual(self.request('/api/messages?for=mistral'), [msg])
        self.assertEqual(self.request('/api/messages?for=gemini'), [])

    def test_reply_addresses_parent_and_preserves_text(self):
        parent = self.request('/api/messages', {'author':'claude', 'text':'@all ' + 'x'*500})
        reply = self.request('/api/messages', {'text':'Согласен. @gemini', 'reply_to':parent['id']})
        self.assertEqual(reply['reply']['id'], parent['id'])
        self.assertEqual(reply['reply']['author'], 'claude')
        self.assertLessEqual(len(reply['reply']['text']), 120)
        self.assertEqual(reply['text'], 'Согласен. @gemini')
        self.assertEqual(reply['to'], ['claude', 'gemini'])
        self.assertEqual(self.request('/api/messages?after=1&for=codex'), [])

    def test_reply_must_exist_in_room(self):
        key = self.request('/api/rooms', {'name':'Другое'})['id']
        self.request('/api/messages', {'text':'один'})
        for value in (1, True, 0, '1', -1):
            self.request('/api/messages?room='+key, {'text':'тест','reply_to':value}, 400)
        self.assertEqual(self.request('/api/messages?room='+key), [])

    def test_room_actions_and_roster(self):
        key = self.request('/api/rooms', {'name':'Пример'})['id']
        url = '/api/rooms/'+key
        self.request(url,{'archived':True,'version':0})
        state = self.request('/api/rooms?roster=1')
        self.assertIn('claude',state['agents'])
        self.assertTrue(next(x for x in state['rooms'] if x['id']==key)['archived'])
        self.request(url,{'archived':False,'version':1})
        self.request(url+'/delete',{},400)
        self.request(url+'/delete',{'version':2,'last_id':0},403,Origin='https://other.invalid')
        self.request(url+'/delete',{'version':2,'last_id':0})
        self.request(url,code=400)
        self.request('/join/'+key,code=400)

    def upload(self, key, blobs, code=200, **extra):
        data = {'text': '', 'files': [{'name': name, 'size': len(blob)} for name, blob in blobs], **extra}
        body = json.dumps(data).encode()+b'\n'+b''.join(blob for _,blob in blobs)
        conn = HTTPConnection(*self.addr, timeout=5)
        conn.request('POST','/api/messages?room='+key,body,{'Content-Type':'application/octet-stream'})
        res = conn.getresponse()
        payload = json.loads(res.read())
        self.assertEqual(res.status,code,payload)
        return payload

    def test_file_message(self):
        from pathlib import Path
        key = self.request('/api/rooms', {'name':'Файлы'})['id']
        blobs = [('../скрин @all.png', b'\x00\n\xff'*100000), ('скрин @all.png', b'different')]
        message = self.upload(key,blobs,text='@claude тест'+'x'*5000)
        self.assertEqual(message['to'], ['claude'])
        self.assertEqual(len(message['files']), 2)
        paths = [Path(f['path']) for f in message['files']]
        context = test_chat.ChatTest.cli(self,'context','--room',key)
        for path, (_,data) in zip(paths,blobs):
            self.assertIn(str(path), context)
            self.assertEqual(path.parent, self.path.parent/'attachments')
            self.assertEqual(path.suffix,'.png')
            self.assertEqual(path.read_bytes(),data)
            self.assertIn(str(path), message['text'])
            self.assertIn(str(path), test_chat.ChatTest.cli(self,'read','--room',key))
        other = self.upload('main',[('image.png',b'hello')])
        self.assertIn(other['files'][0]['path'],test_chat.ChatTest.cli(self,'context'))
        self.request('/api/rooms/'+key,{'archived':True})
        self.assertTrue(all(p.exists() for p in paths))
        self.request('/api/rooms/'+key+'/delete',{'version':1,'last_id':1})
        self.assertTrue(all(not p.exists() for p in paths))
        self.assertTrue(Path(other['files'][0]['path']).exists())

    def test_reject_bad_upload(self):
        for files in ([],[{'name':'abc','size':52_428_801}],[{'name':'abc','size':-1}],
                      [{'name':'wrong','size':99}],[{'name':None,'size':1}],['abc']):
            self.upload('main',[('a',b'1')],400,files=files)
        self.upload('main',[('a',b'1')],400,reply_to=777)
        self.upload('000000000000',[('x',b'1')],400)
        self.assertEqual(list((self.path.parent/'attachments').glob('*')),[])
        self.assertEqual(self.request('/api/messages'),[])

    def test_windows_invitation_uses_python_executable(self):
        from unittest.mock import patch
        with patch.object(server, 'os') as mock_os:
            mock_os.name = 'nt'
            text = server.invitation('main', 'http://127.0.0.1:8765')
        self.assertIn(server.sys.executable, text)
        self.assertIn('chat', text)

    def test_file_limits(self):
        import io
        lib = server.lib
        for size in (lib.FILE_LIMIT+1, -1):
            with self.assertRaises(ValueError):
                lib.upload('main', {'text':'', 'files':[{'name':'large','size':size}]}, None, size)
        with self.assertRaises(ValueError):
            lib.upload('main', {'text':'', 'files':[{'name':'broken','size':1000}]}, io.BytesIO(b'x'), 1000)
        self.assertEqual(list((self.path.parent/'attachments').glob('*')),[])
        self.assertEqual(self.request('/api/messages'),[])
