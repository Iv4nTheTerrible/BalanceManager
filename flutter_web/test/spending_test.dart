import 'package:balance_manager_web/language.dart';
import 'package:balance_manager_web/reports.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  tearDown(() => isJapanese = true);
  testWidgets('Empty periods and compact Japanese legend', (tester) async {
    await tester.pumpWidget(
      const MaterialApp(
        home: Scaffold(body: SpendingChart(entries: [])),
      ),
    );
    expect(find.text('この期間の支出はありません。'), findsOneWidget);
    await tester.pumpWidget(
      const MaterialApp(
        home: Scaffold(
          body: SizedBox(
            width: 320,
            child: SpendingChart(
              entries: [(memo: '', amount: '900'), (memo: null, amount: '100')],
            ),
          ),
        ),
      ),
    );
    expect(find.text('メモなし'), findsOneWidget);
    expect(find.text('その他（6位以下）'), findsOneWidget);
    expect(find.text('90.0%'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });
  testWidgets('Single slice in English', (tester) async {
    isJapanese = false;
    await tester.pumpWidget(
      const MaterialApp(
        home: Scaffold(
          body: SpendingChart(entries: [(memo: 'Lunch', amount: '800')]),
        ),
      ),
    );
    expect(find.text('Spending by memo'), findsOneWidget);
    expect(find.text('100.0%'), findsOneWidget);
  });
}
