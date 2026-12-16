#!/bin/sh
# SPDX-FileCopyrightText: 2026 ReikaDE contributors
# SPDX-License-Identifier: MIT
#
# Checks the installed package: both themes, the Avalonia dictionary, and
# that each theme file has its tokens. CI runs it after installing the
# package; ROOT checks a package unpacked elsewhere.
set -eu
root=${ROOT:-}

for file in usr/share/reika/theme/night.toml usr/share/reika/theme/smog.toml \
    usr/share/reika/theme/avalonia/ReikaTokens.axaml usr/share/licenses/reika-theme/MIT.txt; do
    [ -s "$root/$file" ] || { echo "missing or empty: /$file" >&2; exit 1; }
done
for theme in night smog; do
    grep -q '^\[color\]' "$root/usr/share/reika/theme/$theme.toml" \
        || { echo "$theme.toml has no [color] table" >&2; exit 1; }
done
echo "reika-theme: both themes and the Avalonia dictionary are there"
