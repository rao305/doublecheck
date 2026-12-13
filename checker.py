"""Legacy entry point for doublecheck.checker."""

import sys

from _doublecheck_compat import legacy_module

_module = legacy_module("checker")

sys.modules[__name__] = _module
