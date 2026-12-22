"""The OpenOrbit client: a local web UI (127.0.0.1:8078) shown in an Edge or Chrome app window, like the OpenOrbit panel.

  GET  /                          the page (ui/index.html, app.js, app.css)
  GET  /api/state                 settings, installed client versions, the play state, the UI texts
  POST /api/config {...}          settings (window mode, resolution, language, servers ...)
  POST /api/server {address}      the server's info and saves (remote.Server)
  POST /api/play {address, save, password}   play (play.Play)
  POST /api/stop                  close the game / stop a download
  POST /api/login {address}       Discord sign-in on that server: Discord opens in the browser, the token is collected (login thread)
  POST /api/logout {address}      forget the sign-in
  POST /api/rename {address, save, name}, /api/delete {address, save}   the player's own saves (Discord sign-in only)
  POST /api/create {address, pilot, company}   a new save of the player's on that server (Discord sign-in only)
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
import images_share as SHARE   # noqa: E402
import menus as MN             # noqa: E402
import paths as PTH            # noqa: E402
from config import Config      # noqa: E402
from lang import t as _        # noqa: E402
from play import Play          # noqa: E402
from remote import RemoteError, Server, connect   # noqa: E402

VERSION = '0.1.0'
PORT = int(os.environ.get('OOC_PORT') or 8078)
UI = os.path.join(HERE, 'ui')
TYPES = {'.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8',
         '.png': 'image/png', '.ico': 'image/x-icon', '.json': 'application/json', '.webp': 'image/webp'}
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


def after_game(server, folder):
    """The game closed: its first run may have just dumped the images a server without them waits for (images_share.py)."""
    try:
        info = server.call('/api/info')
    except RemoteError:
        return
    SHARE.maybe_send(server, info, folder, log)


PLAY.on_end = after_game


LOGIN = {}                     # server base -> {'state', 'error'} while a Discord sign-in waits


def account(base):
    return CFG.get('accounts').get(base) or {}


def public_config():
    """The settings for the page: the sign-ins without their tokens."""
    c = CFG.all()
    c['accounts'] = {k: {'user': a['user']} for k, a in c['accounts'].items()}
    return c


def state():
    return {'version': VERSION, 'config': public_config(), 'login': dict(LOGIN), 'languages': D.entries(), 'texts': D.mapping(CFG.get('lang')),
            'clients': [{'version': c['version'], 'route': c['route']} for c in IST.installed()], 'play': PLAY.state(),
            'resolutions': IST.RESOLUTIONS, 'screen': screen_size(), 'menus_port': MENUS[0].server_address[1] if MENUS else None}


def server_info(b):
    s, info = connect(str(b.get('address') or ''))
    out = {'address': s.base, 'typed': str(b.get('address') or ''), 'base': s.base, 'info': info, 'saves': [], 'user': None,
           'installed': bool(IST.find(info.get('client_version') or ''))}
    folder = IST.find(info.get('client_version') or '')
    if info.get('login') == 'discord':                      # the server's Discord sign-in: only the player's own saves
        s.token = account(s.base).get('token')
        if not s.token:
            return out
        SHARE.maybe_send(s, info, folder, log)              # a server without the game images gets this client's (images_share.py)
        try:
            out['saves'], out['user'] = s.saves(), account(s.base).get('user')
        except RemoteError as e:
            if getattr(e, 'code', 0) != 401:
                raise
            forget(s.base)                                   # expired or the server's key changed: sign in again
        return out
    out['saves'] = s.saves()
    SHARE.maybe_send(s, info, folder, log)
    return out


def forget(base):
    acc = CFG.get('accounts')
    acc.pop(base, None)
    CFG.update({'accounts': acc})


def login(address):
    """Start the Discord sign-in: the browser opens Discord; a thread collects the token from the server."""
    s = Server(address)
    st = s.login_start()
    LOGIN[s.base] = {'state': st['state'], 'error': None}
    import webbrowser
    webbrowser.open(st['url'])

    def wait():
        end = time.time() + 600
        while time.time() < end and LOGIN.get(s.base, {}).get('state') == st['state']:
            time.sleep(2)
            try:
                out = s.login_poll(st['state'])
            except RemoteError as e:
                LOGIN[s.base] = {'state': None, 'error': str(e)}
                return
            if out.get('token'):
                acc = CFG.get('accounts')
                acc[s.base] = {'token': out['token'], 'user': out['user']}
                CFG.update({'accounts': acc})
                LOGIN.pop(s.base, None)
                log('signed in to %s as %s' % (s.base, out['user'].get('name')))
                return
            if out.get('error'):
                LOGIN[s.base] = {'state': None, 'error': _('Discord refused the sign-in.')}
                return
        if LOGIN.get(s.base, {}).get('state') == st['state']:
            LOGIN[s.base] = {'state': None, 'error': _('The sign-in took too long: try again.')}
    threading.Thread(target=wait, daemon=True).start()
    return state()


def own_save(b, rename):
    address = str(b.get('address') or '')
    s = Server(address, account(Server(address).base).get('token'))
    if rename is None:
        s.create(str(b.get('pilot') or ''), int(b.get('company') or 0))
    elif rename:
        s.rename(str(b.get('save') or ''), str(b.get('name') or ''))
    else:
        s.delete(str(b.get('save') or ''))
    return server_info({'address': address, 'typed': b.get('typed')})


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
        a = str(b.get('address') or '')
        PLAY.start(a, str(b.get('save') or ''), str(b.get('password') or ''), token=account(Server(a).base).get('token'))
        addr = str(b.get('typed') or b.get('address') or '')
        servers = CFG.get('servers')
        if not any(x['address'] == addr for x in servers):
            servers.append({'address': addr, 'name': ''})
        CFG.update({'last_server': addr, 'servers': servers})
        return state()
    if path == '/api/stop':
        PLAY.stop()
        return state()
    if path == '/api/login':
        return login(str(b.get('address') or ''))
    if path == '/api/logout':
        base = Server(str(b.get('address') or '')).base
        forget(base)
        LOGIN.pop(base, None)
        return state()
    if path in ('/api/rename', '/api/delete', '/api/create'):
        return own_save(b, {'/api/rename': True, '/api/delete': False, '/api/create': None}[path])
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


def firefox():
    """Firefox, when Edge/Chrome/Chromium are missing: a profile of its own hides all of Firefox's chrome (userChrome.css), giving an app window."""
    return shutil.which('firefox') or next((p for p in ('/usr/bin/firefox', '/usr/local/bin/firefox') if os.path.isfile(p)), None)


