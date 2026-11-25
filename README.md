# reika-theme

The design tokens of [Reika DE](https://github.com/ReikaDE) and the generator
that turns them into installed theme files.

## What it produces

`just build` validates `tokens/tokens.json`, checks every color pair in
`tokens/contrast.toml`, and writes:

| Output | Installed to | Read by |
| --- | --- | --- |
| `build/theme/night.toml`, `build/theme/smog.toml` | `/usr/share/reika/theme/` | The compositor and `Reika.UI`, at run time |
| `build/avalonia/ReikaTokens.axaml` | `/usr/share/reika/theme/avalonia/` | Avalonia previews and tests (`Dark` = Night, `Light` = Smog) |

The build fails, and writes nothing, if a color lacks a value for a theme, a
reference (`{surface-000}`) does not resolve, a value does not parse, or a
pair falls below its contrast minimum.

## Theme file format

One TOML file per theme, `format = 1`:

- `[color]`: CSS hex, `#rrggbb` or `#rrggbbaa` (straight alpha, sRGB).
- `[shadow]`: each token is a list of layers `{ x, y, blur, spread, sigma,
  color }`. `blur` is the CSS box-shadow blur radius and `sigma` the Gaussian
  standard deviation (`blur / 2`); renderers should use `sigma`.
- `[spacing]`, `[radius]`, `[size]`: logical pixels.
- `[font]`: family lists, CSS generic families included.
- `[type.<style>]`: `family` (a key of `[font]`), `size`, `line-height`,
  `weight`, `letter-spacing` (em).

Avalonia converts box-shadow blur to a Gaussian differently from CSS
(`0.288675 * blur + 0.5`), so the dictionary's blur values are converted to
give the same `sigma`.

## Contrast

`tokens/contrast.toml` lists the pairs the token notes promise, for example
ink on every surface at 11:1 or more, and `on-neon` on every neon fill. Ratios
are WCAG 2 contrast ratios; translucent grounds are composited over the
backdrops listed in `over`. `just contrast` prints every pair.

## Recipes

```sh
just build            # generate into build/
just test             # build, then the generator's unit tests
just check-avalonia   # compile and load the Avalonia dictionary (needs .NET 10)
just install          # into $DESTDIR$PREFIX/share/reika/theme
```

The generator needs only Python 3.11 or newer.

## License

MIT, see `LICENSES/`.
