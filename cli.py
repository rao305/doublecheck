"""Legacy entry point for doublecheck.cli."""

import sys

from _doublecheck_compat import legacy_module

_module = legacy_module("cli")

if __name__ == "__main__":
    raise SystemExit(_module.main())

sys.modules[__name__] = _module
