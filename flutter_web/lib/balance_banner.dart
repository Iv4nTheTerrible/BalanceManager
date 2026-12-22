import 'language.dart';
import 'dart:math' as math;
import 'package:flutter/material.dart';
import 'ledger.dart';
import 'appearance.dart';
import 'landscapes.dart';

class BalancePanel extends StatelessWidget {
  const BalancePanel({
    super.key,
    required this.scene,
    required this.plain,
    required this.balance,
    required this.count,
    required this.onAccounts,
  });
  final Scene scene;
  final Color plain;
  final String balance;
  final int count;
  final VoidCallback onAccounts;

  @override
  Widget build(BuildContext context) {
    final foreground = scene == Scene.plain && plain.computeLuminance() > .179
        ? Colors.black
        : Colors.white;
    return SizedBox(
      width: double.infinity,
      child: ClipRRect(
        borderRadius: BorderRadius.circular(20),
        child: CustomPaint(
          painter: bannerPainter(
            scene,
            Theme.of(context).brightness == Brightness.dark,
            plain,
          ),
          child: LayoutBuilder(
            builder: (context, box) {
              final narrow = box.maxWidth < 550;
              return Padding(
                padding: EdgeInsets.fromLTRB(narrow ? 20 : 32, 22, 16, 12),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      tr('Total balance'),
                      style: TextStyle(
                        color: foreground,
                        fontSize: 16,
                        fontWeight: FontWeight.w500,
                      ),
                    ),
                    const SizedBox(height: 4),
                    SizedBox(
                      width: box.maxWidth * .53,
                      child: FittedBox(
                        fit: BoxFit.scaleDown,
                        alignment: Alignment.centerLeft,
                        child: Text(
                          yen(balance),
                          style: TextStyle(
                            fontSize: narrow ? 34 : 44,
                            letterSpacing: -1,
                            fontWeight: FontWeight.bold,
                            color: foreground,
                          ),
                        ),
                      ),
                    ),
                    const SizedBox(height: 4),
                    TextButton.icon(
                      onPressed: onAccounts,
                      style: TextButton.styleFrom(
                        foregroundColor: foreground,
                        padding: EdgeInsets.zero,
                      ),
                      iconAlignment: IconAlignment.end,
                      icon: const Icon(Icons.chevron_right, size: 17),
                      label: Text(
                        (isJapanese
                            ? '口座一覧（${count}件）'
                            : '$count active ${count == 1 ? "account" : "accounts"}'),
                      ),
                    ),
                  ],
                ),
              );
            },
          ),
        ),
      ),
    );
  }
}

CustomPainter bannerPainter(Scene scene, bool dark, Color plain) =>
    scene == Scene.fuji ? _Fuji(dark) : Landscape(scene, dark, plain);

// Keep the peak and sun together as the available width changes.
class _Fuji extends CustomPainter {
  const _Fuji(this.dark);
  final bool dark;

  @override
  void paint(Canvas canvas, Size size) {
    final bounds = Offset.zero & size;
    final base = dark ? const Color(0xff252957) : const Color(0xff4145a2);
    final ink = Paint();
    void gradient(Gradient gradient) =>
        canvas.drawRect(bounds, ink..shader = gradient.createShader(bounds));
    gradient(
      LinearGradient(
        begin: Alignment.topCenter,
        end: Alignment.bottomCenter,
        colors: dark
            ? const [
                Color(0xff292f79),
                Color(0xff806abd),
                Color(0xffffac99),
                Color(0xfff8a67d),
              ]
            : const [
                Color(0xff737ee2),
                Color(0xffbeb8fb),
                Color(0xffffd2ad),
                Color(0xffffeca0),
              ],
        stops: const [0, .46, .77, 1],
      ),
    );
    canvas.save();
    final scale = math.min(size.width / 570, size.height / 180);
    canvas.translate(size.width, size.height);
    canvas.scale(scale);
    canvas.translate(-700, -180);
    final sky = Paint();
    const sun = Offset(612, 69);
    for (final radius in [59.0, 43.0, 30.0]) {
      canvas.drawCircle(
        sun,
        radius,
        sky
          ..color = Color(
            radius == 30 ? (dark ? 0xffffd7b3 : 0xfffff3cd) : 0x25ffecce,
          ),
      );
    }
    if (dark) {
      final random = math.Random(42);
      for (int i = 0; i < 65; i++) {
        final star = Offset(
          random.nextDouble() * 700,
          random.nextDouble() * 92,
        );
        if ((star - sun).distance > 33)
          canvas.drawCircle(
            star,
            random.nextDouble() + .35,
            sky..color = const Color(0x9affffff),
          );
      }
    }
    void layer(int color, List<double> points) {
      final path = Path()..moveTo(points.first, points[1]);
      for (int i = 2; i < points.length; i += 2) {
        path.lineTo(points[i], points[i + 1]);
      }
      canvas.drawPath(path..close(), sky..color = Color(color));
    }

    // Distant ridges, two slopes and the snow line.
    // dart format off
    layer(dark ? 0xff7867ac : 0xff9994d9, [
      -800, 125, 154, 115, 200, 123, 283, 90, 320, 105, 360, 99,
      470, 133, 589, 105, 611, 113, 700, 86, 700, 180, -800, 180,
    ]);
    layer(dark ? 0xff4e5299 : 0xff737bc7, [
      185, 178, 340, 128, 404, 96, 451, 64, 474, 42, 499, 42,
      533, 73, 572, 101, 640, 137, 700, 180,
    ]);
    layer(dark ? 0xff333b7d : 0xff535ca9, [
      229, 176, 361, 132, 418, 95, 489, 44, 475, 79, 499, 64,
      552, 128, 620, 179,
    ]);
    layer(0xffd7ddff, [
      416, 88, 451, 64, 474, 42, 499, 42, 533, 73, 554, 88,
      515, 71, 519, 82, 493, 60, 471, 83, 480, 61, 445, 86,
      461, 67,
    ]);
    layer(0xfffff3ef, [
      491, 44, 499, 42, 533, 73, 554, 88, 515, 71, 519, 82,
      493, 60, 483, 68,
    ]);
    layer(dark ? 0xff353975 : 0xff535eb0, [
      -800, 132, 170, 116, 253, 138, 304, 122, 391, 145, 525, 158,
      590, 134, 635, 129, 700, 106, 700, 180, -800, 180,
    ]);
    layer(dark ? 0xff202753 : 0xff384583, [
      -800, 147, 124, 135, 233, 154, 340, 147, 455, 170, 540, 157,
      592, 148, 621, 150, 700, 126, 700, 180, -800, 180,
    ]);
    // dart format on
    for (int x = 515; x < 710; x += 4) {
      final y = 170 - (x - 515) * .18;
      final h = 5 + (x % 17) * .9;
      layer(dark ? 0xff202753 : 0xff384583, [
        x - 5.0,
        y + 9,
        x.toDouble(),
        y - h,
        x + 5.0,
        y + 9,
      ]);
    }
    canvas.restore();
    gradient(
      LinearGradient(
        colors: [base, base.withValues(alpha: .94), base.withValues(alpha: 0)],
        stops: [0, .38, size.width < 700 ? .68 : .76],
      ),
    );
  }

  @override
  bool shouldRepaint(_Fuji old) => old.dark != dark;
}
