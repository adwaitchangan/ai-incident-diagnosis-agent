import os
import sys

# Make `src/` importable without an editable install, so tests run anywhere.
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
os.environ.setdefault("RUNBOOKS_DIR", os.path.join(ROOT, "runbooks"))
