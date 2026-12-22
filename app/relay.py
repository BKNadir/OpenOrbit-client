"""The local relay: the game client talks to 127.0.0.1 as with a local OpenOrbit server, and everything goes to the remote server over
HTTPS (its remote gateway, server/remote_gateway.py of BKNadir/openorbit-patch).

  127.0.0.1:8090, :80   web login (links.php, login.php, maps.php, unityApi ...) -> <server>/web8090/..., /web80/... (HTTP passed through)
  127.0.0.1:8081        game  -> WebSocket <server>/ws/game
  127.0.0.1:7771        chat  -> WebSocket <server>/ws/chat
The server's web login gives the game 127.0.0.1:8081 and :7771 as the game and chat addresses (maps.php), which are this relay.
"""
import errno, os, socket, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import URLError

import websocket as WS
from lang import t as _

PORTS = {'web8090': 8090, 'web80': 80, 'game': 8081, 'chat': 7771}
HOP = {'connection', 'keep-alive', 'proxy-authenticate', 'proxy-authorization', 'te', 'trailers', 'transfer-encoding', 'upgrade',
       'host', 'content-length', 'accept-encoding'}
BODY_LIMIT = 16 * 1024 * 1024


class RelayError(Exception):
    pass


def _reuse(sock):
    """A port left in TIME_WAIT by the last game can be bound again (not on Windows: there SO_REUSEADDR would also share a port another
    program listens on)."""
    if os.name != 'nt':
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)


def _handler(server, prefix, log):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.1'

        def log_message(self, *a):
            pass

        def forward(self):
            n = int(self.headers.get('Content-Length') or 0)
            if n > BODY_LIMIT:
                self.send_error(413)
                return
            data = self.rfile.read(n) if n else None
            headers = {k: v for k, v in self.headers.items() if k.lower() not in HOP}
            try:
                r = server.raw(self.command, '/' + prefix + self.path, data, headers, timeout=30)
            except (URLError, OSError) as e:
                log('relay: web %s %s failed: %s' % (self.command, self.path, getattr(e, 'reason', e)))
                self.send_error(502)
                return
            with r:
                content = r.read()
                self.send_response(r.status if hasattr(r, 'status') else r.code)
                for k, v in r.headers.items():
                    if k.lower() not in HOP:
                        self.send_header(k, v)
                self.send_header('Content-Length', str(len(content)))
                self.end_headers()
                if self.command != 'HEAD':
                    self.wfile.write(content)

        do_GET = do_POST = do_PUT = do_HEAD = do_OPTIONS = forward
    return Handler


class Relay:
    def __init__(self, server, ports=None, log=print, address='127.0.0.1'):
        """server: remote.Server; ports: PORTS overrides (tests)."""
        self.server, self.log, self.address = server, log, address
        self.ports = dict(PORTS, **(ports or {}))
        self.http, self.listeners, self.stopping = [], [], threading.Event()

    def busy(self):
        """Local ports already taken (a local OpenOrbit panel or another client) -> [port]."""
        out, denied = [], []
        for p in self.ports.values():
            s = socket.socket()
            _reuse(s)
            try:
                s.bind((self.address, p))
            except OSError as e:
                if os.name != 'nt' and e.errno in (errno.EACCES, errno.EPERM):
                    denied.append(p)             # Linux: port 80 is privileged, not occupied
                else:
                    out.append(p)
            finally:
                s.close()
        if denied:
            raise RelayError(_('Ports below 1024 are closed to this user: %s (on Linux: sudo sysctl -w net.ipv4.ip_unprivileged_port_start=80).',
                               ', '.join(map(str, denied))))
        return out

    def start(self):
        busy = self.busy()
        if busy:
            raise RelayError(_('Local ports in use: %s (close the OpenOrbit panel or another client).', ', '.join(map(str, busy))))
        for prefix in ('web8090', 'web80'):
            h = ThreadingHTTPServer((self.address, self.ports[prefix]), _handler(self.server, prefix, self.log))
            h.daemon_threads = True
            threading.Thread(target=h.serve_forever, daemon=True).start()
            self.http.append(h)
        for kind in ('game', 'chat'):
            ls = socket.socket()
            _reuse(ls)
            ls.bind((self.address, self.ports[kind]))
            ls.listen(8)
            ls.settimeout(0.5)                # so stop() ends the accept thread (closing a socket from another thread does not wake accept on Linux)
            self.listeners.append(ls)
            threading.Thread(target=self._accept, args=(ls, kind), daemon=True).start()
        self.log('relay: %s -> %s' % (', '.join('%s:%d' % (k, p) for k, p in self.ports.items()), self.server.base))

    def _accept(self, ls, kind):
        while not self.stopping.is_set():
            try:
                c, _ = ls.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            threading.Thread(target=self._tunnel, args=(c, kind), daemon=True).start()

    def _tunnel(self, conn, kind):
        try:
            ws = WS.connect(self.server.host, self.server.port, '/ws/' + kind, tls=self.server.tls)
        except (OSError, WS.Closed) as e:
            self.log('relay: %s tunnel failed: %s' % (kind, e))
            conn.close()
            return
        self.log('relay: %s connected' % kind)
        WS.bridge(ws, conn)
        self.log('relay: %s closed' % kind)

    def stop(self):
        self.stopping.set()
        for h in self.http:
            h.shutdown()
            h.server_close()
        for ls in self.listeners:
            try:
                ls.close()
            except OSError:
                pass
        self.http, self.listeners = [], []
