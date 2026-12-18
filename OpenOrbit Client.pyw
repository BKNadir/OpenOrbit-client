"""OpenOrbit client: opens the client's window (app/main.py). Double-click on Windows (pythonw), or: python -I "OpenOrbit Client.pyw"."""
import os, runpy, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, 'app'))
runpy.run_path(os.path.join(HERE, 'app', 'main.py'), run_name='__main__')
