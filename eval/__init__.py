"""Evaluation framework for the application compiler.

Importing this package puts the backend `app` package on the import path so the
eval modules can `import app.*`. Run with:

    python -m eval.run_eval        # from the appcompiler/ directory
"""

import os
import sys

_BACKEND = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend"))
if _BACKEND not in sys.path:
    sys.path.insert(0, _BACKEND)
