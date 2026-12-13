"""Legacy entry point for doublecheck.link_check."""

import sys

from _doublecheck_compat import legacy_module

_module = legacy_module("link_check")

sys.modules[__name__] = _module
