#!/bin/zsh
set +x
set -eu
exec "$HOME/Desktop/DoubleCheck/.venv/bin/python" -IB "${0:A:h}/quickstart.py" "$@"
