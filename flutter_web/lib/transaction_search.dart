import 'package:flutter/material.dart';
import 'ledger.dart';

class TransactionSearch {
  String scope = 'Transactions',
      sort = 'Newest date',
      kind = 'All types',
      query = '',
      from = '',
      through = '',
      min = '',
      max = '';
  String? account;
  TransactionSearch();
  TransactionSearch.history(Account target)
    : scope = 'All',
      account = target.id;

  String? validate(String today) {
    for (final day in [from, through]) {
      if (day.isNotEmpty && dateError(day, today) != null)
        return dateError(day, today);
    }
    if (through.isNotEmpty && from.compareTo(through) > 0)
      return 'From date must be on or before To date.';
    for (final value in [min, max]) {
      if (value.isNotEmpty && !RegExp(r'^[0-9]+$').hasMatch(value))
        return 'Enter amounts in whole yen without signs.';
    }
    if (min.isNotEmpty &&
        max.isNotEmpty &&
        BigInt.parse(min) > BigInt.parse(max))
      return 'Minimum exceeds maximum.';
    return null;
  }

  List<Transaction> results(Ledger data) {
    if (validate(data.today) != null) return [];
    final lower = BigInt.tryParse(min), upper = BigInt.tryParse(max);
    final matches = data.transactions.where((t) {
      if (scope != 'All' && (scope == 'Trash') != t.deleted) return false;
      if (account != null &&
          account != t.accountId &&
          account != t.destinationId)
        return false;
      if (kind != 'All types' && t.typeLabel != kind) return false;
      if (!t.description.toLowerCase().contains(query.trim().toLowerCase()))
        return false;
      if (t.day.compareTo(from) < 0 ||
          through.isNotEmpty && t.day.compareTo(through) > 0)
        return false;
      return (lower == null || t.magnitude >= lower) &&
          (upper == null || t.magnitude <= upper);
    }).toList();
    matches.sort((a, b) {
      final byDate = b.day.compareTo(a.day);
      final recent = BigInt.parse(b.id).compareTo(BigInt.parse(a.id));
      final primary = switch (sort) {
        'Highest amount' => b.magnitude.compareTo(a.magnitude),
        'Lowest amount' => a.magnitude.compareTo(b.magnitude),
        'Recently added' => recent,
        'Oldest date' => -byDate,
        _ => byDate,
      };
      return primary != 0
          ? primary
          : byDate != 0
          ? byDate
          : recent;
    });
    return matches;
  }
}

class SearchControls extends StatelessWidget {
  const SearchControls({
    super.key,
    required this.data,
    required this.search,
    required this.changed,
    required this.clear,
  });
  final Ledger data;
  final TransactionSearch search;
  final VoidCallback changed, clear;

  Widget select(
    String label,
    String value,
    Map<String, String> options,
    ValueChanged<String> update,
  ) => DropdownButtonFormField<String>(
    initialValue: value,
    isExpanded: true,
    decoration: InputDecoration(labelText: label),
    items: [
      for (final e in options.entries)
        DropdownMenuItem(
          value: e.key,
          child: Text(e.value, overflow: TextOverflow.ellipsis),
        ),
    ],
    onChanged: (v) {
      update(v!);
      changed();
    },
  );

  Widget field(
    String label,
    String value,
    ValueChanged<String> update, {
    bool date = false,
  }) => TextFormField(
    initialValue: value,
    keyboardType: date ? TextInputType.datetime : TextInputType.number,
    decoration: InputDecoration(
      labelText: label,
      hintText: date ? 'YYYY-MM-DD' : null,
    ),
    onChanged: (v) {
      update(v.trim());
      changed();
    },
  );

  @override
  Widget build(BuildContext context) {
    final f = search;
    final error = f.validate(data.today);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      spacing: 12,
      children: [
        TextFormField(
          initialValue: f.query,
          decoration: const InputDecoration(
            prefixIcon: Icon(Icons.search),
            hintText: 'Search descriptions',
            labelText: 'Search descriptions',
          ),
          onChanged: (v) {
            f.query = v;
            changed();
          },
        ),
        LayoutBuilder(
          builder: (context, c) {
            final cols = c.maxWidth >= 800
                ? 4
                : c.maxWidth >= 300
                ? 2
                : 1;
            final width = (c.maxWidth - 12 * (cols - 1)) / cols;
            final controls = [
              select('Show', f.scope, {
                for (final v in ['Transactions', 'Trash', 'All']) v: v,
              }, (v) => f.scope = v),
              select('Account', f.account ?? '', {
                '': 'All accounts',
                for (final a in data.allAccounts)
                  a.id: a.active ? a.name : '${a.name} (Inactive)',
              }, (v) => f.account = v.isEmpty ? null : v),
              select('Type', f.kind, {
                for (final v in [
                  'All types',
                  'In',
                  'Out',
                  'Others',
                  'Transfer',
                  'Withdraw',
                  'Deposit',
                  'Adjustment',
                ])
                  v: v,
              }, (v) => f.kind = v),
              select('Sort', f.sort, {
                for (final v in [
                  'Newest date',
                  'Oldest date',
                  'Recently added',
                  'Highest amount',
                  'Lowest amount',
                ])
                  v: v,
              }, (v) => f.sort = v),
              field('From date', f.from, (v) => f.from = v, date: true),
              field('To date', f.through, (v) => f.through = v, date: true),
              field('Min amount (¥)', f.min, (v) => f.min = v),
              field('Max amount (¥)', f.max, (v) => f.max = v),
            ];
            return Wrap(
              spacing: 12,
              runSpacing: 14,
              children: [
                for (final child in controls)
                  SizedBox(width: width, child: child),
              ],
            );
          },
        ),
        if (error != null)
          Text(
            error,
            style: TextStyle(color: Theme.of(context).colorScheme.error),
          ),
        Align(
          alignment: Alignment.centerRight,
          child: TextButton.icon(
            onPressed: clear,
            icon: const Icon(Icons.clear_all),
            label: const Text('Clear filters'),
          ),
        ),
      ],
    );
  }
}

Future<bool> saveWithWarning(
  BuildContext context,
  LedgerApi api,
  String method,
  String path,
  Map<String, String> fields,
) async {
  try {
    await api.update(method, path, fields);
  } on SaveError catch (e) {
    final warning = e.fields['warning'];
    if (warning == null) rethrow;
    if (!context.mounted) return false;
    final accepted = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Later balance adjustment'),
        content: Text(warning),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx, false),
            child: const Text('Cancel'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(ctx, true),
            child: const Text('Save anyway'),
          ),
        ],
      ),
    );
    if (accepted != true) return false;
    await api.update(method, path, {...fields, 'acknowledge': 'true'});
  }
  return true;
}
