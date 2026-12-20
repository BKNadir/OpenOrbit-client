"""The OpenOrbit client's own parts: settings (config.py), the installed game clients (client.installed / find), a play from start to end
(play.Play with a stand-in server, relay and game client), a server on this computer (no relay), the UI's API (main.api)."""
import json, os, sys, tempfile, threading, time, unittest
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = tempfile.mkdtemp(prefix='ooc_app_')
os.environ['OOC_DATA'] = os.path.join(DATA, 'data')
sys.path.insert(0, os.path.join(ROOT, 'app'))

import client as IST        # noqa: E402
import config as C          # noqa: E402
import paths as PTH         # noqa: E402
import play as PL           # noqa: E402
from remote import RemoteError   # noqa: E402


def game_folder(root, version):
    d = os.path.join(root, 'DarkOrbit_Version%s' % version)
    os.makedirs(os.path.join(d, 'DarkOrbit_Data'), exist_ok=True)
    open(os.path.join(d, 'DarkOrbit.exe'), 'wb').close()
    return d


class Settings(unittest.TestCase):
    def test_clean_and_saved(self):
        c = C.Config(os.path.join(DATA, 'cfg', 'config.json'))
        self.assertEqual((c.get('lang'), c.get('servers'), c.get('window_mode')), ('fr', [], 'windowed'))
        c.update({'servers': [{'address': ' a.example '}, {'address': ''}, 'x'], 'window_mode': 'nope', 'width': '1', 'unknown': 1})
        c2 = C.Config(c.path)
        self.assertEqual(c2.get('servers'), [{'address': 'a.example', 'name': ''}])
        self.assertEqual((c2.get('window_mode'), c2.get('width')), ('windowed', 1440))


class Installed(unittest.TestCase):
    def test_versions_and_a_neighbour_openorbit(self):
        os.makedirs(PTH.CLIENTS, exist_ok=True)
        with patch.object(IST, 'version_of', lambda d: d.rsplit('Version', 1)[1]):
            game_folder(PTH.CLIENTS, '1.1.119')
            game_folder(PTH.CLIENTS, '1.1.120')
            os.makedirs(os.path.join(PTH.CLIENTS, 'DarkOrbit_Version1.1.121'))           # no exe: not a client
            self.assertEqual([c['version'] for c in IST.installed()], ['1.1.120', '1.1.119'])
            self.assertTrue(IST.find('1.1.119').endswith('DarkOrbit_Version1.1.119'))
            self.assertIsNone(IST.find('1.1.200'))
            neighbour = os.path.join(os.path.dirname(PTH.ROOT), 'OpenOrbit')          # vibecoding\OpenOrbit next to this one
            with patch.object(PTH, 'ROOT', os.path.join(DATA, 'vibecoding', 'OpenOrbit-client')):
                game_folder(os.path.join(DATA, 'vibecoding', 'OpenOrbit'), '1.1.122')
                self.assertEqual(IST.installed()[0]['version'], '1.1.122')
            self.assertFalse(os.path.exists(os.path.join(neighbour, 'DarkOrbit_Version1.1.122')))
        self.assertEqual(IST.url('1.1.120'), 'https://alicdn-oss-prod.darkorbit.com/release/archive/DarkOrbit_Version1.1.120.zip')


class FakeServer:
    def __init__(self, address, host='game.example'):
        self.address, self.host, self.port, self.tls, self.base = address, host, 443, True, 'https://' + host
        self.calls = []

    def info(self):
        return {'client_version': '1.1.120', 'plugin': '', 'protocol': 1, 'name': 'T', 'password': False}

    def join(self, save, password='', auto_login=None):
        self.calls.append(('join', save))
        return {'session': 'S' * 24, 'uid': 5}

    def leave(self, session):
        self.calls.append(('leave', session))
        return {}


class FakeRelay:
    made = []

    def __init__(self, server, log=print, busy=()):
        self.started = self.stopped = False
        self._busy = list(FakeRelay.busy_ports)
        FakeRelay.made.append(self)

    def busy(self):
        return self._busy

    def start(self):
        self.started = True

    def stop(self):
        self.stopped = True


class Proc:
    def __init__(self):
        self.done = threading.Event()

    def wait(self):
        self.done.wait(5)
        return 0

    def poll(self):
        return 0 if self.done.is_set() else None


