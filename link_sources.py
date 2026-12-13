"""Legacy entry point for doublecheck.link_sources."""

import sys

from _doublecheck_compat import legacy_module

_module = legacy_module("link_sources")

sys.modules[__name__] = _module
