import 'language.dart';
import 'package:flutter/material.dart';

enum Scene {
  fuji('Mount Fuji', 0xff5855d6),
  forest('Forest', 0xff14865d),
  beach('Beach', 0xff008ca9),
  sakura('Sakura', 0xffce4981),
  aurora('Aurora', 0xff8852db),
  plain('Plain', 0xff4267dc);

  const Scene(this.label, this.rgb);
  final String label;
  final int rgb;
}

ThemeData ledgerTheme(Brightness brightness, Scene scene, Color plain) {
  final fuji = scene == Scene.fuji;
  final seed = scene == Scene.plain ? plain : Color(scene.rgb);
  final generated = ColorScheme.fromSeed(
    seedColor: seed,
    brightness: brightness,
    dynamicSchemeVariant: fuji
        ? DynamicSchemeVariant.tonalSpot
        : HSLColor.fromColor(seed).saturation < .06
        ? DynamicSchemeVariant.monochrome
        : DynamicSchemeVariant.fidelity,
  );

  final dark = brightness == Brightness.dark;
  final page = !fuji
      ? (Color.alphaBlend(
          generated.primary.withValues(alpha: dark ? .045 : .06),
          generated.surface,
        ))
      : dark
      ? const Color(0xff101322)
      : const Color(0xfff2f4fb);
  final panel = !fuji
      ? (dark ? generated.surfaceContainer : Colors.white)
      : dark
      ? const Color(0xff1b2034)
      : Colors.white;
  final line = !fuji
      ? generated.outlineVariant
      : dark
      ? const Color(0xff323950)
      : const Color(0xffdce1ef);
  final ink = !fuji
      ? generated.onSurface
      : dark
      ? const Color(0xfff4f6ff)
      : const Color(0xff17203c);
  final muted = !fuji
      ? generated.onSurfaceVariant
      : dark
      ? const Color(0xffb0bad3)
      : const Color(0xff53617c);
  final accent = !fuji
      ? generated.primary
      : dark
      ? const Color(0xffb3baff)
      : const Color(0xff494bc4);
  final scheme = !fuji
      ? generated.copyWith(
          surface: panel,
          surfaceContainer: panel,
          surfaceContainerLow: panel,
        )
      : generated.copyWith(
          primary: accent,
          onPrimary: dark ? const Color(0xff141946) : Colors.white,
          surface: panel,
          onSurface: ink,
          onSurfaceVariant: muted,
          surfaceContainerLow: panel,
          surfaceContainer: panel,
          surfaceContainerHighest: dark
              ? const Color(0xff303754)
              : const Color(0xffe8ecfa),
          outline: dark ? const Color(0xff58627f) : const Color(0xffa3aec8),
          outlineVariant: line,
          secondaryContainer: dark
              ? const Color(0xff414981)
              : const Color(0xffdfe3ff),
          onSecondaryContainer: dark ? Colors.white : const Color(0xff232877),
        );
  final theme = ThemeData(
    colorScheme: scheme,
    fontFamily: isJapanese ? 'Noto Sans JP' : 'BalanceManager Roboto',
    fontFamilyFallback: const ['Noto Sans JP'],
    scaffoldBackgroundColor: page,
  );
  final shape = RoundedRectangleBorder(borderRadius: BorderRadius.circular(12));
  OutlineInputBorder outline(Color color, [double width = 1]) =>
      OutlineInputBorder(
        borderRadius: BorderRadius.circular(12),
        borderSide: BorderSide(color: color, width: width),
      );
  return theme.copyWith(
    textTheme: theme.textTheme.copyWith(
      titleLarge: theme.textTheme.titleLarge!.copyWith(
        fontSize: 20,
        letterSpacing: -.4,
        fontWeight: FontWeight.w700,
      ),
      titleMedium: theme.textTheme.titleMedium!.copyWith(
        fontWeight: FontWeight.w600,
      ),
      headlineSmall: theme.textTheme.headlineSmall!.copyWith(
        fontWeight: FontWeight.w700,
        letterSpacing: -.4,
      ),
      bodySmall: theme.textTheme.bodySmall!.copyWith(
        color: muted,
        fontSize: 13,
      ),
    ),
    cardTheme: CardThemeData(
      color: panel,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(16),
        side: BorderSide(color: line),
      ),
    ),
    dialogTheme: DialogThemeData(
      backgroundColor: panel,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(20)),
    ),
    popupMenuTheme: PopupMenuThemeData(
      color: panel,
      shape: shape,
      elevation: 8,
    ),
    filledButtonTheme: FilledButtonThemeData(
      style: FilledButton.styleFrom(
        minimumSize: const Size(64, 44),
        shape: shape,
        textStyle: theme.textTheme.labelLarge!.copyWith(
          fontSize: 15,
          fontWeight: FontWeight.w600,
        ),
      ),
    ),
    segmentedButtonTheme: SegmentedButtonThemeData(
      style: SegmentedButton.styleFrom(
        shape: shape,
        side: BorderSide(color: scheme.outline),
        minimumSize: const Size(0, 40),
      ),
    ),
    inputDecorationTheme: InputDecorationTheme(
      filled: true,
      fillColor: !fuji
          ? page
          : dark
          ? const Color(0xff151a2c)
          : const Color(0xfff9faff),
      labelStyle: TextStyle(color: muted, fontSize: 15),
      border: outline(scheme.outline),
      enabledBorder: outline(scheme.outline.withValues(alpha: .65)),
      focusedBorder: outline(accent, 2),
      contentPadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 15),
    ),
  );
}

Color entryColor(BuildContext context, String kind) {
  final colors = Theme.of(context).colorScheme;
  final dark = colors.brightness == Brightness.dark;
  return switch (kind) {
    'income' => dark ? const Color(0xff64e4bf) : const Color(0xff04745c),
    'expense' => dark ? const Color(0xffffa19c) : const Color(0xffb33843),
    'adjustment' => dark ? const Color(0xffffce89) : const Color(0xff905600),
    'for_others' => dark ? const Color(0xff82d6ff) : const Color(0xff146991),
    _ => colors.primary,
  };
}

class EntryIcon extends StatelessWidget {
  const EntryIcon(this.icon, this.color, {super.key});
  final IconData icon;
  final Color color;
  @override
  Widget build(BuildContext context) => Container(
    width: 38,
    height: 38,
    decoration: BoxDecoration(
      color: color.withValues(alpha: .13),
      borderRadius: BorderRadius.circular(12),
    ),
    child: Icon(icon, color: color, size: 21),
  );
}