class Playing(unittest.TestCase):
    def run_play(self, host='game.example', busy=()):
        FakeRelay.made, FakeRelay.busy_ports = [], busy
        srv = FakeServer('x', host)
        proc, launched = Proc(), []
        cfg = C.Config(os.path.join(DATA, 'cfg2', 'config.json'))
        p = PL.Play(cfg, log=lambda *a: None)
        with patch.object(PL, 'Server', lambda a, token=None: srv), patch.object(PL, 'Relay', FakeRelay), \
                patch.object(PL.IST, 'find', lambda v: '/games/DarkOrbit_Version' + v), \
                patch.object(PL.IST, 'command', lambda cfg, folder, log, session=None: (launched.append((folder, session)) or (['g'], {}))), \
                patch.object(PL.PR, 'open_client', lambda *a: proc):
            p.start('x', 'mdluffy')
            for _ in range(100):
                if p.state()['playing']:
                    break
                time.sleep(0.02)
            st = p.state()
            if st['playing']:
                with self.assertRaises(RemoteError):
                    p.start('x', 'other')                               # one play at a time
            proc.done.set()
            for _ in range(100):
                if not p.state()['running']:
                    break
                time.sleep(0.02)
        return p, srv, launched, st

    def test_a_play(self):
        p, srv, launched, st = self.run_play()
        self.assertTrue(st['playing'] and st['menus'])                  # the game menus while the save is joined
        self.assertEqual(launched, [('/games/DarkOrbit_Version1.1.120', 'S' * 24)])     # the server's version, its session
        self.assertEqual(srv.calls, [('join', 'mdluffy'), ('leave', 'S' * 24)])        # the save is released when the game closes
        r = FakeRelay.made[-1]
        self.assertTrue(r.started and r.stopped)
        self.assertFalse(p.state()['running'] or p.state()['menus'])
        self.assertIsNone(p.game)

    def test_busy_ports(self):
        p, srv, launched, st = self.run_play(busy=[8081])            # a remote server and the local ports taken: no play
        self.assertIn('8081', p.state()['error'])
        self.assertEqual((srv.calls, launched), ([], []))

    def test_server_on_this_computer(self):
        p, srv, launched, st = self.run_play(host='127.0.0.1', busy=[8081, 8090])     # its own ports: no relay needed
        self.assertTrue(st['playing'])
        self.assertFalse(FakeRelay.made[-1].started)
        self.assertEqual(srv.calls[0], ('join', 'mdluffy'))

    def test_local_server(self):
        self.assertTrue(PL.local_server('localhost') and PL.local_server('127.0.0.1'))
        self.assertFalse(PL.local_server('203.0.113.9'))


class Api(unittest.TestCase):
    def test_state_and_config(self):
        import main as M
        st = M.api('/api/state', {})
        self.assertEqual(st['play']['running'], False)
        self.assertIn('fr', [l['code'] for l in st['languages']])
        self.assertTrue(st['resolutions'])
        st = M.api('/api/config', {'lang': 'en', 'width': 1920})
        self.assertEqual((st['config']['lang'], st['config']['width']), ('en', 1920))
        self.assertIsNone(M.api('/api/nope', {}))
        with self.assertRaises(RemoteError):
            M.api('/api/server', {'address': 'http://127.0.0.1:1'})


