"""The OpenOrbit client's settings (data/config.json). Unknown keys are kept; a value of the wrong type falls back to the default."""
import json, os, threading

import paths as PTH

DEFAULTS = {
    'lang': 'fr',                  # a code from lang.LANGUAGES
    'servers': [],                 # [{'address': 'example.duckdns.org', 'name': '...'}] (no port: always HTTPS; http:// or :port for tests/LAN)
    'last_server': '',
    'window_mode': 'windowed',      # windowed | fullscreen | borderless
    'width': 1440,
    'height': 900,
    'monitor': 0,
    'extra_args': '',
    'runner': 'auto',              # Linux and macOS: auto | engine | wine | proton | special (client_runner.py)
    'runner_path': '',
    'wine_prefix': '',
    'auto_login': False,           # the game logs in by itself (the server's web.auto_start for this save: remote_gateway.join auto_login)
    'relaunch_after_crash': True,  # a game that crashed (exit code not 0) opens again on the same session, back in game with auto_login
    'accounts': {},                # Discord sign-in per server (its base URL): {'token', 'user': {'id', 'name'}}; the token stays here
}
CHOICES = {'window_mode': ('windowed', 'fullscreen', 'borderless'), 'runner': ('auto', 'engine', 'wine', 'proton', 'special')}


def clean(key, v):
    d = DEFAULTS.get(key)
    if key in CHOICES:
        return v if v in CHOICES[key] else d
    if key == 'accounts':
        return {k: {'token': a['token'], 'user': {'id': str(a['user'].get('id') or ''), 'name': str(a['user'].get('name') or '')}}
                for k, a in (v.items() if isinstance(v, dict) else ())
                if isinstance(k, str) and isinstance(a, dict) and isinstance(a.get('token'), str) and isinstance(a.get('user'), dict)}
    if key == 'servers':
        out = []
        for s in v if isinstance(v, list) else []:
            if isinstance(s, dict) and isinstance(s.get('address'), str) and s['address'].strip():
                out.append({'address': s['address'].strip(), 'name': str(s.get('name') or '').strip()})
        return out
    if isinstance(d, bool):
        return v if isinstance(v, bool) else d
    if isinstance(d, int):
        return v if isinstance(v, int) and not isinstance(v, bool) else d
    if isinstance(d, str):
        return v if isinstance(v, str) else d
    return v


class Config:
    def __init__(self, path=PTH.CONFIG):
        self.path, self.lock = path, threading.Lock()
        try:
            with open(path, encoding='utf8') as fh:
                self.d = json.load(fh)
            if not isinstance(self.d, dict):
                self.d = {}
        except (OSError, ValueError):
            self.d = {}

    def get(self, key):
        with self.lock:
            return clean(key, self.d.get(key, DEFAULTS.get(key)))

    def all(self):
        return {k: self.get(k) for k in DEFAULTS}

    def update(self, values):
        with self.lock:
            for k, v in values.items():
                if k in DEFAULTS:
                    self.d[k] = clean(k, v)
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            tmp = self.path + '.tmp'
            with open(tmp, 'w', encoding='utf8') as fh:
                json.dump(self.d, fh, ensure_ascii=False, indent=1)
            os.replace(tmp, self.path)
