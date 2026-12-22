import 'language.dart';
import 'dart:convert';

import 'package:http/http.dart' as http;

class Account {
  Account(Map<String, dynamic> data)
    : id = data['id'] as String,
      _name = data['name'] as String,
      category = data['category'] as String? ?? 'other',
      description = data['description'] as String? ?? '',
      active = data['active'] as bool? ?? true,
      review = data['needs_review'] as bool? ?? false,
      pending = data['pending'] as int? ?? 0,
      schedules = data['schedules'] as int? ?? 0,
      balance = data['balance'] as String;

  final String category, description;
  final bool active, review;
  final int pending, schedules;

  final String id;
  final String _name;
  String get name => accountLabel(_name);
  String get storedName => _name;
  final String balance;
}

class Transaction {
  Transaction(Map<String, dynamic> data)
    : id = data['id'] as String,
      accountId = data['account_id'] as String?,
      destinationId = data['destination_account_id'] as String?,
      destination = data['destination_account_name'] as String?,
      movement = data['movement'] as String?,
      secondId = data['second_account'],
      secondName = data['second_name'],
      secondAmount = data['second_amount'],
      paymentMode = data['payment_mode'],
      deleted = data['deleted'] as bool,
      locked = data['locked'] as bool,
      before = data['adjustment_before'] as String?,
      description = data['description'] as String,
      account = data['account_name'] as String?,
      date = data['date'] as String,
      amount = data['amount'] as String,
      kind = data['kind'] as String;

  final String id;
  final String? accountId, destinationId, destination, movement, before;
  final String? secondId, secondName, secondAmount, paymentMode;
  final bool deleted, locked;
  late final magnitude = BigInt.parse(amount).abs();
  late final day = date.split(' ').first.replaceAll('/', '-');
  bool get readOnly => locked || kind == 'adjustment';
  String get details => [
    if (deleted) tr('Trash'),
    if (locked) tr('Inactive account'),
    if (paymentMode == 'split')
      '${isJapanese ? '分割払い' : 'Split'}: ${accountLabel(account ?? '')} ${yen((BigInt.parse(amount) - BigInt.parse(secondAmount!)).toString())} + ${accountLabel(secondName ?? '')} ${yen(secondAmount!)}'
    else if (paymentMode == 'transfer')
      isJapanese
          ? '${accountLabel(secondName ?? '')}から${accountLabel(account ?? '')}に${yen(secondAmount!)}振替後に支払い'
          : 'Transfer ${yen(secondAmount!)} from $secondName to $account, then pay from $account'
    else if (movement != null)
      route
    else
      account == null ? tr(typeLabel) : accountLabel(account!),
    displayDate(date),
    if (before != null)
      '${yen(before!)} → ${yen((BigInt.parse(before!) + BigInt.parse(amount)).toString())}',
  ].join(' \u00b7 ');
  final String description;
  final String? account;
  final String date;
  final String amount;
  final String kind;

  bool get forOthers => kind == 'for_others';
  String get typeLabel => switch (kind) {
    'expense' => 'Out',
    'adjustment' => 'Adjustment',
    'income' => 'In',
    'transfer' => movement ?? 'Transfer',
    _ => 'Others',
  };
  String get label => movement == null && kind != 'adjustment'
      ? (description.isEmpty ? tr(typeLabel) : description)
      : (description.isEmpty
            ? tr(typeLabel)
            : '${tr(typeLabel)} - $description');
  String get route =>
      '${accountLabel(account ?? '')} → ${accountLabel(destination ?? '')}';
  String get signedAmount =>
      '${kind == 'expense'
          ? '−'
          : kind == 'income' || (kind == 'adjustment' && !amount.startsWith('-'))
          ? '+'
          : ''}${yen(amount)}';
}

class Ledger {
  Ledger(Map<String, dynamic> data)
    : demo = data['demo'] == true,
      balance = data['balance'] as String,
      today = data['today'] as String,
      allAccounts = (data['accounts'] as List)
          .cast<Map<String, dynamic>>()
          .map(Account.new)
          .toList(),
      transactions = (data['transactions'] as List)
          .cast<Map<String, dynamic>>()
          .map(Transaction.new)
          .toList();

  final String balance;
  final bool demo;
  final String today;
  final List<Account> allAccounts;
  late final accounts = allAccounts.where((a) => a.active).toList();
  final List<Transaction> transactions;
}

class SaveError implements Exception {
  const SaveError(this.fields);

  final Map<String, String> fields;
}

class ReportTotals {
  ReportTotals(Map<String, dynamic> data)
    : inflow = data['inflow'] as String,
      outflow = data['outflow'] as String,
      adjustments = data['adjustments'] as String,
      statusChange = data['status_change'] as String,
      opened = data['opened'] as String,
      net = data['net'] as String;

  final String inflow;
  final String outflow;
  final String opened, adjustments, statusChange;
  final String net;
}

class MonthReport {
  MonthReport(Map<String, dynamic> data)
    : month = data['month'] as int,
      totals = ReportTotals(data['totals'] as Map<String, dynamic>);

  final int month;
  final ReportTotals totals;
}

class LedgerReport {
  LedgerReport(Map<String, dynamic> data)
    : spending = [
        for (final row in data['spending_by_memo'] ?? [])
          (memo: row['memo'] as String?, amount: row['amount'] as String),
      ],
      year = data['year'] as int,
      month = data['month'] as int?,
      currentYear = data['current_year'] as int,
      currentMonth = data['current_month'] as int,
      through = DateTime.parse(data['through'] as String),
      inProgress = data['in_progress'] as bool,
      openingBalance = data['opening_balance'] as String,
      closingBalance = data['closing_balance'] as String,
      totals = ReportTotals(data['totals'] as Map<String, dynamic>),
      months = (data['months'] as List)
          .cast<Map<String, dynamic>>()
          .map(MonthReport.new)
          .toList(),
      inferredOpenings = data['has_inferred_openings'] as bool,
      undatedCount = data['undated_count'] as int;

  final int year;
  final int? month;
  final List<({String? memo, String amount})> spending;
  final int currentYear;
  final int currentMonth;
  final DateTime through;
  final bool inProgress;
  final String openingBalance;
  final String closingBalance;
  final ReportTotals totals;
  final List<MonthReport> months;
  final bool inferredOpenings;
  final int undatedCount;

  bool get atCurrentPeriod =>
      year == currentYear && (month == null || month == currentMonth);
}

class FundingReview implements Exception {
  const FundingReview(this.data);
  final Map<String, dynamic> data;
}

class LedgerApi {
  Future<Map<String, dynamic>> readData(String path) async {
    final response = await http.get(Uri.base.resolve('/api/$path'));
    if (response.statusCode != 200)
      throw FormatException(tr('Could not load data.'));
    return jsonDecode(utf8.decode(response.bodyBytes)) as Map<String, dynamic>;
  }

  Future<UpcomingData> loadUpcoming() async {
    final response = await http.get(Uri.base.resolve('/api/upcoming'));
    if (response.statusCode != 200) {
      throw FormatException(tr('Could not load upcoming items.'));
    }
    return UpcomingData(
      jsonDecode(utf8.decode(response.bodyBytes)) as Map<String, dynamic>,
    );
  }

  Future<LedgerReport> loadReport({int? year, int? month}) async {
    final uri = Uri.base
        .resolve('/api/reports')
        .replace(
          queryParameters: {
            if (year != null) 'year': '$year',
            if (month != null) 'month': '$month',
          },
        );
    final response = await http.get(uri);
    if (response.statusCode != 200) {
      throw FormatException(tr('Could not load the report.'));
    }
    return LedgerReport(
      jsonDecode(utf8.decode(response.bodyBytes)) as Map<String, dynamic>,
    );
  }

  Future<Ledger> load({bool history = false, bool includeTrash = false}) async {
    final response = await http.get(
      Uri.base
          .resolve('/api/dashboard')
          .replace(
            queryParameters: {
              if (history) 'history': 'true',
              if (includeTrash) 'include_trash': 'true',
            },
          ),
    );
    if (response.statusCode != 200) {
      throw FormatException(tr('Could not load BalanceManager.'));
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
    Map<String, dynamic>? fields,
  ]) async {
    final request = http.Request(method, Uri.base.resolve('/api/$path'));
    if (fields != null) {
      request.headers['Content-Type'] = 'application/json';
      request.body = jsonEncode(fields);
    }
    final response = await http.Response.fromStream(await request.send());
    if (response.statusCode == 204 || response.statusCode == 200) return;
    if (response.statusCode == 422) {
      final data = jsonDecode(utf8.decode(response.bodyBytes));
      if (data is Map<String, dynamic> && data['errors'] is Map) {
        throw SaveError(
          Map<String, String>.from(
            data['errors'] as Map,
          ).map((key, value) => MapEntry(key, serverText(value))),
        );
      }
    }
    if (response.statusCode == 404 ||
        response.statusCode == 409 ||
        response.statusCode == 422) {
      final data = jsonDecode(utf8.decode(response.bodyBytes));
      if (data is Map<String, dynamic> && data['review'] is Map)
        throw FundingReview(data['review']);
      if (data is Map<String, dynamic> && data['detail'] is String) {
        throw SaveError({'transaction': serverText(data['detail'] as String)});
      }
    }
    throw FormatException(tr('Could not save.'));
  }
}

class UpcomingData {
  UpcomingData(Map<String, dynamic> data)
    : today = data['today'] as String,
      accounts = (data['accounts'] as List)
          .cast<Map<String, dynamic>>()
          .map(Account.new)
          .toList(),
      schedules = (data['schedules'] as List)
          .cast<Map<String, dynamic>>()
          .map(UpcomingItem.new)
          .toList(),
      items = (data['items'] as List)
          .cast<Map<String, dynamic>>()
          .map(UpcomingItem.new)
          .toList();

  final String today;
  final List<Account> accounts;
  final List<UpcomingItem> items, schedules;
}

class UpcomingItem {
  UpcomingItem(Map<String, dynamic> data)
    : uuid = data['uuid'] as String,
      kind = data['kind'] as String,
      dueDate = data['due_date'] as String,
      expectedAmount = data['expected_amount'] as String?,
      description = data['description'] as String,
      accountId = data['account_id'] as String?,
      accountName = data['account_name'] as String?,
      status = data['status'] as String,
      frequency = data['frequency'] as String?,
      scheduleId = data['schedule_uuid'] as String?,
      interval = data['interval'] as int? ?? 1,
      endDate = data['end_date'] as String?,
      limit = data['occurrence_limit'] as int?,
      confirmed = data['status'] == 'confirmed',
      actualAmount = data['actual_amount'] as String?,
      actualDate = data['actual_date'] as String?,
      actualAccountName = data['actual_account_name'] as String?,
      transactionStatus = data['transaction_status'] as String?;

  final String uuid, kind, dueDate, description;
  final String? expectedAmount,
      accountId,
      accountName,
      actualAmount,
      actualDate,
      actualAccountName,
      transactionStatus;
  final bool confirmed;
  final String status;
  final String? frequency, scheduleId, endDate;
  final int interval;
  final int? limit;
  bool get isSchedule => frequency != null;
  bool get recurring => scheduleId != null;
  String get cadence {
    if (isJapanese) {
      final unit = {
        'day': '日',
        'week': '週',
        'month': 'か月',
        'year': '年',
      }[frequency];
      if (interval == 1) return frequency == 'month' ? '毎月' : '毎$unit';
      return '$interval$unitごと';
    }
    return interval == 1 ? 'Every $frequency' : 'Every $interval ${frequency}s';
  }

  String get direction => kind == 'income' ? tr('In') : tr('Out');
  String get label => description.isEmpty ? direction : description;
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

DateTime lastLedgerDate(String today) =>
    DateTime(DateTime.parse(today).year + 10, 12, 31);

String? dateError(String input, String today, {bool actual = false}) {
  if (actual && input.trim().isEmpty) return null;
  final value = DateTime.tryParse(input);
  final max = actual
      ? today
      : lastLedgerDate(today).toIso8601String().split('T').first;
  if (value == null ||
      value.toIso8601String().split('T').first != input ||
      input.compareTo('1900-01-01') < 0 ||
      input.compareTo(max) > 0) {
    return (isJapanese
        ? '1900-01-01から$maxまでの日付を年-月-日の形式で入力してください。'
        : 'Use YYYY-MM-DD from 1900-01-01 to $max.');
  }
  return null;
}
