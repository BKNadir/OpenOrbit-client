"""A minimal WebSocket (RFC 6455) for the remote gateway and the OpenOrbit client: binary frames over a socket, standard library only.

The remote gateway (remote_gateway.py) carries the game (8081) and chat (7771) TCP streams inside WebSockets, so a server is reached on
one HTTPS port (behind a reverse proxy such as SWAG, or the gateway's own TLS). Only what the relay needs: the opening handshake on both
sides, binary and continuation frames, ping/pong and close. A client masks its frames, a server does not (RFC 6455 5.1).
"""
import base64, hashlib, os, socket, struct

GUID = '258EAFA5-E914-47DA-95CA-C5AB0DC85B11'          # RFC 6455 1.3
MAX_FRAME = 16 * 1024 * 1024          # larger frames are refused (the game's packets are a few KB)
CONT, TEXT, BINARY, CLOSE, PING, PONG = 0x0, 0x1, 0x2, 0x8, 0x9, 0xA


class Closed(Exception):
    """The WebSocket was closed (by the other side or because of a protocol error)."""


def accept_key(key):
    return base64.b64encode(hashlib.sha1((key + GUID).encode('ascii')).digest()).decode('ascii')


def handshake_response(key):
    """The server's 101 answer to a client handshake with Sec-WebSocket-Key: key."""
    return ('HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n'
            'Sec-WebSocket-Accept: %s\r\n\r\n' % accept_key(key)).encode('ascii')


def _recv_exact(sock, n):
    out = bytearray()
    while len(out) < n:
        chunk = sock.recv(n - len(out))
        if not chunk:
            raise Closed('connection closed')
        out += chunk
    return bytes(out)


class WebSocket:
    def __init__(self, sock, client):
        """client: this side is the client (masks its frames)."""
        self.sock, self.client = sock, client
        self.closed = False

    def send(self, data, opcode=BINARY):
        if self.closed:
            raise Closed('closed')
        n = len(data)
        head = bytearray([0x80 | opcode])
        mask_bit = 0x80 if self.client else 0
        if n < 126:
            head.append(mask_bit | n)
        elif n < 65536:
            head.append(mask_bit | 126)
            head += struct.pack('>H', n)
        else:
            head.append(mask_bit | 127)
            head += struct.pack('>Q', n)
        if self.client:
            mask = os.urandom(4)
            head += mask
            data = bytes(b ^ mask[i & 3] for i, b in enumerate(data)) if n < 4096 else _xor(data, mask)
        try:
            self.sock.sendall(bytes(head) + data)
        except OSError as e:
            self.closed = True
            raise Closed(str(e))

    def _frame(self):
        b1, b2 = _recv_exact(self.sock, 2)
        fin, opcode, masked, n = b1 & 0x80, b1 & 0x0F, b2 & 0x80, b2 & 0x7F
        if n == 126:
            n = struct.unpack('>H', _recv_exact(self.sock, 2))[0]
        elif n == 127:
            n = struct.unpack('>Q', _recv_exact(self.sock, 8))[0]
        if n > MAX_FRAME:
            raise Closed('frame too large')
        mask = _recv_exact(self.sock, 4) if masked else None
        data = _recv_exact(self.sock, n) if n else b''
        if mask:
            data = _xor(data, mask)
        return bool(fin), opcode, data

    def recv(self):
        """-> the next data message (bytes); answers pings; Closed when the socket closes."""
        buf, kind = bytearray(), None
        while True:
            try:
                fin, opcode, data = self._frame()
            except OSError as e:
                self.closed = True
                raise Closed(str(e))
            if opcode == CLOSE:
                self.close()
                raise Closed('closed by the other side')
            if opcode == PING:
                self.send(data, PONG)
                continue
            if opcode == PONG:
                continue
            if opcode in (TEXT, BINARY):
                buf, kind = bytearray(data), opcode
            elif opcode == CONT and kind is not None:
                buf += data
            else:
                raise Closed('unexpected frame')
            if fin:
                return bytes(buf)

    def close(self):
        if not self.closed:
            try:
                self.send(b'', CLOSE)
            except Closed:
                pass
        self.closed = True
        try:
            self.sock.close()
        except OSError:
            pass


def _xor(data, mask):
    n = len(data)
    m = (mask * (n // 4 + 1))[:n]
    return (int.from_bytes(data, 'big') ^ int.from_bytes(m, 'big')).to_bytes(n, 'big') if n else b''


def connect(host, port, path, tls=False, timeout=10, server_hostname=None):
    """Client side: opens ws(s)://host:port/path -> WebSocket. OSError / Closed on failure."""
    sock = socket.create_connection((host, port), timeout=timeout)
    if tls:
        import ssl
        sock = ssl.create_default_context().wrap_socket(sock, server_hostname=server_hostname or host)
    key = base64.b64encode(os.urandom(16)).decode('ascii')
    host_header = host if port in (80, 443) else '%s:%d' % (host, port)
    sock.sendall(('GET %s HTTP/1.1\r\nHost: %s\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: %s\r\n'
                  'Sec-WebSocket-Version: 13\r\n\r\n' % (path, host_header, key)).encode('ascii'))
    head = bytearray()
    while b'\r\n\r\n' not in head:
        chunk = sock.recv(1)
        if not chunk or len(head) > 16384:
            sock.close()
            raise Closed('no handshake answer')
        head += chunk
    lines = head.decode('latin-1').split('\r\n')
    if ' 101 ' not in lines[0] + ' ':
        sock.close()
        raise Closed('handshake refused: %s' % lines[0])
    headers = {k.strip().lower(): v.strip() for k, _, v in (x.partition(':') for x in lines[1:] if ':' in x)}
    if headers.get('sec-websocket-accept') != accept_key(key):
        sock.close()
        raise Closed('bad handshake answer')
    sock.settimeout(None)
    return WebSocket(sock, client=True)


def bridge(ws, tcp, log=None):
    """Copies a WebSocket and a TCP socket into each other until one side closes (two threads; returns when both stop)."""
    import threading

    def up():                                 # TCP -> WebSocket
        try:
            while True:
                data = tcp.recv(65536)
                if not data:
                    break
                ws.send(data)
        except (OSError, Closed):
            pass
        finally:
            ws.close()

    t = threading.Thread(target=up, daemon=True)
    t.start()
    try:
        while True:                           # WebSocket -> TCP
            tcp.sendall(ws.recv())
    except (OSError, Closed):
        pass
    finally:
        try:
            tcp.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        tcp.close()
        ws.close()
    t.join(timeout=5)
