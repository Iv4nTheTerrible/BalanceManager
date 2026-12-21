import 'funding.dart';
import 'package:flutter/material.dart';
import 'ledger.dart';
import 'appearance.dart';

const categories = {
  'cash': ('Cash', Icons.payments_outlined),
  'bank': ('Bank account', Icons.account_balance_outlined),
  'wallet': ('Digital wallet', Icons.wallet_outlined),
  'savings': ('Savings account', Icons.savings_outlined),
  'other': ('Other', Icons.credit_card),
};

class AccountsView extends StatefulWidget {
  const AccountsView({
    super.key,
    required this.data,
    required this.api,
    required this.reload,
    required this.history,
    required this.inactive,
    required this.onTab,
  });
  final Ledger data;
  final LedgerApi api;
  final VoidCallback reload;
  final ValueChanged<Account> history;
  final bool inactive;
  final ValueChanged<bool> onTab;
  @override
  State<AccountsView> createState() => _AccountsViewState();
}

class _AccountsViewState extends State<AccountsView> {
  @override
  void initState() {
    super.initState();
    if (widget.data.allAccounts.any((a) => a.review)) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) open('Classify accounts');
      });
    }
  }

  Future<void> open(String action, [Account? account]) async {
    if (action == 'History') {
      widget.history(account!);
      return;
    }
    final saved = await showDialog<bool>(
      context: context,
      barrierDismissible: false,
      builder: (_) => AccountDialog(
        action: action,
        account: account,
        data: widget.data,
        api: widget.api,
      ),
    );
    if (mounted && saved == true) widget.reload();
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final accounts = widget.data.allAccounts.where(
      (a) => a.active != widget.inactive,
    );
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Wrap(
          alignment: WrapAlignment.spaceBetween,
          spacing: 10,
          runSpacing: 12,
          children: [
            SegmentedButton<bool>(
              showSelectedIcon: false,
              segments: [
                ButtonSegment(
                  value: false,
                  label: Text('Active (${widget.data.accounts.length})'),
                ),
                ButtonSegment(
                  value: true,
                  label: Text(
                    'Inactive (${widget.data.allAccounts.length - widget.data.accounts.length})',
                  ),
                ),
              ],
              selected: {widget.inactive},
              onSelectionChanged: (v) => widget.onTab(v.single),
            ),
            FilledButton.icon(
              onPressed: () => open('Add account'),
              icon: const Icon(Icons.add),
              label: const Text('Add account'),
            ),
          ],
        ),
        const SizedBox(height: 18),
        if (accounts.isEmpty) const Text('No inactive accounts.'),
        for (final a in accounts)
          Card.outlined(
            margin: const EdgeInsets.only(bottom: 10),
            child: Padding(
              padding: const EdgeInsets.fromLTRB(14, 16, 4, 16),
              child: Row(
                children: [
                  EntryIcon(
                    categories[a.category]!.$2,
                    theme.colorScheme.primary,
                  ),
                  const SizedBox(width: 12),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(a.name, style: theme.textTheme.titleMedium),
                        Text(
                          [
                            categories[a.category]!.$1,
                            if (a.description.isNotEmpty) a.description,
                          ].join(' · '),
                          style: theme.textTheme.bodySmall,
                        ),
                      ],
                    ),
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    child: Text(
                      yen(a.balance),
                      textAlign: TextAlign.end,
                      style: theme.textTheme.titleMedium,
                    ),
                  ),
                  PopupMenuButton<String>(
                    tooltip: 'Actions for ${a.name}',
                    onSelected: (action) => open(action, a),
                    itemBuilder: (_) => [
                      for (final action in [
                        if (a.active) ...['Edit account', 'Adjust balance'],
                        'History',
                        if (a.category != 'cash')
                          a.active ? 'Deactivate' : 'Reactivate',
                      ])
                        PopupMenuItem(value: action, child: Text(action)),
                    ],
                  ),
                ],
              ),
            ),
          ),
      ],
    );
  }
}

class AccountDialog extends StatefulWidget {
  const AccountDialog({
    super.key,
    required this.action,
    required this.account,
    required this.data,
    required this.api,
  });
  final String action;
  final Account? account;
  final Ledger data;
  final LedgerApi api;
  @override
  State<AccountDialog> createState() => _AccountDialogState();
}

class _AccountDialogState extends State<AccountDialog> {
  Account? get account => widget.account;
  String get action => widget.action;
  bool get review => action == 'Classify accounts';
  bool get adjust => action == 'Adjust balance';
  bool get status => action == 'Deactivate' || action == 'Reactivate';
  late String name = account?.name ?? '';
  late String description = account?.description ?? '';
  late String category = account?.category ?? 'bank';
  String balance = '', reason = '';
  final choices = <String, String>{};
  String? error;
  bool saving = false;
  BigInt? get delta {
    final value = BigInt.tryParse(balance.trim(), radix: 10);
    return value == null ? null : value - BigInt.parse(account!.balance);
  }

