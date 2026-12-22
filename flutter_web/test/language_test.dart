import 'package:balance_manager_web/language.dart';
import 'package:balance_manager_web/ledger.dart';
import 'package:balance_manager_web/transaction_search.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  tearDown(() => isJapanese = true);

  test('school labels match the Japanese panels', () {
    expect(['In', 'Out', 'Transfer', 'Others'].map(tr), [
      '収入',
      '支出',
      '振替',
      '記録のみ',
    ]);
    expect(tr('Total balance'), '合計残高');
    expect(tr('Description (optional)'), 'メモ（任意）');
    expect(displayDate('2026-12-19'), '2026/12/19');
    expect(accountLabel('Cash'), '現金');
    expect(accountLabel('Home'), 'Home');
    expect(serverText('Insufficient funds in Cash.'), '現金の残高が不足しています。');
    isJapanese = false;
    expect(tr('Others'), 'Others');
    expect(accountLabel('Cash'), 'Cash');
  });

  test('switching languages keeps filters, amounts and notes unchanged', () {
    final ledger = Ledger({
      'balance': '29200',
      'today': '2026-12-19',
      'accounts': [],
      'transactions': [
        {
          'id': '1',
          'uuid': 'sample',
          'account_id': '1',
          'account_name': 'Cash',
          'description': '昼食',
          'date': '2026-12-19',
          'amount': '800',
          'kind': 'expense',
          'deleted': false,
          'locked': false,
        },
      ],
    });
    final filter = TransactionSearch()..kind = 'Out';
    expect(filter.results(ledger).single.details, contains('現金'));
    isJapanese = false;
    final row = filter.results(ledger).single;
    expect(row.details, contains('Cash'));
    expect(row.label, '昼食');
    expect(row.signedAmount, '−¥800');
  });
}
