"""Starting and closing the game client (the part of the OpenOrbit panel's processes.py the client needs: client_patch.py uses it too)."""
import os, signal, subprocess, time

NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def kill(pid):
    if os.name != 'nt':
        try:
            os.kill(int(pid), signal.SIGKILL)
        except OSError:
            pass
        return
    subprocess.run(['taskkill', '/PID', str(int(pid)), '/T', '/F'], capture_output=True, timeout=15, creationflags=NO_WINDOW)


def descendants(pid):
    """Linux and macOS: pids of the process's children and their children (ps). The servers share the terminal's process group, so a
    forced stop signals these one by one (the game server's llama-server) instead of the group (Ctrl+C in the terminal stays as it is)."""
    try:
        r = subprocess.run(['ps', '-A', '-o', 'pid=', '-o', 'ppid='], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return []
    kids = {}
    for line in r.stdout.splitlines():
        p = line.split()
        if len(p) == 2 and p[0].isdigit() and p[1].isdigit():
            kids.setdefault(int(p[1]), []).append(int(p[0]))
    out, todo = [], [pid]
    while todo:
        for c in kids.get(todo.pop(), ()):
            if c not in out:
                out.append(c)
                todo.append(c)
    return out


def open_client(folder, cmd, env, logs):
    """Open the client -> Popen. On Linux and macOS (Wine/Proton) in its own process group (so close_client closes the whole group: on Proton
    the client is a grandchild of the launched process); the prefix folder is created if missing, Wine's output goes to logs/wine.log."""
    if os.name == 'nt':
        return subprocess.Popen(cmd, cwd=folder, env=env)
    for k in ('WINEPREFIX', 'STEAM_COMPAT_DATA_PATH'):
        if env and env.get(k):
            os.makedirs(env[k], exist_ok=True)
    with open(os.path.join(logs, 'wine.log'), 'a', encoding='utf8') as fh:
        wow64 = 'PROTON_USE_WOW64=%s ' % env['PROTON_USE_WOW64'] if env and env.get('PROTON_USE_WOW64') else ''
        fh.write('\n==== %s %s%s\n' % (time.strftime('%Y-%m-%d %H:%M:%S'), wow64, ' '.join(cmd)))
        fh.flush()
        return subprocess.Popen(cmd, cwd=folder, env=env, stdin=subprocess.DEVNULL, stdout=fh, stderr=subprocess.STDOUT,
                                start_new_session=True)


def close_client(proc):
    """Close the client that open_client opened (on Linux and macOS its process group)."""
    if proc.poll() is not None:
        return
    if os.name == 'nt':
        proc.terminate()
        return
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except OSError:
        pass
