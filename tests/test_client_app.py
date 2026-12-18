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

    def join(self, save, password=''):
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
        with patch.object(PL, 'Server', lambda a: srv), patch.object(PL, 'Relay', FakeRelay), \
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
        self.assertTrue(st['playing'])
        self.assertEqual(launched, [('/games/DarkOrbit_Version1.1.120', 'S' * 24)])     # the server's version, its session
        self.assertEqual(srv.calls, [('join', 'mdluffy'), ('leave', 'S' * 24)])        # the save is released when the game closes
        r = FakeRelay.made[-1]
        self.assertTrue(r.started and r.stopped)
        self.assertFalse(p.state()['running'])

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


if __name__ == '__main__':
    unittest.main()