class Menus(unittest.TestCase):
    """The in-game menus (menus.py): the server's /menus/ passed through with the joined save's session and the client's language, the
    game images from the client folder, nothing when no save is played."""
    @classmethod
    def setUpClass(cls):
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        import menus as MN, remote

        class Gateway(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                self.answer(None)

            def do_POST(self):
                self.answer(self.rfile.read(int(self.headers['Content-Length'])).decode())

            def answer(self, body):
                if self.path.startswith('/menus/api/'):
                    data, kind = json.dumps({'path': self.path, 'session': self.headers.get('X-Session'), 'lang': self.headers.get('X-Lang'),
                                             'body': body}).encode(), 'application/json'
                else:
                    data, kind = ('page ' + self.path).encode(), 'text/html'
                self.send_response(404 if 'missing' in self.path else 200)
                self.send_header('Content-Type', kind)
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)
        gw = ThreadingHTTPServer(('127.0.0.1', 0), Gateway)
        threading.Thread(target=gw.serve_forever, daemon=True).start()
        cls.folder = tempfile.mkdtemp(prefix='ooc_menus_')
        cls.play = type('P', (), {'game': (remote.Server('http://127.0.0.1:%d' % gw.server_address[1]), 'T' * 24, cls.folder)})()
        cls.srv = MN.start(cls.play, lambda: 'fr', port=0)
        MN.PORT = cls.srv.server_address[1]
        cls.base = 'http://127.0.0.1:%d' % MN.PORT

    def get(self, path, body=None, headers=None):
        from urllib.error import HTTPError
        from urllib.request import ProxyHandler, Request, build_opener
        req = Request(self.base + path, data=None if body is None else json.dumps(body).encode(), headers=headers or {},
                      method='POST' if body is not None else 'GET')
        try:
            with build_opener(ProxyHandler({})).open(req, timeout=5) as r:
                return r.status, r.read()
        except HTTPError as e:
            return e.code, e.read()

    def test_page_and_requests(self):
        self.assertEqual(self.get('/?lang=fr'), (200, b'page /menus/?lang=fr'))
        self.assertEqual(self.get('/panel.js'), (200, b'page /menus/panel.js'))
        code, out = self.get('/api/game/hangar?ship=3')
        out = json.loads(out)
        self.assertEqual((out['path'], out['session'], out['lang']), ('/menus/api/game/hangar?ship=3', 'T' * 24, 'fr'))
        self.assertIs(out['visual'], False)                              # no image dump yet
        out = json.loads(self.get('/api/game/buy', {'lootId': 'x'}, {'X-Lang': 'en'})[1])
        self.assertEqual((out['lang'], json.loads(out['body'])), ('en', {'lootId': 'x'}))
        self.assertNotIn('visual', out)
        self.assertEqual(self.get('/missing.js')[0], 404)
        self.assertEqual(self.get('/api/game/buy', {}, {'Origin': 'http://evil.example'})[0], 403)

    def test_game_images(self):
        import client_patch as PATCH
        d = PATCH.route(self.folder, PATCH.IMAGES)
        os.makedirs(d, exist_ok=True)
        import shutil
        self.addCleanup(shutil.rmtree, d)
        with open(os.path.join(d, 'dizin.json'), 'w') as fh:
            fh.write('{"sprite": {}}')
        self.assertEqual(self.get('/game_images/dizin.json'), (200, b'{"sprite": {}}'))
        self.assertEqual(self.get('/game_images/..%2fx.json')[0], 404)
        self.assertEqual(self.get('/game_images/nope.png')[0], 404)
        self.assertIs(json.loads(self.get('/api/game/shop')[1])['visual'], True)

    def test_not_playing(self):
        game, self.play.game = self.play.game, None
        try:
            self.assertEqual(self.get('/api/game/shop')[0], 409)
        finally:
            self.play.game = game


