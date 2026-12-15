import 'dart:convert';

import 'package:http/http.dart' as http;

class Account {
  Account(Map<String, dynamic> data)
    : id = data['id'] as String,
      name = data['name'] as String,
      balance = data['balance'] as String;

  final String id;
  final String name;
  final String balance;
}

class Transaction {
  Transaction(Map<String, dynamic> data)
    : id = data['id'] as String,
      accountId = data['account_id'] as String?,
      description = data['description'] as String,
      account = data['account_name'] as String?,
      date = data['date'] as String,
      amount = data['amount'] as String,
      kind = data['kind'] as String;

  final String id;
  final String? accountId;
  final String description;
  final String? account;
  final String date;
  final String amount;
  final String kind;

  bool get forOthers => kind == 'for_others';
  String get typeLabel => switch (kind) {
    'expense' => 'Out',
    'income' => 'In',
    _ => 'For others',
  };
  String get label => description.isEmpty ? typeLabel : description;
  String get signedAmount =>
      '${kind == 'expense'
          ? '−'
          : kind == 'income'
          ? '+'
          : ''}${yen(amount)}';
}

class Ledger {
  Ledger(Map<String, dynamic> data)
    : balance = data['balance'] as String,
      today = data['today'] as String,
      accounts = (data['accounts'] as List)
          .cast<Map<String, dynamic>>()
          .map(Account.new)
          .toList(),
      transactions = (data['transactions'] as List)
          .cast<Map<String, dynamic>>()
          .map(Transaction.new)
          .toList();

  final String balance;
  final String today;
  final List<Account> accounts;
  final List<Transaction> transactions;
}

class SaveError implements Exception {
  const SaveError(this.fields);

  final Map<String, String> fields;
}

class LedgerApi {
  Future<Ledger> load({bool history = false, bool deleted = false}) async {
    final response = await http.get(
      Uri.base
          .resolve('/api/dashboard')
          .replace(
            queryParameters: {
              if (history) 'history': 'true',
              if (deleted) 'deleted': 'true',
            },
          ),
    );
    if (response.statusCode != 200) {
      throw const FormatException('Could not load BalanceManager.');
    }
    return Ledger(
      jsonDecode(utf8.decode(response.bodyBytes)) as Map<String, dynamic>,
    );
  }

  Future<void> save(String category, Map<String, String> fields) =>
      update('POST', category, fields);

  Future<void> update(
    String method,
    String path, [
    Map<String, String>? fields,
  ]) async {
    final request = http.Request(method, Uri.base.resolve('/api/$path'));
    if (fields != null) {
      request.headers['Content-Type'] = 'application/json';
      request.body = jsonEncode(fields);
    }
    final response = await http.Response.fromStream(await request.send());
    if (response.statusCode == 204) return;
    if (response.statusCode == 422) {
      final data = jsonDecode(utf8.decode(response.bodyBytes));
      if (data is Map<String, dynamic> && data['errors'] is Map) {
        throw SaveError(Map<String, String>.from(data['errors'] as Map));
      }
    }
    if (response.statusCode == 404 || response.statusCode == 409) {
      final data = jsonDecode(utf8.decode(response.bodyBytes));
      if (data is Map<String, dynamic> && data['detail'] is String) {
        throw SaveError({'transaction': data['detail'] as String});
      }
    }
    throw const FormatException('Could not save.');
  }
}

String yen(String amount) {
  final negative = amount.startsWith('-');
  final digits = negative ? amount.substring(1) : amount;
  final grouped = digits.replaceAllMapped(
    RegExp(r'\B(?=(\d{3})+(?!\d))'),
    (_) => ',',
  );
  return '${negative ? '−' : ''}¥$grouped';
}
