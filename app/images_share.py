"""Sends the game images to a server that has none (the server's remote_gateway.py POST /api/images, game_images.py), fork 2026-12-20.

A dedicated server (no game client of its own) cannot make the images its panel shows (character editor, World Editor, in-game pages):
the BepInEx plugin dumps them when the game runs (client_patch.IMAGES). The first player whose client has the dump sends it as a zip,
once per server and run of this app, in the background; the server takes it only while it has none.
Standard library only."""
import os, re, tempfile, threading, zipfile

import client_patch as PATCH

NAME = re.compile(r'[\w.-]{1,120}\.(png|json)')
_SENT = set()                   # server bases this run already sent to (or is sending to)
_LOCK = threading.Lock()


def zip_images(folder):
    """The client folder's dump -> a temporary zip's path (stored: the pages are PNG already), or None if there is no dump."""
    src = PATCH.route(folder, PATCH.IMAGES)
    if not PATCH.images_ready(folder):
        return None
    fd, path = tempfile.mkstemp(suffix='.zip')
    os.close(fd)
    names = sorted(n for n in os.listdir(src) if NAME.fullmatch(n) and os.path.isfile(os.path.join(src, n)))
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_STORED) as z:
        for n in sorted(names, key=lambda n: n == 'dizin.json'):        # the index last
            z.write(os.path.join(src, n), n)
    return path


def send(server, folder, log=print):
    """Upload the dump to the server (Server: its token, if any) -> True when the server took it."""
    path = zip_images(folder)
    if not path:
        return False
    try:
        size = os.path.getsize(path)
        headers = {'Content-Type': 'application/zip', 'Content-Length': str(size)}
        if server.token:
            headers['Authorization'] = 'Bearer ' + server.token
        with open(path, 'rb') as fh:
            r = server.raw('POST', '/api/images', fh, headers, timeout=600)
        with r:
            code = r.status if hasattr(r, 'status') else r.code
        log('game images sent to %s: HTTP %s (%d MB)' % (server.base, code, size // 1048576))
        return code == 200
    except OSError as e:
        log('game images not sent to %s: %s' % (server.base, e))
        return False
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def maybe_send(server, info, folder, log=print):
    """The server says it has no images (/api/info images: false) and this client has them: send them once, in the background."""
    if info.get('images') is not False or not folder or not PATCH.images_ready(folder):
        return False
    with _LOCK:
        if server.base in _SENT:
            return False
        _SENT.add(server.base)
    threading.Thread(target=send, args=(server, folder, log), daemon=True).start()
    return True