class DiscordSignIn(unittest.TestCase):
    """The server's Discord sign-in (remote_gateway.py, fork 2026-12-20): the token is collected after the browser sign-in and kept per
    server (not shown to the page), only the player's saves are listed, rename and delete go to the server with the token."""
    def test_sign_in_and_own_saves(self):
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        import main as M
        calls = []

        class Gateway(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def reply(self, code, out):
                data = json.dumps(out).encode()
                self.send_response(code)
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                if self.path == '/api/info':
                    return self.reply(200, {'name': 'T', 'client_version': '1.1.120', 'protocol': 1, 'login': 'discord'})
                if self.path == '/api/saves':
                    if self.headers.get('Authorization') != 'Bearer TOK':
                        return self.reply(401, {'error': 'login', 'message': 'Sign in with Discord first.'})
                    return self.reply(200, {'saves': [{'id': 'mine', 'name': 'Mine', 'pilot': 'Me', 'level': 3, 'company': 'MMO'}]})
                self.reply(404, {})

            def do_POST(self):
                b = json.loads(self.rfile.read(int(self.headers['Content-Length'])) or b'{}')
                calls.append((self.path, b, self.headers.get('Authorization')))
                if self.path == '/api/auth/start':
                    return self.reply(200, {'state': 'ST', 'url': 'https://discord.example/authorize'})
                if self.path == '/api/auth/poll':
                    return self.reply(200, {'token': 'TOK', 'user': {'id': '9', 'name': 'Luffy'}})
                self.reply(200, {'ok': True})
        gw = ThreadingHTTPServer(('127.0.0.1', 0), Gateway)
        threading.Thread(target=gw.serve_forever, daemon=True).start()
        addr = 'http://127.0.0.1:%d' % gw.server_address[1]
        self.addCleanup(gw.shutdown)
        out = M.server_info({'address': addr})
        self.assertEqual((out['saves'], out['user'], out['info']['login']), ([], None, 'discord'))      # not signed in: nothing listed
        opened = []
        with patch('webbrowser.open', opened.append):
            M.api('/api/login', {'address': addr})
        for _ in range(100):
            if M.account(addr).get('token'):
                break
            time.sleep(0.05)
        self.assertEqual(opened, ['https://discord.example/authorize'])
        self.assertEqual(M.account(addr)['user']['name'], 'Luffy')
        self.assertNotIn('token', json.dumps(M.state()['config']['accounts']))                        # the page never sees the token
        out = M.server_info({'address': addr})
        self.assertEqual(([s['id'] for s in out['saves']], out['user']['name']), (['mine'], 'Luffy'))
        M.api('/api/rename', {'address': addr, 'save': 'mine', 'name': 'New'})
        M.api('/api/delete', {'address': addr, 'save': 'mine'})
        M.api('/api/create', {'address': addr, 'pilot': 'Rookie', 'company': 2})
        self.assertEqual([c[0] for c in calls if c[0].startswith('/api/save/')], ['/api/save/rename', '/api/save/delete', '/api/save/create'])
        self.assertEqual(calls[-1][1], {'pilot': 'Rookie', 'company': 2})
        self.assertTrue(all(c[2] == 'Bearer TOK' for c in calls if c[0].startswith('/api/save/')))
        M.api('/api/logout', {'address': addr})
        self.assertEqual(M.account(addr), {})


class ImagesShare(unittest.TestCase):
    """images_share.py (fork 2026-12-20): a server without the game images gets this client's dump, once, as a zip."""
    def test_zip_and_send_once(self):
        import zipfile
        import client_patch as PATCH
        import images_share as SH
        folder = tempfile.mkdtemp(prefix='ooc_img_')
        d = PATCH.route(folder, PATCH.IMAGES)
        os.makedirs(d)
        self.assertIsNone(SH.zip_images(folder))                       # no dump yet
        for n, data in (('p.png', b'x'), ('adlar_fr.json', b'{}'), ('notes.txt', b'no'), ('dizin.json', b'{"pages": {}}')):
            with open(os.path.join(d, n), 'wb') as fh:
                fh.write(data)
        z = SH.zip_images(folder)
        with zipfile.ZipFile(z) as zz:
            self.assertEqual(zz.namelist(), ['adlar_fr.json', 'p.png', 'dizin.json'])             # the index last, only the dump's files
        os.remove(z)
        sent = []

        class Srv:
            base, token = 'https://s', 'TOK'

            def raw(self, method, path, fh, headers, timeout):
                sent.append((method, path, headers['Authorization'], len(fh.read())))
                return type('R', (), {'status': 200, '__enter__': lambda s: s, '__exit__': lambda s, *a: None})()
        self.assertTrue(SH.send(Srv(), folder, log=lambda *a: None))
        self.assertEqual(sent[0][:3], ('POST', '/api/images', 'Bearer TOK'))
        with patch.object(SH.threading, 'Thread', lambda target, args, daemon: type('T', (), {'start': lambda s: target(*args)})()):
            self.assertFalse(SH.maybe_send(Srv(), {'images': True}, folder))
            self.assertTrue(SH.maybe_send(Srv(), {'images': False}, folder, log=lambda *a: None))
            self.assertFalse(SH.maybe_send(Srv(), {'images': False}, folder))                    # once per server
        self.assertEqual(len(sent), 2)


class Relaunch(unittest.TestCase):
    """A game that crashed opens again on the same session (play.Play.relaunch), not after a normal close or one asked from here, at most
    RELAUNCH_MAX times in RELAUNCH_WINDOW; the join carries the "Log in automatically" choice."""
    def test_when_and_how_often(self):
        import play as PL
        cfg = type('C', (), {'d': {'relaunch_after_crash': True}, 'get': lambda self, k: self.d.get(k)})()
        p = PL.Play(cfg, log=lambda *a: None)
        log = os.path.join(tempfile.mkdtemp(prefix='ooc_rl_'), 'client.log')
        with patch.object(PL.time, 'sleep', lambda s: None):
            crashes = []
            self.assertFalse(p.relaunch(0, crashes, log, now=0))                 # closed normally
            self.assertTrue(p.relaunch(-1073741819, crashes, log, now=0))      # 0xC0000005
            p.stopping = True
            self.assertFalse(p.relaunch(1, crashes, log, now=1))               # closed from the client
            p.stopping = False
            self.assertTrue(all(p.relaunch(1, crashes, log, now=t) for t in (2, 3, 4, 5)))
            self.assertFalse(p.relaunch(1, crashes, log, now=6))               # the sixth in ten minutes
            self.assertTrue(p.relaunch(1, crashes, log, now=700))              # later again
            cfg.d['relaunch_after_crash'] = False
            self.assertFalse(p.relaunch(1, [], log, now=800))

    def test_join_says_auto_login(self):
        import remote
        s = remote.Server('https://x.example')
        sent = []
        with patch.object(s, 'call', lambda path, body=None: sent.append(body) or {}):
            s.join('a', 'pw', auto_login=True)
            s.join('b')
        self.assertEqual(sent, [{'save': 'a', 'password': 'pw', 'auto_login': True}, {'save': 'b', 'password': ''}])


if __name__ == '__main__':
    unittest.main()
