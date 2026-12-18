"""The game client (the original Unity client) in the OpenOrbit client: the installed versions, folder validation, version, launch
arguments. Copied from the OpenOrbit panel (server/panel/client.py, BKNadir/openorbit-patch) and adapted: several versions are kept side
by side in data/clients/DarkOrbit_Version<x.y.z>/ (paths.CLIENTS), and the version a server asks for (/api/info client_version) picks
the folder, downloaded if missing (client_download.py, the official CDN archive of that version).
The client's files are not changed; only launch arguments are passed (the local web login 127.0.0.1:8090 that the relay passes to the
server, relay.py). The BepInEx installed next to the client (client_patch.py) loads the server's plugin. On Linux and macOS the client
is opened with Wine or Proton (client_runner.py).
"""
import glob, os, re, subprocess

import client_runner as RUN
import client_patch as PATCH
import paths as PTH
from lang import t as _

EXE = 'DarkOrbit.exe'
DATA_DIR = 'DarkOrbit_Data'
URL = 'https://alicdn-oss-prod.darkorbit.com/release/archive/DarkOrbit_Version%s.zip'
FOLDER = 'DarkOrbit_Version%s'


def url(version):
    """The official archive of a client version (the same CDN folder the OpenOrbit panel downloads from)."""
    return URL % version


def folder(version):
    return os.path.join(PTH.CLIENTS, FOLDER % version)


def installed():
    """The valid client folders in data/clients (and in an OpenOrbit folder next to this one: its client is reused instead of
    downloading the same version again), newest version first -> [check()]."""
    out, seen = [], set()
    pats = [os.path.join(glob.escape(PTH.CLIENTS), 'DarkOrbit_Version*'),
            os.path.join(glob.escape(os.path.dirname(PTH.ROOT)), '*', 'DarkOrbit_Version*')]   # an OpenOrbit next to this one (vibecoding\OpenOrbit)
    for d in (d for p in pats for d in glob.glob(p)):
        if os.path.normcase(os.path.realpath(d)) in seen or 'client_downloading' in d:
            continue
        seen.add(os.path.normcase(os.path.realpath(d)))
        c = check(d)
        if c['valid']:
            out.append(c)
    out.sort(key=lambda c: vkey(c['version']), reverse=True)
    return out


def find(version):
    """The installed folder of this version, or None."""
    return next((c['route'] for c in installed() if c['version'] == version), None)


def vkey(v):
    return tuple(int(x) for x in re.findall(r'\d+', v or '')) or (0, 0, 0)     # a protocol folder named without digits must not raise
LOGIN_URL = 'http://127.0.0.1:8090/#darkorbit://'
RESOLUTIONS = [(1280, 720), (1366, 768), (1440, 900), (1600, 900), (1680, 1050), (1920, 1080), (2560, 1440), (3840, 2160)]


def bundle_version(folder):
    """The game's own version (Unity PlayerSettings.bundleVersion) from DarkOrbit_Data/globalgamemanagers: 4-byte LE length + text,
    then zero padding. The Unity engine's version (2022.3.58f1) is in the same file but the length prefix is not in that format; None if unknown."""
    try:
        with open(os.path.join(folder, DATA_DIR, 'globalgamemanagers'), 'rb') as fh:
            d = fh.read()
    except OSError:
        return None
    for m in re.finditer(rb'(?<!\d)\d{1,3}\.\d{1,4}\.\d{1,4}', d):
        n = m.end() - m.start()
        if m.start() >= 4 and d[m.start() - 4:m.start()] == n.to_bytes(4, 'little') and d[m.end():m.end() + 1] in (b'', b'\0'):
            return m.group(0).decode()
    return None


def version_of(folder):
    """Version: from the folder name (DarkOrbit_Version1.1.120), otherwise from the game's data (bundle_version; the official install is in the "DarkOrbit Unity"
    folder), otherwise from the exe's file version (if it is the Unity engine's version, e.g. 2022.3.58, it does not count); None if unknown."""
    m = re.search(r'(\d+\.\d+\.\d+)', os.path.basename(os.path.normpath(folder)))
    if m:
        return m.group(1)
    v = bundle_version(folder)
    if v:
        return v
    try:
        import ctypes
        from ctypes import wintypes
        exe = os.path.join(folder, EXE)
        size = ctypes.windll.version.GetFileVersionInfoSizeW(exe, None)
        if not size:
            return None
        buf = ctypes.create_string_buffer(size)
        ctypes.windll.version.GetFileVersionInfoW(exe, 0, size, buf)
        p, n = ctypes.c_void_p(), wintypes.UINT()
        ctypes.windll.version.VerQueryValueW(buf, '\\', ctypes.byref(p), ctypes.byref(n))
        ffi = ctypes.cast(p, ctypes.POINTER(wintypes.DWORD * 13)).contents
        ms, ls = ffi[2], ffi[3]
        if ms >> 16 >= 2000:                      # Unity's year-style engine version, not the game's
            return None
        return '%d.%d.%d' % (ms >> 16, ms & 0xFFFF, ls >> 16)
    except Exception:
        return None


