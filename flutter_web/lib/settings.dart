import 'language.dart';
import 'package:flutter/material.dart';
import 'appearance.dart';
import 'balance_banner.dart';

class AppearanceSettings extends StatelessWidget {
  const AppearanceSettings({
    super.key,
    required this.scene,
    required this.onLanguage,
    required this.plain,
    required this.dark,
    required this.toggle,
    required this.onScene,
    required this.onColor,
  });
  final Scene scene;
  final ValueChanged<bool> onLanguage;
  final Color plain;
  final bool dark;
  final VoidCallback toggle;
  final ValueChanged<Scene> onScene;
  final ValueChanged<Color> onColor;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return SingleChildScrollView(
      padding: const EdgeInsets.symmetric(vertical: 24),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          DropdownButtonFormField<bool>(
            key: ValueKey(isJapanese),
            initialValue: isJapanese,
            decoration: InputDecoration(labelText: '言語 / Language'),
            items: [
              DropdownMenuItem(value: true, child: Text('日本語')),
              DropdownMenuItem(value: false, child: Text('English')),
            ],
            onChanged: (value) {
              if (value != null) onLanguage(value);
            },
          ),
          const SizedBox(height: 24),
          Wrap(
            alignment: WrapAlignment.spaceBetween,
            crossAxisAlignment: WrapCrossAlignment.center,
            spacing: 16,
            runSpacing: 8,
            children: [
              Text(tr('Appearance'), style: theme.textTheme.headlineSmall),
              SegmentedButton<bool>(
                showSelectedIcon: false,
                segments: [
                  ButtonSegment(
                    value: false,
                    icon: Icon(Icons.light_mode_outlined),
                    label: Text(tr('Light')),
                  ),
                  ButtonSegment(
                    value: true,
                    icon: Icon(Icons.dark_mode_outlined),
                    label: Text(tr('Dark')),
                  ),
                ],
                selected: {dark},
                onSelectionChanged: (s) {
                  if (s.single != dark) toggle();
                },
              ),
            ],
          ),
          const SizedBox(height: 24),
          LayoutBuilder(
            builder: (context, box) {
              final columns = box.maxWidth >= 820
                  ? 3
                  : box.maxWidth >= 320
                  ? 2
                  : 1;
              final width = (box.maxWidth - 16 * (columns - 1)) / columns;
              return Wrap(
                spacing: 16,
                runSpacing: 16,
                children: [
                  for (final item in Scene.values)
                    SizedBox(
                      width: width,
                      child: Semantics(
                        selected: item == scene,
                        button: true,
                        child: Material(
                          clipBehavior: Clip.antiAlias,
                          color: theme.colorScheme.surface,
                          shape: RoundedRectangleBorder(
                            borderRadius: BorderRadius.circular(16),
                            side: BorderSide(
                              width: item == scene ? 2 : 1,
                              color: item == scene
                                  ? theme.colorScheme.primary
                                  : theme.colorScheme.outlineVariant,
                            ),
                          ),
                          child: InkWell(
                            onTap: () => onScene(item),
                            child: Column(
                              children: [
                                ClipRect(
                                  child: CustomPaint(
                                    size: Size(
                                      width,
                                      (width * .36).clamp(80, 150),
                                    ),
                                    painter: bannerPainter(item, dark, plain),
                                  ),
                                ),
                                Padding(
                                  padding: const EdgeInsets.all(14),
                                  child: Row(
                                    children: [
                                      Expanded(
                                        child: Text(
                                          tr(item.label),
                                          style: theme.textTheme.titleMedium,
                                        ),
                                      ),
                                      Icon(
                                        item == scene
                                            ? Icons.check_circle_rounded
                                            : Icons.radio_button_unchecked,
                                        color: item == scene
                                            ? theme.colorScheme.primary
                                            : theme.colorScheme.outline,
                                        size: 20,
                                      ),
                                    ],
                                  ),
                                ),
                              ],
                            ),
                          ),
                        ),
                      ),
                    ),
                ],
              );
            },
          ),
          if (scene == Scene.plain) ...[
            const SizedBox(height: 18),
            Card(
              margin: EdgeInsets.zero,
              child: Padding(
                padding: const EdgeInsets.all(18),
                child: _PlainPicker(color: plain, onColor: onColor),
              ),
            ),
          ],
        ],
      ),
    );
  }
}

class _PlainPicker extends StatelessWidget {
  const _PlainPicker({required this.color, required this.onColor});
  final Color color;
  final ValueChanged<Color> onColor;
  static const presets = {
    'Purple': 0xff804cc4,
    'Blue': 0xff4267dc,
    'Green': 0xff168463,
    'Orange': 0xffe47d2c,
    'Red': 0xffc23e50,
    'Pink': 0xffdb558e,
    'Gray': 0xff68707d,
    'Monochrome': 0xff242424,
  };
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final rgb = color.toARGB32();
    final hex = rgb.toRadixString(16).substring(2).toUpperCase();
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Text(tr('Plain color'), style: theme.textTheme.titleLarge),
        const SizedBox(height: 14),
        Wrap(
          spacing: 10,
          runSpacing: 10,
          children: [
            for (final e in presets.entries)
              IconButton.filled(
                tooltip: tr(e.key),
                style: IconButton.styleFrom(
                  backgroundColor: Color(e.value),
                  side: BorderSide(color: theme.colorScheme.outlineVariant),
                ),
                onPressed: () => onColor(Color(e.value)),
                icon: Icon(
                  Icons.check,
                  color: rgb != e.value
                      ? Colors.transparent
                      : color.computeLuminance() > .179
                      ? Colors.black
                      : Colors.white,
                ),
              ),
          ],
        ),
        const Divider(height: 32),
        Row(
          children: [
            Expanded(
              child: Text(
                tr('Custom color'),
                style: theme.textTheme.titleMedium,
              ),
            ),
            Container(
              width: 32,
              height: 24,
              decoration: BoxDecoration(
                color: color,
                border: Border.all(color: theme.colorScheme.outline),
                borderRadius: BorderRadius.circular(6),
              ),
            ),
            const SizedBox(width: 10),
            Text('#$hex'),
          ],
        ),
        for (final channel in [('Red', 16), ('Green', 8), ('Blue', 0)])
          Row(
            children: [
              SizedBox(width: 54, child: Text(tr(channel.$1))),
              Expanded(
                child: Semantics(
                  label: tr(channel.$1),
                  child: Slider(
                    value: ((rgb >> channel.$2) & 255).toDouble(),
                    max: 255,
                    divisions: 255,
                    onChanged: (v) => onColor(
                      Color(
                        (rgb & ~(255 << channel.$2)) |
                            (v.round() << channel.$2),
                      ),
                    ),
                  ),
                ),
              ),
              SizedBox(
                width: 32,
                child: Text(
                  ((rgb >> channel.$2) & 255).toString(),
                  textAlign: TextAlign.end,
                ),
              ),
            ],
          ),
      ],
    );
  }
}
