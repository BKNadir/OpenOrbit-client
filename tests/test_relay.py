"""The relay and the server API (app/relay.py, app/remote.py, app/websocket.py) against a stand-in for the server's remote gateway.

- remote.parse: an address without a port is HTTPS 443;
- the web login: requests to the local 8090/80 ports reach <server>/web8090/... with their cookies, redirects come back unfollowed;
- the game and chat ports are tunnelled through WebSockets both ways.
No fixed ports: the relay's ports are overridden.
"""
import os, socket, sys, tempfile, threading, unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'app'))
os.environ.setdefault('OOC_DATA', tempfile.mkdtemp(prefix='ooc_'))

import remote as R        # noqa: E402
import websocket as WS    # noqa: E402
from relay import Relay   # noqa: E402


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


OPENER = build_opener(ProxyHandler({}), _NoRedirect)


class FakeGateway(BaseHTTPRequestHandler):
    """remote_gateway.py: /web8090/ and /web80/ echo the request; /ws/<kind> echoes upper-cased."""
    protocol_version = 'HTTP/1.1'

    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path.startswith('/ws/'):
            self.wfile.write(WS.handshake_response(self.headers['Sec-WebSocket-Key']))
            ws = WS.WebSocket(self.connection, client=False)
            try:
                while True:
                    ws.send(self.path.encode() + b':' + ws.recv().upper())
            except WS.Closed:
                pass
            self.close_connection = True
            return
        if self.path.startswith('/web80/go'):
            self.send_response(302)
            self.send_header('Location', 'http://127.0.0.1:8090/x')
            self.send_header('Content-Length', '0')
            self.end_headers()
            return
        data = ('%s %s %s' % (self.command, self.path, self.headers.get('Cookie'))).encode()
        self.send_response(200)
        self.send_header('Set-Cookie', 'dosid=1')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        body = self.rfile.read(int(self.headers['Content-Length']))
        data = b'POST ' + self.path.encode() + b' ' + body
        self.send_response(200)
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def free_port():
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    p = s.getsockname()[1]
    s.close()
    return p


class Relaying(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        gw = ThreadingHTTPServer(('127.0.0.1', 0), FakeGateway)
        gw.daemon_threads = True
        threading.Thread(target=gw.serve_forever, daemon=True).start()
        cls.server = R.Server('http://127.0.0.1:%d' % gw.server_address[1])
        cls.ports = {k: free_port() for k in ('web8090', 'web80', 'game', 'chat')}
        cls.relay = Relay(cls.server, ports=cls.ports, log=lambda *a: None)
        cls.relay.start()

    @classmethod
    def tearDownClass(cls):
        cls.relay.stop()

    def test_parse(self):
        self.assertEqual(R.parse('koinkoin.duckdns.org'), ('https', 'koinkoin.duckdns.org', 443))
        self.assertEqual(R.parse('https://example.org/'), ('https', 'example.org', 443))
        self.assertEqual(R.parse('http://192.168.1.10:8443'), ('http', '192.168.1.10', 8443))
        self.assertEqual(R.Server('example.org').base, 'https://example.org')
        with self.assertRaises(R.RemoteError):
            R.parse('')

    def test_address_candidates(self):
        self.assertEqual(R.candidates('localhost'), ['http://localhost:8443', 'https://localhost'])        # home: the gateway first
        self.assertEqual(R.candidates('192.168.1.20'), ['http://192.168.1.20:8443', 'https://192.168.1.20'])
        self.assertEqual(R.candidates('koinkoin.duckdns.org'), ['https://koinkoin.duckdns.org', 'http://koinkoin.duckdns.org:8443'])
        self.assertEqual(R.candidates('host:9000'), ['https://host:9000'])
        self.assertEqual(R.candidates('http://1.2.3.4:8443'), ['http://1.2.3.4:8443'])
        with self.assertRaises(R.RemoteError):
            R.connect('http://127.0.0.1:1')

    def test_web_login(self):
        req = Request('http://127.0.0.1:%d/links.php?a=1' % self.ports['web8090'], headers={'Cookie': 'PHPSESSID=z'})
        with OPENER.open(req, timeout=5) as r:
            self.assertEqual(r.read(), b'GET /web8090/links.php?a=1 PHPSESSID=z')
            self.assertEqual(r.headers['Set-Cookie'], 'dosid=1')
        req = Request('http://127.0.0.1:%d/unityApi/setLang.php' % self.ports['web80'], data=b'lang=fr', method='POST')
        with OPENER.open(req, timeout=5) as r:
            self.assertEqual(r.read(), b'POST /web80/unityApi/setLang.php lang=fr')
        try:
            OPENER.open('http://127.0.0.1:%d/go' % self.ports['web80'], timeout=5)
            self.fail('redirect expected')
        except Exception as e:                                  # urllib raises HTTPError for an unfollowed 302
            self.assertEqual((e.code, e.headers['Location']), (302, 'http://127.0.0.1:8090/x'))

    def test_game_and_chat_tunnels(self):
        for kind in ('game', 'chat'):
            c = socket.create_connection(('127.0.0.1', self.ports[kind]), timeout=5)
            c.sendall(b'abc')
            self.assertEqual(c.recv(100), b'/ws/' + kind.encode() + b':ABC')
            c.close()

    def test_busy_ports(self):
        self.assertEqual(sorted(Relay(self.server, ports=self.ports).busy()), sorted(self.ports.values()))


if __name__ == '__main__':
    unittest.main()
