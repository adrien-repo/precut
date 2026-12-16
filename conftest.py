import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
# Tests run offline against the cached model catalog. Run `precut update` once first
# (the GitHub workflow does), or set PRECUT_PRICES to a local copy of the LiteLLM file.
os.environ.setdefault("PRECUT_OFFLINE", "1")
os.environ.setdefault("PRECUT_QUIET", "1")
