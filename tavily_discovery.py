"""Legacy entry point for doublecheck.tavily_discovery."""

import sys

from _doublecheck_compat import legacy_module

_module = legacy_module("tavily_discovery")

sys.modules[__name__] = _module
