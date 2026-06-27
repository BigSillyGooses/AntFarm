"""Make the local ``rigs`` helper module importable under importlib mode.

Mirrors the C1 assembly tests' pattern: with ``--import-mode=importlib`` the test dir
is not implicitly on ``sys.path``, so a sibling helper module (the shared in-test rigs)
must be put there explicitly.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
