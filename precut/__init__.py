"""PreCut: cut over before your model is cut off.

Know when the AI models your code depends on retire, then replay your real requests on the
replacement and cheaper alternatives before you switch.
"""
from .catalog import find, load, successor_of, upcoming
from .cases import Case, load as load_cases
from .compare import compare
from .run import rehearse, resolve, verdict
from .scan import scan, status

__all__ = ["find", "load", "successor_of", "upcoming", "Case", "load_cases", "compare",
           "rehearse", "resolve", "verdict", "scan", "status"]
__version__ = "0.1.12"
