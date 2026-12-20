"""A server reached through its remote gateway (BKNadir/openorbit-patch server/remote_gateway.py).

An address is an IP or a domain name, without a port: the server is always reached over HTTPS (port 443, usually a reverse proxy such
as SWAG in front of the gateway). For tests or a local network, "http://host:port" or "host:port" are accepted too.
"""
import json, ssl
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from lang import t as _

PROTOCOL = 1                   # remote_gateway.PROTOCOL this client speaks
TIMEOUT = 15


class RemoteError(Exception):
    """An error to show to the player."""


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def parse(address):
    """'example.org' / 'https://example.org' / 'http://1.2.3.4:8443' -> (scheme, host, port)."""
    a = (address or '').strip()
    if not a:
        raise RemoteError(_('The server address is empty.'))
    if '://' not in a:
        a = 'https://' + a
    u = urlsplit(a)
    if u.scheme not in ('http', 'https') or not u.hostname:
        raise RemoteError(_('Invalid server address: %s', address))
    return u.scheme, u.hostname, u.port or (443 if u.scheme == 'https' else 80)


GATEWAY_PORT = 8443           # remote_gateway.py's default port (the panel's remote_port)


def _local(host):
    """localhost, a loopback or private address, or a name without a dot (a computer on the local network)."""
    import ipaddress
    if host == 'localhost' or '.' not in host and ':' not in host or host.endswith(('.local', '.lan', '.home')):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_loopback or ip.is_private or ip.is_link_local


def candidates(address):
    """The URLs tried for an address: as given when it has a scheme or a port; otherwise HTTPS (a reverse proxy in front of the
    gateway), and the gateway's own port over plain HTTP: first for a local address (no proxy at home; on the server's own computer
    443 is the game's payment listener), last for the others."""
    a = (address or '').strip()
    scheme, host, port = parse(a)
    explicit = '://' in a or urlsplit('https://' + a).port is not None
    if explicit:
        return [a if '://' in a else '%s://%s' % (scheme, a)]
    h = '[%s]' % host if ':' in host else host
    direct, proxied = 'http://%s:%d' % (h, GATEWAY_PORT), 'https://%s' % h
    return [direct, proxied] if _local(host) else [proxied, direct]


def connect(address):
    """-> (Server, info) for the first candidate URL that answers as an OpenOrbit server; RemoteError with every attempt otherwise."""
    errors = []
    for url in candidates(address):
        s = Server(url)
        try:
            return s, s.info()
        except RemoteError as e:
            errors.append('%s : %s' % (s.base, e) if s.base not in str(e) else str(e))
    raise RemoteError(_('No OpenOrbit server answered at this address. Is Remote access on in the server\'s panel (Client page) and the '
                        'game started?') + '\n' + '\n'.join(errors))


class Server:
    def __init__(self, address, token=None):
        self.address, self.token = address, token          # token: the Discord sign-in (remote_accounts.py on the server)
        self.scheme, self.host, self.port = parse(address)
        self.tls = self.scheme == 'https'
        default = 443 if self.tls else 80
        self.base = '%s://%s%s' % (self.scheme, self.host if ':' not in self.host else '[%s]' % self.host,
                                   '' if self.port == default else ':%d' % self.port)
        handlers = [ProxyHandler({}), _NoRedirect]
        if self.tls:
            from urllib.request import HTTPSHandler
            handlers.append(HTTPSHandler(context=ssl.create_default_context()))
        self.opener = build_opener(*handlers)

    def raw(self, method, path, data=None, headers=None, timeout=TIMEOUT):
        """-> the response object (an HTTPError is returned as it is: the web login's redirects and errors go back unchanged)."""
        req = Request(self.base + path, data=data, headers=headers or {}, method=method)
        try:
            return self.opener.open(req, timeout=timeout)
        except HTTPError as e:
            return e

    def call(self, path, body=None):
        data = None if body is None else json.dumps(body).encode('utf8')
        headers = {'Content-Type': 'application/json'} if data else {}
        if self.token:
            headers['Authorization'] = 'Bearer ' + self.token
        try:
            r = self.raw('POST' if body is not None else 'GET', path, data, headers)
        except (URLError, OSError) as e:
            raise RemoteError(_("Can't reach the server (%s): %s", self.base, getattr(e, 'reason', e)))
        with r:
            code, content = r.status if hasattr(r, 'status') else r.code, r.read()
        try:
            out = json.loads(content.decode('utf8') or '{}')
        except ValueError:
            raise RemoteError(_('This is not an OpenOrbit server (%s, HTTP %s).', self.base, code))
        if code != 200:
            e = RemoteError(_(out['message'], *(out.get('args') or ())) if out.get('message') else _('Server error (HTTP %s).', code))   # the server's texts are English
            e.code, e.kind = code, out.get('error')
            raise e
        return out

    def info(self):
        out = self.call('/api/info')
        if out.get('protocol') != PROTOCOL:
            raise RemoteError(_('Incompatible server version (protocol %s, this client: %s).', out.get('protocol'), PROTOCOL))
        return out

    def saves(self):
        return self.call('/api/saves')['saves']

    # Discord sign-in (the server's remote_gateway.py: /api/auth/*, /api/save/*)
    def login_start(self):
        return self.call('/api/auth/start', {})

    def login_poll(self, state):
        return self.call('/api/auth/poll', {'state': state})

    def rename(self, save, name):
        return self.call('/api/save/rename', {'save': save, 'name': name})

    def delete(self, save):
        return self.call('/api/save/delete', {'save': save})

    def create(self, pilot, company):
        return self.call('/api/save/create', {'pilot': pilot, 'company': company})

    def join(self, save, password='', auto_login=None):
        b = {'save': save, 'password': password}
        if auto_login is not None:
            b['auto_login'] = bool(auto_login)
        return self.call('/api/join', b)

    def leave(self, session):
        return self.call('/api/leave', {'session': session})

    def plugin(self):
        """The server's client plugin (bytes) or None if it has none."""
        try:
            r = self.raw('GET', '/api/plugin', timeout=60)
        except (URLError, OSError) as e:
            raise RemoteError(_("Can't reach the server: %s", getattr(e, 'reason', e)))
        with r:
            return r.read() if (r.status if hasattr(r, 'status') else r.code) == 200 else None
