"""The OpenOrbit client's folders: everything it writes is under data/ next to the program (git-ignored).

data/config.json   settings (config.py)        data/clients/     installed game clients, one folder per version
data/logs/         logs (client, relay, wine)  data/wine/, data/proton/   Wine / Proton prefixes (Linux, macOS)
SAVE is the name client_runner.py and wine_engine.py (copied from the OpenOrbit panel) use for the data folder.
"""
import os

APP = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(APP)
DATA = os.environ.get('OOC_DATA') or os.path.join(ROOT, 'data')
SAVE = DATA
CLIENTS = os.path.join(DATA, 'clients')
LOGS = os.path.join(DATA, 'logs')
CONFIG = os.path.join(DATA, 'config.json')
