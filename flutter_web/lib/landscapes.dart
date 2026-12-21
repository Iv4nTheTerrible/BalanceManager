import 'dart:math' as math;
import 'package:flutter/material.dart';
import 'appearance.dart';

class Landscape extends CustomPainter {
  const Landscape(this.scene, this.dark, this.plain);
  final Scene scene;
  final bool dark;
  final Color plain;

  @override
  void paint(Canvas canvas, Size size) {
    final bounds = Offset.zero & size;
    if (scene == Scene.plain) {
      canvas.drawRect(bounds, Paint()..color = plain);
      return;
    }
    final (base, sky, horizon) = switch (scene) {
      Scene.forest =>
        dark
            ? (0xff0e3434, 0xff185459, 0xff99d8ab)
            : (0xff155941, 0xff7acca9, 0xffffefaf),
      Scene.beach =>
        dark
            ? (0xff113656, 0xff454587, 0xffff9578)
            : (0xff006581, 0xff41bdee, 0xfffff1be),
      Scene.sakura =>
        dark
            ? (0xff492042, 0xff663466, 0xffef96af)
            : (0xff90345c, 0xfff3accc, 0xffffe3ce),
      _ =>
        dark
            ? (0xff23164a, 0xff211655, 0xff4975ac)
            : (0xff52378a, 0xff858ae8, 0xffffc9da),
    };
    canvas.drawRect(
      bounds,
      Paint()
        ..shader = LinearGradient(
          begin: Alignment.topCenter,
          end: Alignment.bottomCenter,
          colors: [Color(sky), Color(horizon)],
        ).createShader(bounds),
    );
    canvas.save();
    // Anchor the art to the right, leaving room for the balance on wide screens.
    final scale = math.min(size.width / 460, size.height / 180);
    canvas.translate(size.width - 500 * scale, size.height - 180 * scale);
    canvas.scale(scale);
    final rng = math.Random(71);
    double rand(double max) => rng.nextDouble() * max;
    void circle(double x, double y, double r, int color) =>
        canvas.drawCircle(Offset(x, y), r, Paint()..color = Color(color));
    void shape(Path p, int color) =>
        canvas.drawPath(p, Paint()..color = Color(color));
    void line(Path p, int color, double width) => canvas.drawPath(
      p,
      Paint()
        ..color = Color(color)
        ..strokeWidth = width
        ..style = PaintingStyle.stroke
        ..strokeCap = StrokeCap.round,
    );
    void disc(double x, double y, double r, int color) {
      circle(x, y, r * 1.8, 0x17fffcef);
      circle(x, y, r * 1.3, 0x25fffcef);
      circle(x, y, r, color);
    }

    if (dark) {
      for (int i = 0; i < 85; i++) {
        circle(rand(500), rand(110), rand(1) + .25, 0xbaffffff);
      }
    }
    switch (scene) {
      case Scene.forest:
        disc(350, 59, 27, dark ? 0xffe1ffe4 : 0xfffff9c7);
        // Extend all ridges past the left edge even on wide dashboards.
        final left = 500 - size.width / scale;
        for (int j = 0; j < 3; j++) {
          final color = (dark
              ? [0xff397571, 0xff185054, 0xff0c363a]
              : [0xff65a488, 0xff267961, 0xff104e45])[j];
          final step = 6 + j * 5;
          final start = -10.0 + math.min(0, (left / step).floor()) * step;
          final ridge = Path()..moveTo(start, 220);
          // Keep the original trees in place when the viewport changes.
          final extraTrees = math.Random(100 + j);
          for (double x = start; x < 530; x += step) {
            final y = 111 + j * 31 + 18 * math.sin(x / 57 + j * 2);
            ridge.lineTo(x, y);
            final variation = x < -10 ? extraTrees.nextDouble() * 19 : rand(19);
            final h = 12 + variation + j * 9 + (x > 407 ? (x - 407) * .64 : 0);
            final w = h * .21;
            final path = Path();
            for (int k = 0; k < 4; k++) {
              final a = y - h + k * h * .19, b = w * (.52 + k * .17);
              path.moveTo(x, a);
              path.lineTo(x - b, a + h * .46);
              path.lineTo(x + b, a + h * .46);
              path.close();
            }
            shape(path, color);
          }
          shape(
            ridge
              ..lineTo(530, 220)
              ..close(),
            color,
          );
        }
      case Scene.beach:
        disc(337, 85, 32, dark ? 0xffffce87 : 0xfffff7ce);
        shape(
          Path()..addRect(const Rect.fromLTWH(-1200, 101, 1700, 80)),
          dark ? 0xff24618b : 0xff15b4be,
        );
        for (int i = 0; i < 100; i++) {
          final y = 102 + rand(65), x = i % 2 == 0 ? rand(500) : 309 + rand(52);
          line(
            Path()
              ..moveTo(x, y)
              ..relativeLineTo(rand(30), 0),
            (x - 335).abs() < 36 ? 0xaffff1af : 0x52ffffff,
            rand(2) + .6,
          );
        }
        final shore = Path()
          ..moveTo(155, 185)
          ..quadraticBezierTo(264, 143, 392, 148)
          ..quadraticBezierTo(470, 148, 510, 121)
          ..lineTo(510, 185)
          ..close();
        shape(shore, dark ? 0xff95617a : 0xffffcf8d);
        line(shore, 0xccfffcdf, 4);
        final palm = dark ? 0xff191e43 : 0xff06605e;
        shape(
          Path()
            ..moveTo(489, 164)
            ..quadraticBezierTo(482, 89, 432, 55)
            ..quadraticBezierTo(468, 94, 475, 165)
            ..close(),
          palm,
        );
        for (final tip in [
          const Offset(363, 65),
          const Offset(382, 32),
          const Offset(411, 14),
          const Offset(485, 18),
          const Offset(511, 55),
          const Offset(476, 84),
          const Offset(391, 98),
        ]) {
          final mid = Offset.lerp(const Offset(432, 55), tip, .56)!;
          shape(
            Path()
              ..moveTo(432, 55)
              ..quadraticBezierTo(mid.dx, mid.dy - 36, tip.dx, tip.dy)
              ..quadraticBezierTo(mid.dx, mid.dy - 9, 432, 55),
            palm,
          );
        }
      case Scene.sakura:
        disc(317, 80, 41, dark ? 0xffffe5cf : 0xfffff5e9);
        for (int j = 0; j < 2; j++) {
          shape(
            Path()
              ..moveTo(100, 185)
              ..quadraticBezierTo(237, 94 + j * 34, 341, 142 + j * 18)
              ..quadraticBezierTo(441, 165, 515, 106 + j * 24)
              ..lineTo(515, 185)
              ..close(),
            j == 0 ? 0x687e416f : 0x99723463,
          );
        }
        for (int i = 0; i < 45; i++) {
          canvas.save();
          canvas.translate(rand(500), rand(180));
          canvas.rotate(rand(3));
          canvas.drawOval(
            const Rect.fromLTWH(0, 0, 8, 4),
            Paint()..color = const Color(0xccffe0eb),
          );
          canvas.restore();
        }
        for (int j = 0; j < 5; j++) {
          final end = Offset(226 + j * 57, 12 + j * 19);
          final branch = Path()
            ..moveTo(515, 26)
            ..quadraticBezierTo(420, 12, end.dx, end.dy);
          line(branch, 0xff50263d, 5);
          for (int i = 0; i < 21; i++) {
            final x = end.dx + rand(64) - 22, y = end.dy + rand(39) - 20;
            for (int k = 0; k < 5; k++) {
              circle(
                x + 5 * math.cos(k * 1.257),
                y + 5 * math.sin(k * 1.257),
                4.4,
                [0xfff579a3, 0xffffbbd2, 0xffffdfeb][i % 3],
              );
            }
            circle(x, y, 2, 0xffffd677);
          }
        }
      case Scene.aurora:
        for (int j = 0; j < 2; j++) {
          final glow = j == 0
              ? const Color(0xff54ffd2)
              : const Color(0xffbd8aff);
          for (int x = 120; x <= 500; x++) {
            final y =
                64 +
                24 * math.sin(x / 47 + j * .6) +
                14 * math.cos(x / 38) +
                j * 20;
            final height = 40 + rand(32);
            final end = Offset(x.toDouble(), y);
            final start = end - Offset(14, height);
            canvas.drawLine(
              start,
              end,
              Paint()
                ..strokeWidth = 1.6
                ..shader = LinearGradient(
                  begin: Alignment.topCenter,
                  end: Alignment.bottomCenter,
                  colors: [
                    glow.withValues(alpha: 0),
                    glow.withValues(alpha: .42 + rand(.45)),
                  ],
                ).createShader(Rect.fromPoints(start, end)),
            );
          }
        }
        for (int i = 0; i < 5; i++) {
          final x = 146 + i * 87.0, y = 80 + rand(52);
          shape(
            Path()
              ..moveTo(x - 135, 180)
              ..lineTo(x, y)
              ..lineTo(x + 125, 180)
              ..close(),
            dark ? 0xff41437d : 0xffe9eaff,
          );
          shape(
            Path()
              ..moveTo(x, y)
              ..lineTo(x + 125, 180)
              ..lineTo(x + 7, 180)
              ..lineTo(x + 19, y + 43)
              ..close(),
            dark ? 0xff212352 : 0xff8485c4,
          );
          shape(
            Path()
              ..moveTo(x - 42, y + (180 - y) * .31)
              ..lineTo(x, y)
              ..lineTo(x + 32, y + (180 - y) * .256)
              ..lineTo(x + 3, y + 10)
              ..lineTo(x - 12, y + 25)
              ..lineTo(x - 10, y + 15)
              ..close(),
            0xfff0efff,
          );
        }
      default:
        break;
    }
    canvas.restore();
    canvas.drawRect(
      bounds,
      Paint()
        ..shader = LinearGradient(
          colors: [
            Color(base),
            Color(base).withValues(alpha: .97),
            Color(base).withValues(alpha: 0),
          ],
          stops: const [0, .37, .73],
        ).createShader(bounds),
    );
  }

  @override
  bool shouldRepaint(Landscape old) =>
      old.scene != scene || old.dark != dark || old.plain != plain;
}
