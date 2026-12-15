#!/bin/zsh
set -eu
umask 077

source_dir=${0:A:h}
destination="$HOME/Library/Application Support/DoubleCheck/quick-start"
[[ -x "$HOME/Desktop/DoubleCheck/.venv/bin/python" ]] || {
    print -u2 'The existing screenshot service needs its .venv first.'
    exit 1
}
mkdir -p -- "$destination"
[[ -d "$destination" && ! -L "$destination" && -O "$destination" ]] || exit 1
chmod 700 "$destination"

if [[ ! -x "$destination/keychain-helper" ]] ||
    ! cmp -s "$source_dir/keychain.swift" "$destination/keychain.swift"; then
    scratch=$(mktemp -d "$destination/.build.XXXXXX")
    trap 'rm -rf -- "$scratch"' EXIT
    /usr/bin/swiftc -O "$source_dir/keychain.swift" -o "$scratch/keychain-helper"
    /usr/bin/codesign --force --sign - --identifier io.github.rao305.doublecheck.quickstart "$scratch/keychain-helper"
    /usr/bin/codesign --verify "$scratch/keychain-helper"
    /usr/bin/install -m 700 "$scratch/keychain-helper" "$destination/keychain-helper"
    /usr/bin/install -m 600 "$source_dir/keychain.swift" "$destination/keychain.swift"
fi
/usr/bin/install -m 600 "$source_dir/quickstart.py" "$destination/quickstart.py"
/usr/bin/install -m 700 "$source_dir/doublecheck.zsh" "$destination/doublecheck"
print "Installed DoubleCheck quick start in $destination"
