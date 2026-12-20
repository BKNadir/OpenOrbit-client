"""Playing on a server: the right client version, the server's plugin, the save, the relay, the game client.

One play at a time (the relay holds the game's local ports). Steps, in a thread, with a state the UI polls:
  1. /api/info: the server's client version (client_version) and plugin (plugin: SHA-256)
  2. that version's client folder in data/clients, downloaded from the official CDN if missing (one connection: client_download.py)
  3. the server's plugin in data/plugins/<sha256>.dll (fetched once) and BepInEx in the client folder (client_patch.py)
  4. /api/join: the server opens the save (it stays on the server) -> session
  5. the relay on 127.0.0.1 (relay.py), then the client with http://127.0.0.1:8090/?session=<session>
  6. when the client closes: /api/leave (the server writes the final state), the relay stops
"""
import hashlib, os, threading, time

import client as IST
import client_patch as PATCH
import paths as PTH
import processes as PR
from client_download import Downloader
from lang import t as _
from relay import Relay, RelayError
from remote import RemoteError, Server

PLUGINS = os.path.join(PTH.DATA, 'plugins')


def local_server(host):
    """Is the server on this computer (a loopback address, or one of this computer's own addresses)?"""
    import ipaddress, socket
    try:
        if host == 'localhost' or ipaddress.ip_address(host).is_loopback:
            return True
    except ValueError:
        pass
    try:
        mine = {a[4][0] for a in socket.getaddrinfo(socket.gethostname(), None)}
        return bool(mine & {a[4][0] for a in socket.getaddrinfo(host, None)})
    except OSError:
        return False


class Play:
    def __init__(self, cfg, log=print):
        self.cfg, self.log = cfg, log
        self.lock = threading.Lock()
        self.patcher = PATCH.Patcher(log)
        self.download = None
        self.proc = None
        self.game = None             # (Server, session, client folder) while a save is joined: the in-game menus (menus.py) use it
        self.on_end = None           # (Server, client folder) -> None, after a game (main.after_game: the images for the server)
        self.d = self._blank()

    @staticmethod
    def _blank():
        return {'running': False, 'step': '', 'error': None, 'address': None, 'save': None, 'version': None, 'pilot': None,
                'started': None, 'playing': False}

    def state(self):
        with self.lock:
            d = dict(self.d)
        if self.download:
            d['download'] = self.download.state()
        d['patch'] = self.patcher.state(d.get('folder'))
        d['menus'] = self.game is not None
        return d

    def _set(self, **kw):
        with self.lock:
            self.d.update(kw)
        if kw.get('step'):
            self.log('play: %s' % kw['step'])

    def start(self, address, save, password='', token=None):
        with self.lock:
            if self.d['running']:
                raise RemoteError(_('A game is already starting or running.'))
            self.d = dict(self._blank(), running=True, address=address, save=save, started=time.time())
        threading.Thread(target=self._run, args=(address, save, password, token), daemon=True).start()
        return self.state()

    def stop(self):
        """Close the game (the rest follows: leave, relay) or stop a download."""
        if self.download and self.download.running():
            self.download.cancel()
        p = self.proc
        if p and p.poll() is None:
            PR.close_client(p)

    # ------------------------------------------------------------ steps
    def ensure_client(self, version):
        folder = IST.find(version)
        if folder:
            return folder
        self._set(step=_('Downloading the game client %s', version))
        os.makedirs(PTH.CLIENTS, exist_ok=True)
        self.download = Downloader(PTH.CLIENTS, IST.check, self.log, url=IST.url(version))
        self.download.start(fast=False)               # one connection: parallel ones get the IP blocked by the CDN
        while self.download.running():
            time.sleep(0.5)
        st = self.download.state()
        if st.get('error'):
            raise RemoteError(st['error'])
        folder = IST.find(version)
        if not folder:
            raise RemoteError(_('The game client %s could not be installed.', version))
        return folder

    def ensure_plugin(self, server, sha):
        """The server's plugin, fetched once and kept by its SHA-256 -> path or None."""
        if not sha:
            return None
        p = os.path.join(PLUGINS, '%s.dll' % sha)
        if os.path.isfile(p):
            return p
        self._set(step=_("Fetching the server's client plugin"))
        data = server.plugin()
        if not data or hashlib.sha256(data).hexdigest() != sha:
            self.log('play: the server plugin could not be fetched; the game starts without it')
            return None
        os.makedirs(PLUGINS, exist_ok=True)
        with open(p + '.part', 'wb') as fh:
            fh.write(data)
        os.replace(p + '.part', p)
        return p

    def _run(self, address, save, password, token=None):
        server, session, relay = None, None, None
        try:
            server = Server(address, token)
            self._set(step=_('Connecting to %s', address))
            info = server.info()
            version = info.get('client_version')
            if not version:
                raise RemoteError(_("The server didn't say which game client it needs."))
            self._set(version=version)
            folder = self.ensure_client(version)
            self._set(folder=folder)
            PATCH.PLUGIN = self.ensure_plugin(server, info.get('plugin'))
            if PATCH.PLUGIN and not PATCH.installed(folder):
                self._set(step=_('Installing BepInEx (client fixes)'))
                if not self.patcher.wait(folder):
                    self.log('play: BepInEx could not be installed; the game starts without the fixes')
            relay = Relay(server, log=self.log)
            busy = relay.busy()
            if busy and local_server(server.host):
                relay = None                 # the server runs on this computer: the game talks to its web login and ports directly
                self.log('play: the server is on this computer, no relay')
            elif busy:
                raise RelayError(_('Local ports in use: %s (close the OpenOrbit panel or another client).', ', '.join(map(str, busy))))
            self._set(step=_('Opening the save on the server'))
            out = server.join(save, password)
            session = out['session']
            self.game = (server, session, folder)
            if relay:
                relay.start()
            os.makedirs(PTH.LOGS, exist_ok=True)
            log_file = os.path.join(PTH.LOGS, 'client.log')
            cmd, env = IST.command(self.cfg.all(), folder, log_file, session=session)
            self._set(step=_('Opening the game'))
            self.proc = PR.open_client(folder, cmd, env, PTH.LOGS)
            self._set(step=_('In game'), playing=True)
            code = self.proc.wait()
            self.log('play: the game closed (code %s)' % code)
        except (RemoteError, RelayError, RuntimeError, OSError) as e:
            self._set(error=str(e))
            self.log('play: %s' % e)
        finally:
            ended = self.game
            self.game = None
            if ended and self.on_end:
                try:
                    self.on_end(ended[0], ended[2])
                except Exception as e:                 # noqa: BLE001 - the game's end is not held up by it
                    self.log('play: after the game: %r' % e)
            if session:
                try:
                    server.leave(session)
                except RemoteError as e:
                    self.log('play: the save could not be released: %s' % e)
            if relay:
                relay.stop()
            self.proc = None
            self._set(running=False, playing=False, step='')
