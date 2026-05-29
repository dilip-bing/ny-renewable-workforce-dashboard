"""
Root-level Streamlit Cloud entry point.

Streamlit Cloud auto-detects this file when it sits at the repo root,
so you don't need to configure a custom main-file path in the dashboard.

All source code lives in app/ and pipeline/ — this file just wires them up.
"""
import sys
from pathlib import Path

# Make sure the project root is on the import path
root = Path(__file__).parent
if str(root) not in sys.path:
    sys.path.insert(0, str(root))

from app.main import main

main()