def check(folder, wanted=None):
    """Validate the folder -> {'valid', 'route', 'exe', 'data', 'version', 'compatible', 'issues' [...]}; wanted: the version the server
    asks for (compatible: the same version)."""
    out = {'route': folder or '', 'valid': False, 'exe': False, 'data': False, 'version': None, 'compatible': False, 'old': False,
           'issues': []}
    if not folder:
        out['issues'].append(_('No client folder selected.'))
        return out
    if not os.path.isdir(folder):
        out['issues'].append(_('Folder not found.'))
        return out
    out['exe'] = os.path.isfile(os.path.join(folder, EXE))
    out['data'] = os.path.isdir(os.path.join(folder, DATA_DIR))
    if not out['exe']:
        out['issues'].append(_('The folder has no %s.', EXE))
    if not out['data']:
        out['issues'].append(_('The folder has no %s folder.', DATA_DIR))
    out['valid'] = out['exe'] and out['data']
    if out['valid']:
        out['version'] = version_of(folder)
        out['compatible'] = not wanted or out['version'] == wanted
        out['old'] = bool(wanted and out['version']) and vkey(out['version']) < vkey(wanted)
        out['metadata'] = os.path.isfile(os.path.join(folder, DATA_DIR, 'il2cpp_data', 'Metadata', 'global-metadata.dat'))
    return out


def args(cfg, log_file, session=None, window=False):
    """Unity launch arguments (from the panel settings). session: the extra client of multi-client (the web.py login page finds its
    record via ?session=); window: a window mode independent of the setting (extra clients)."""
    a = [LOGIN_URL.replace('/#', '/?session=%s#' % session) if session else LOGIN_URL]
    mode = 'windowed' if window else cfg.get('window_mode')
    if mode == 'fullscreen':
        a += ['-screen-fullscreen', '1', '-window-mode', 'exclusive']
    elif mode == 'borderless':                       # borderless fullscreen window (Unity 2019.3+)
        a += ['-screen-fullscreen', '1', '-window-mode', 'borderless']
    else:
        a += ['-screen-fullscreen', '0']
    a += ['-screen-width', str(cfg.get('width')), '-screen-height', str(cfg.get('height'))]
    if cfg.get('monitor'):
        a += ['-monitor', str(cfg.get('monitor'))]
    extra = (cfg.get('extra_args') or '').strip()
    if extra:
        import shlex
        a += [x[1:-1] if len(x) > 1 and x[0] == x[-1] and x[0] in '"\'' else x for x in shlex.split(extra, posix=False)]   # quotes stay in non-posix mode
    a += ['-logFile', log_file]
    return a


def command(cfg, folder, log_file, session=None, window=False, prepare=True):
    """The client's launch command and environment -> (command, environment): on Windows DarkOrbit.exe directly, on Linux and macOS with Wine or Proton
    (client_runner.py; prepare: install the client's driver in the prefix). If BepInEx is installed, also the arguments that enable it (client_patch.py).
    RuntimeError if no runner is found."""
    return RUN.command(cfg, os.path.join(folder, EXE), args(cfg, RUN.win_path(log_file), session, window) + PATCH.arguments(folder),
                     prepare)


# the Wine process's command line has a Windows path: Z:\...\DarkOrbit.exe or S:\<folder>\DarkOrbit.exe ... (the commands that open Wine or Proton,
# not steam.exe)
WINE_CLIENT = re.compile(r'"?[a-z]:\\(?:(?!\.exe).)*\\%s\b' % re.escape(EXE.lower()))


def running_clients(exclude=()):
    """IDs of the running DarkOrbit.exe processes (including those the panel did not open); exclude: processes not to count. On Linux and macOS the excluded
    process group is not counted either (processes.open_client creates the group with the process it opens: in Proton the client is its grandchild)."""
    if os.name != 'nt':
        try:
            r = subprocess.run(['ps', '-A', '-o', 'pid=', '-o', 'pgid=', '-o', 'args='], capture_output=True, text=True, timeout=10)
        except (OSError, subprocess.SubprocessError):
            return []
        out = []
        for line in r.stdout.splitlines():
            p = line.split(None, 2)
            if len(p) == 3 and WINE_CLIENT.match(p[2].lower()) and int(p[0]) not in exclude and int(p[1]) not in exclude:
                out.append(int(p[0]))
        return out
    try:
        r = subprocess.run(['tasklist', '/FI', 'IMAGENAME eq %s' % EXE, '/FO', 'CSV', '/NH'], capture_output=True, text=True,
                           timeout=10, creationflags=0x08000000)
        return [p for p in (int(line.split('","')[1]) for line in r.stdout.splitlines() if line.startswith('"%s"' % EXE)) if p not in exclude]
    except Exception:
        return []
