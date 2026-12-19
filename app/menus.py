"""The game's in-game menus (Shop, Hangar, Skylab, Auction) for the save being played: the OpenOrbit panel's own pages, served by the
server's remote gateway (remote_gateway.py /menus/) and passed through here, on a port of their own (127.0.0.1:8079: the panel's page
asks for /api/..., /game_images/... and its <lang>.json at the root).

  GET  /, /<file>              the panel's page and scripts (gateway /menus/<file>)
  *    /api/...                the menus' requests (gateway /menus/api/...), with the session of the joined save (X-Session)
  GET  /game_images/<name>     the game images the plugin dumped in the client folder (BepInEx/openorbit/images)
Only while a save is joined (play.Play.game). Binds to 127.0.0.1 only.
"""
import json, os, re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import URLError

import client_patch as PATCH
from lang import t as _

PORT = int(os.environ.get('OOC_MENUS_PORT') or 8079)
TYPES = {'.png': 'image/png', '.json': 'application/json; charset=utf-8'}
HOP = {'connection', 'keep-alive', 'transfer-encoding', 'content-length', 'host', 'origin', 'referer', 'cookie'}
WITH_IMAGES = ('/api/game/shop', '/api/game/hangar', '/api/game/auction')     # the panel tells these pages whether icons exist ('visual')


def handler(play, lang):
    """play: play.Play (its .game = (Server, session, client folder) or None); lang: () -> the client's language."""

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def send(self, code, data, kind, cache='no-store'):
            self.send_response(code)
            self.send_header('Content-Type', kind)
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', cache)
            self.end_headers()
            if self.command != 'HEAD':
                self.wfile.write(data)

        def error(self, code, text):
            self.send(code, json.dumps({'error': text}, ensure_ascii=False).encode('utf8'), 'application/json; charset=utf-8')

        def route(self):
            if self.command == 'POST' and self.headers.get('Origin') not in (None, 'http://127.0.0.1:%d' % PORT):
                return self.error(403, 'origin')                     # another site must not drive the menus
            game = play.game
            if game is None:
                return self.error(409, _('The game menus open while you play a save.'))
            server, session, folder = game
            path, _q, query = self.path.partition('?')
            if path.startswith('/game_images/'):
                return self.image(folder, path[len('/game_images/'):])
            n = int(self.headers.get('Content-Length') or 0)
            data = self.rfile.read(n) if self.command == 'POST' and n else None
            headers = {k: v for k, v in self.headers.items() if k.lower() not in HOP}
            headers.update({'X-Session': session, 'X-Lang': self.headers.get('X-Lang') or lang()})
            try:
                r = server.raw(self.command, '/menus' + self.path, data, headers)
            except (URLError, OSError) as e:
                return self.error(502, _("Can't reach the server (%s): %s", server.base, getattr(e, 'reason', e)))
            with r:
                code, content = (r.status if hasattr(r, 'status') else r.code), r.read()
                kind = r.headers.get('Content-Type') or 'application/octet-stream'
            if code == 200 and path in WITH_IMAGES:
                try:
                    out = json.loads(content.decode('utf8'))
                    out['visual'] = PATCH.images_ready(folder)
                    content = json.dumps(out, ensure_ascii=False).encode('utf8')
                except (ValueError, TypeError):
                    pass
            self.send(code, content, kind)

        def image(self, folder, name):
            if not re.fullmatch(r'[\w.-]+\.(png|json)', name):
                return self.error(404, 'image')
            p = PATCH.route(folder, PATCH.IMAGES + '/' + name)
            try:
                with open(p, 'rb') as fh:
                    data = fh.read()
            except OSError:
                return self.error(404, 'image')
            self.send(200, data, TYPES[os.path.splitext(name)[1]], 'max-age=600')

        do_GET = do_POST = do_HEAD = route

    return Handler


def start(play, lang, log=print, port=None):
    """The menus' server in a thread -> the server (its port) or None if the port is taken."""
    import threading
    try:
        httpd = ThreadingHTTPServer(('127.0.0.1', PORT if port is None else port), handler(play, lang))
    except OSError as e:
        log('menus: port %s is taken (%s): the game menus are off' % (PORT if port is None else port, e))
        return None
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd
