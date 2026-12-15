import 'dart:convert';

import 'package:http/http.dart' as http;

class Account {
  Account(Map<String, dynamic> data)
    : id = data['id'] as String,
      name = data['name'] as String,
      balance = data['balance'] as String,
      recordOnly = data['kind'] == 'record_only';

  final String id;
  final String name;
  final String balance;
  final bool recordOnly;

  String get label => recordOnly ? '$name (record only)' : name;
}

class Transaction {
  Transaction(Map<String, dynamic> data)
    : description = data['description'] as String,
      account = data['account_name'] as String,
      date = data['date'] as String,
      amount = data['amount'] as String,
      expense = data['kind'] == 'expense';

  final String description;
  final String account;
  final String date;
  final String amount;
  final bool expense;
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
  Future<Ledger> load() async {
    final response = await http.get(Uri.base.resolve('/api/dashboard'));
    if (response.statusCode != 200) {
      throw const FormatException('Could not load BalanceManager.');
    }
    return Ledger(
      jsonDecode(utf8.decode(response.bodyBytes)) as Map<String, dynamic>,
    );
  }

  Future<void> save(String category, Map<String, String> fields) async {
    final response = await http.post(
      Uri.base.resolve('/api/$category'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode(fields),
    );
    if (response.statusCode == 204) return;
    if (response.statusCode == 422) {
      final data = jsonDecode(utf8.decode(response.bodyBytes));
      if (data is Map<String, dynamic> && data['errors'] is Map) {
        throw SaveError(Map<String, String>.from(data['errors'] as Map));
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
