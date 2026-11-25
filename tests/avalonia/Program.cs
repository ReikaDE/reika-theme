// SPDX-FileCopyrightText: 2026 ReikaDE contributors
// SPDX-License-Identifier: MIT

using Avalonia;
using Avalonia.Controls;
using Avalonia.Headless;
using Avalonia.Markup.Xaml;
using Avalonia.Media;
using Avalonia.Styling;

// The XAML loader needs Avalonia's services; the headless platform provides them.
AppBuilder.Configure<Application>().UseHeadless(new AvaloniaHeadlessPlatformOptions()).SetupWithoutStarting();

var dict = (ResourceDictionary)AvaloniaXamlLoader.Load(
    new Uri("avares://ReikaTheme.AvaloniaCheck/ReikaTokens.axaml"));

var failures = 0;
void Expect<T>(string key, ThemeVariant? variant, Func<T, bool> ok, string what)
{
    if (dict.TryGetResource(key, variant, out var value) && value is T typed && ok(typed))
        return;
    Console.Error.WriteLine($"FAIL {key} ({variant?.Key ?? "any"}): expected {what}, got {value ?? "nothing"}");
    failures++;
}

Expect<Color>("Reika.Color.Cyan", ThemeVariant.Dark, c => c == Color.Parse("#00e5ff"), "#00e5ff");
Expect<Color>("Reika.Color.Cyan", ThemeVariant.Light, c => c == Color.Parse("#005a69"), "#005a69");
Expect<Color>("Reika.Color.CyanHaze", ThemeVariant.Dark, c => c.A == 36, "alpha 36 (0.14)");
Expect<Color>("Reika.Color.OnNeon", ThemeVariant.Dark, c => c == Color.Parse("#06060c"), "resolved {surface-000}");
Expect<ISolidColorBrush>("Reika.Brush.Ink", ThemeVariant.Light, b => b.Color == Color.Parse("#1d1410"), "#1d1410");
Expect<BoxShadows>("Reika.Shadow.GlowCyan", ThemeVariant.Dark,
    s => s.Count == 2 && s[0].Spread == 1 && Math.Abs(s[1].Blur - 19.05) < 0.001, "two layers, glow blur 19.05");
Expect<BoxShadows>("Reika.Shadow.Elevation", ThemeVariant.Light, s => s[0].OffsetY == 18, "offset y 18");
Expect<double>("Reika.Size.PanelThickness", null, v => v == 44, "44");
Expect<double>("Reika.Radius.Chamfer", null, v => v == 10, "10");
Expect<FontFamily>("Reika.Font.Ui", null,
    f => f.FamilyNames.Contains("Chakra Petch") && f.FamilyNames.Contains("Noto Sans JP"), "Chakra Petch, Noto Sans JP");
Expect<FontWeight>("Reika.Type.Display.Weight", null, w => w == FontWeight.SemiBold, "SemiBold");
Expect<double>("Reika.Type.Label.LetterSpacing", null, v => Math.Abs(v - 1.4) < 0.001, "1.4 (0.14em at 10px)");

Console.WriteLine(failures == 0 ? "avalonia: ok" : $"avalonia: {failures} failures");
return failures == 0 ? 0 : 1;
