"""
Root conftest.py — runs before any test collection.

Ensures the repo root is on sys.path so `import web.app.search` works cleanly.
`web` does not conflict with any stdlib module, so no sys.modules hack is needed.
"""

import sys
import os

sys.path.insert(0, os.path.dirname(__file__))