  Future<void> save({bool skip = false}) async {
    if (saving) return;
    setState(() {
      saving = true;
      error = null;
    });
    final a = account;
    try {
      if (review) {
        await widget.api.save('accounts/classify', skip ? {} : choices);
      } else if (status) {
        if (!await reviewedSave(
          context,
          widget.api,
          'POST',
          'accounts/${a!.id}/status',
          {
            'expected_balance': a.balance,
            'expected_total': widget.data.balance,
            'active': '${!a.active}',
          },
        ))
          return;
      } else if (adjust) {
        if (reason.trim().isEmpty || delta == null || delta == BigInt.zero) {
          throw const SaveError({
            'reason': 'Enter a different whole-yen balance and a reason.',
          });
        }
        if (!await reviewedSave(
          context,
          widget.api,
          'POST',
          'accounts/${a!.id}/adjust',
          {
            'expected_balance': a.balance,
            'actual_balance': balance,
            'reason': reason,
          },
        ))
          return;
      } else {
        await widget.api.update(
          a == null ? 'POST' : 'PUT',
          a == null ? 'accounts' : 'accounts/${a.id}',
          {
            'name': name,
            'description': description,
            if (category != 'cash') 'category': category,
            if (a == null) 'balance': balance.trim().isEmpty ? '0' : balance,
          },
        );
      }
      if (mounted) Navigator.pop(context, true);
    } on SaveError catch (e) {
      if (mounted) setState(() => error = e.fields.values.first);
    } catch (_) {
      if (mounted)
        setState(
          () => error =
              'Could not confirm the change. Refresh Accounts before retrying.',
        );
    } finally {
      if (mounted) setState(() => saving = false);
    }
  }

  Widget typeField(
    String label,
    String? initial,
    ValueChanged<String> select,
  ) => DropdownButtonFormField<String>(
    initialValue: initial,
    isExpanded: true,
    decoration: InputDecoration(labelText: label),
    items: [
      for (final entry in categories.entries)
        if (entry.key != 'cash')
          DropdownMenuItem(value: entry.key, child: Text(entry.value.$1)),
    ],
    onChanged: saving ? null : (value) => select(value!),
  );

  @override
  Widget build(BuildContext context) {
    final a = account;
    final total = BigInt.parse(widget.data.balance);
    final change = a == null
        ? BigInt.zero
        : BigInt.parse(a.balance) * (a.active ? -BigInt.one : BigInt.one);
    return PopScope(
      canPop: !saving && !review,
      child: AlertDialog(
        scrollable: true,
        title: Text(status ? '$action ${a!.name}?' : action),
        content: SizedBox(
          width: 400,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            mainAxisSize: MainAxisSize.min,
            spacing: 16,
            children: [
              if (review) ...[
                const Text(
                  'Unselected accounts will use Other. You can change types later in Edit account.',
                ),
                for (final item in widget.data.allAccounts.where(
                  (a) => a.review,
                ))
                  typeField(
                    item.name,
                    choices[item.id],
                    (v) => choices[item.id] = v,
                  ),
              ] else if (status) ...[
                Text('Account balance   ${yen(a!.balance)}'),
                Text(
                  'Total balance   ${yen(widget.data.balance)} → ${yen((total + change).toString())}',
                  style: Theme.of(context).textTheme.titleMedium,
                ),
                if (a.active) ...[
                  Text(
                    'Pending items: ${a.pending}   ·   Recurring schedules: ${a.schedules}',
                  ),
                  const Text(
                    'This takes effect immediately. Linked transactions become read-only. Pending items and schedules keep their dates but lose this account assignment.',
                  ),
                ] else
                  const Text(
                    'This account will count toward your balance immediately. Upcoming assignments stay cleared.',
                  ),
              ] else if (adjust) ...[
                Text('${a!.name} · Current balance ${yen(a.balance)}'),
                Text(
                  'Recorded today in Japan. Adjustments are permanent. To correct one, add another adjustment.',
                ),
                TextFormField(
                  enabled: !saving,
                  keyboardType: const TextInputType.numberWithOptions(
                    signed: true,
                  ),
                  decoration: const InputDecoration(
                    labelText: 'Actual balance (¥)',
                  ),
                  onChanged: (v) => setState(() => balance = v),
                ),
                Text(
                  'Difference   ${delta == null ? "—" : yen(delta.toString())}',
                ),
                TextFormField(
                  enabled: !saving,
                  decoration: const InputDecoration(
                    labelText: 'Reason (required)',
                  ),
                  onChanged: (v) => reason = v,
                ),
              ] else ...[
                TextFormField(
                  initialValue: name,
                  enabled: !saving,
                  decoration: const InputDecoration(labelText: 'Account name'),
                  onChanged: (v) => name = v,
                ),
                if (category == 'cash')
                  const Text('Account type · Cash')
                else
                  typeField('Account type', category, (v) => category = v),
                if (a == null)
                  TextFormField(
                    enabled: !saving,
                    keyboardType: const TextInputType.numberWithOptions(
                      signed: true,
                    ),
                    decoration: const InputDecoration(
                      labelText: 'Starting balance (¥, optional)',
                      hintText: '0',
                    ),
                    onChanged: (v) => balance = v,
                  ),
                TextFormField(
                  initialValue: description,
                  enabled: !saving,
                  decoration: const InputDecoration(
                    labelText: 'Description (optional)',
                  ),
                  onChanged: (v) => description = v,
                ),
              ],
              if (error != null)
                Semantics(
                  liveRegion: true,
                  child: Text(
                    error!,
                    style: TextStyle(
                      color: Theme.of(context).colorScheme.error,
                    ),
                  ),
                ),
            ],
          ),
        ),
        actions: [
          TextButton(
            onPressed: saving
                ? null
                : () {
                    if (review) {
                      save(skip: true);
                    } else {
                      Navigator.pop(context);
                    }
                  },
            child: Text(review ? 'Skip' : 'Cancel'),
          ),
          FilledButton(
            onPressed: saving ? null : () => save(),
            child: Text(
              status
                  ? action
                  : adjust
                  ? 'Confirm adjustment'
                  : 'Save changes',
            ),
          ),
        ],
      ),
    );
  }
}
