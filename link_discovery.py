"""Legacy entry point for doublecheck.link_discovery."""

import sys

from _doublecheck_compat import legacy_module

_module = legacy_module("link_discovery")

sys.modules[__name__] = _module