FIREFOX_FILES = {
    'user.js': 'user_pref("toolkit.legacyUserProfileCustomizations.stylesheets", true);\n'
               'user_pref("browser.shell.checkDefaultBrowser", false);\n'
               'user_pref("browser.aboutwelcome.enabled", false);\n'
               'user_pref("browser.startup.page", 0);\n'
               'user_pref("browser.tabs.warnOnClose", false);\n'
               'user_pref("browser.sessionstore.resume_from_crash", false);\n'
               'user_pref("datareporting.policy.dataSubmissionEnabled", false);\n'
               'user_pref("browser.startup.homepage_override.mstone", "ignore");\n',
    os.path.join('chrome', 'userChrome.css'):
        '/* App window: no tabs, no address bar, no titlebar. */\n'
        '#titlebar, #TabsToolbar, #nav-bar, #PersonalToolbar, #sidebar-box, #sidebar-splitter, #sidebar-main { display: none !important; }\n'
        '#navigator-toolbox { display: none !important; border: none !important; }\n',
}


def open_firefox(url, ff):
    profile = os.path.join(PTH.DATA, 'browser-firefox')
    for name, text in FIREFOX_FILES.items():
        p = os.path.join(profile, name)
        if not os.path.isfile(p):                       # written once: the player may edit these files afterwards
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, 'w', encoding='utf8') as fh:
                fh.write(text)
    return subprocess.Popen([ff, '--profile', profile, '--new-instance', url])


def open_window(url):
    b = browser()
    if b:
        profile = os.path.join(PTH.DATA, 'browser')
        os.makedirs(profile, exist_ok=True)
        return subprocess.Popen([b, '--app=%s' % url, '--user-data-dir=%s' % profile, '--window-size=1100,760', '--no-first-run',
                                 '--no-default-browser-check', '--disable-features=Translate,msEdgeSidebarV2', '--disable-background-mode',
                                 '--disable-sync'])
    ff = firefox()
    if ff and os.name != 'nt':                          # Windows has no Firefox app-window fallback needed: Edge is always there
        return open_firefox(url, ff)
    import webbrowser
    webbrowser.open(url)
    return None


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
