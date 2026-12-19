"""The OpenOrbit client: a local web UI (127.0.0.1:8078) shown in an Edge or Chrome app window, like the OpenOrbit panel.

  GET  /                          the page (ui/index.html, app.js, app.css)
  GET  /api/state                 settings, installed client versions, the play state, the UI texts
  POST /api/config {...}          settings (window mode, resolution, language, servers ...)
  POST /api/server {address}      the server's info and saves (remote.Server)
  POST /api/play {address, save, password}   play (play.Play)
  POST /api/stop                  close the game / stop a download
The game's in-game menus (Shop, Hangar, Skylab, Auction) of the save being played: menus.py, on 127.0.0.1:8079.
Binds to 127.0.0.1 only.
"""
import functools, json, os, shutil, subprocess, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import client as IST           # noqa: E402
import lang as D               # noqa: E402
import menus as MN             # noqa: E402
import paths as PTH            # noqa: E402
from config import Config      # noqa: E402
from lang import t as _        # noqa: E402
from play import Play          # noqa: E402
from remote import RemoteError, connect   # noqa: E402

VERSION = '0.1.0'
PORT = int(os.environ.get('OOC_PORT') or 8078)
UI = os.path.join(HERE, 'ui')
TYPES = {'.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8',
         '.png': 'image/png', '.ico': 'image/x-icon', '.json': 'application/json'}
os.makedirs(PTH.LOGS, exist_ok=True)
CFG = Config()
D.bind(lambda: CFG.get('lang'))
_log_lock = threading.Lock()


def log(text):
    with _log_lock:
        with open(os.path.join(PTH.LOGS, 'openorbit_client.log'), 'a', encoding='utf8') as fh:
            fh.write(time.strftime('%Y-%m-%d %H:%M:%S ') + text + '\n')


PLAY = Play(CFG, log)
MENUS = []                     # the in-game menus' server (menus.start), once main() has started it


def state():
    return {'version': VERSION, 'config': CFG.all(), 'languages': D.entries(), 'texts': D.mapping(CFG.get('lang')),
            'clients': [{'version': c['version'], 'route': c['route']} for c in IST.installed()], 'play': PLAY.state(),
            'resolutions': IST.RESOLUTIONS, 'screen': screen_size(), 'menus_port': MENUS[0].server_address[1] if MENUS else None}


def server_info(b):
    s, info = connect(str(b.get('address') or ''))
    return {'address': s.base, 'typed': str(b.get('address') or ''), 'base': s.base, 'info': info, 'saves': s.saves(),
            'installed': bool(IST.find(info.get('client_version') or ''))}


@functools.lru_cache(maxsize=1)
def screen_size():
    """The main screen's resolution (Windows; the OpenOrbit panel's screen_size) or None."""
    try:
        import ctypes
        u = ctypes.windll.user32
        u.SetProcessDPIAware()
        return [u.GetSystemMetrics(0), u.GetSystemMetrics(1)]
    except Exception:
        return None


def api(path, b):
    if path == '/api/state':
        return state()
    if path == '/api/config':
        CFG.update(b)
        return state()
    if path == '/api/server':
        return server_info(b)
    if path == '/api/play':
        PLAY.start(str(b.get('address') or ''), str(b.get('save') or ''), str(b.get('password') or ''))
        addr = str(b.get('typed') or b.get('address') or '')
        servers = CFG.get('servers')
        if not any(x['address'] == addr for x in servers):
            servers.append({'address': addr, 'name': ''})
        CFG.update({'last_server': addr, 'servers': servers})
        return state()
    if path == '/api/stop':
        PLAY.stop()
        return state()
    return None


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, data, kind):
        self.send_response(code)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = self.path.split('?', 1)[0]
        if path.startswith('/api/'):
            return self.do_POST()
        name = 'index.html' if path == '/' else path.lstrip('/')
        p = os.path.normpath(os.path.join(UI, name))
        if not p.startswith(UI + os.sep) or not os.path.isfile(p):
            return self.send(404, b'not found', 'text/plain')
        with open(p, 'rb') as fh:
            self.send(200, fh.read(), TYPES.get(os.path.splitext(p)[1], 'application/octet-stream'))

    def do_POST(self):
        if self.headers.get('Origin') not in (None, 'http://127.0.0.1:%d' % PORT):
            return self.send(403, b'{}', 'application/json')          # another site must not drive the client
        n = int(self.headers.get('Content-Length') or 0)
        try:
            b = json.loads(self.rfile.read(n).decode('utf8') or '{}') if n else {}
            out = api(self.path.split('?', 1)[0], b)
            if out is None:
                return self.send(404, b'{"error":"not found"}', 'application/json')
            code = 200
        except RemoteError as e:
            out, code = {'error': str(e)}, 400
        except Exception as e:                       # noqa: BLE001
            log('api error: %r' % e)
            out, code = {'error': repr(e)}, 500
        self.send(code, json.dumps(out, ensure_ascii=False).encode('utf8'), 'application/json; charset=utf-8')


def browser():
    """Edge or Chrome for an app window (the OpenOrbit panel's browser())."""
    if sys.platform == 'darwin':
        cands = ['/Applications/%s.app/Contents/MacOS/%s' % (a, a) for a in ('Microsoft Edge', 'Google Chrome', 'Chromium', 'Brave Browser')]
    elif os.name != 'nt':
        cands = [shutil.which(n) for n in ('microsoft-edge', 'microsoft-edge-stable', 'google-chrome', 'google-chrome-stable',
                                           'chromium', 'chromium-browser', 'brave-browser')]
    else:
        cands = []
        for env in ('PROGRAMFILES(X86)', 'PROGRAMFILES', 'LOCALAPPDATA'):
            base = os.environ.get(env)
            if base:
                cands += [os.path.join(base, 'Microsoft', 'Edge', 'Application', 'msedge.exe'),
                          os.path.join(base, 'Google', 'Chrome', 'Application', 'chrome.exe')]
    return next((c for c in cands if c and os.path.isfile(c)), None)


def open_window(url):
    b = browser()
    if not b:
        import webbrowser
        webbrowser.open(url)
        return None
    profile = os.path.join(PTH.DATA, 'browser')
    os.makedirs(profile, exist_ok=True)
    return subprocess.Popen([b, '--app=%s' % url, '--user-data-dir=%s' % profile, '--window-size=1100,760', '--no-first-run',
                             '--no-default-browser-check', '--disable-features=Translate,msEdgeSidebarV2', '--disable-background-mode',
                             '--disable-sync'])


def main():
    httpd = ThreadingHTTPServer(('127.0.0.1', PORT), Handler)
    httpd.daemon_threads = True
    log('OpenOrbit client %s on http://127.0.0.1:%d' % (VERSION, PORT))
    m = MN.start(PLAY, lambda: CFG.get('lang'), log)
    if m:
        MENUS.append(m)
    if '--no-window' not in sys.argv:
        w = open_window('http://127.0.0.1:%d/' % PORT)
        if w is not None:
            def watch():
                w.wait()
                while PLAY.state()['running']:            # the game keeps running: the client stays until it closes
                    time.sleep(2)
                os._exit(0)
            threading.Thread(target=watch, daemon=True).start()
    httpd.serve_forever()


if __name__ == '__main__':
    main()
