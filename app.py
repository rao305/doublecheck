"""Legacy entry point for doublecheck.app."""

import sys

from _doublecheck_compat import legacy_module

_module = legacy_module("app")

sys.modules[__name__] = _module
