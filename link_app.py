"""Legacy entry point for doublecheck.link_app."""

import sys

from _doublecheck_compat import legacy_module

_module = legacy_module("link_app")

sys.modules[__name__] = _module
