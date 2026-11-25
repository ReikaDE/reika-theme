# SPDX-FileCopyrightText: 2026 ReikaDE contributors
# SPDX-License-Identifier: MIT

prefix := env("PREFIX", "/usr/local")
destdir := env("DESTDIR", "")
python := env("PYTHON", "python3")

default:
    @just --list

# Validates the tokens, checks contrast, and writes build/theme and build/avalonia.
build:
    {{python}} generator/reika_theme.py --tokens tokens/tokens.json --contrast tokens/contrast.toml --out build

# Prints every contrast pair with its ratio.
contrast:
    {{python}} generator/reika_theme.py --out build -v

test: build
    {{python}} -m unittest discover -s tests

# Compiles the Avalonia dictionary with Avalonia's XAML compiler and checks values (needs .NET 10).
check-avalonia: build
    dotnet run --project tests/avalonia -c Release

lint:
    reuse lint

# Theme files go where the compositor and Reika.UI look for them.
install: build
    install -Dm644 -t "{{destdir}}{{prefix}}/share/reika/theme" build/theme/*.toml
    install -Dm644 -t "{{destdir}}{{prefix}}/share/reika/theme/avalonia" build/avalonia/ReikaTokens.axaml
