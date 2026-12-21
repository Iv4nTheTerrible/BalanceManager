import 'goals.dart';
import 'funding.dart';
import 'package:flutter/material.dart';
import 'package:web/web.dart' as web;

import 'ledger.dart';
import 'accounts.dart';
import 'transaction_search.dart';
import 'reports.dart';
import 'upcoming.dart';

import 'appearance.dart';
import 'settings.dart';
import 'balance_banner.dart';

void main() {
  WidgetsFlutterBinding.ensureInitialized().ensureSemantics();
  runApp(const BalanceManager());
}

class BalanceManager extends StatefulWidget {
  const BalanceManager({super.key});

  @override
  State<BalanceManager> createState() => _BalanceManagerState();
}

class _BalanceManagerState extends State<BalanceManager> {
  String? read(String key) {
    try {
      return web.window.localStorage.getItem('balancemanager.$key');
    } catch (_) {
      return null;
    }
  }

  late bool dark = read('theme') != 'light';
  late Scene scene = Scene.values.asNameMap()[read('scene')] ?? Scene.fuji;
  late Color plain = Color(
    int.tryParse(read('plain') ?? '') ?? Scene.plain.rgb,
  ).withAlpha(255);
  void update(String key, String value, VoidCallback change) {
    setState(change);
    try {
      web.window.localStorage.setItem('balancemanager.$key', value);
    } catch (_) {
      // Keep preferences for this session when browser storage is blocked.
    }
  }

  void toggleTheme() =>
      update('theme', dark ? 'light' : 'dark', () => dark = !dark);
  @override
  Widget build(BuildContext context) => MaterialApp(
    title: 'BalanceManager',
    debugShowCheckedModeBanner: false,
    theme: ledgerTheme(Brightness.light, scene, plain),
    darkTheme: ledgerTheme(Brightness.dark, scene, plain),
    themeMode: dark ? ThemeMode.dark : ThemeMode.light,
    home: LedgerScreen(
      onToggleTheme: toggleTheme,
      settings: AppearanceSettings(
        scene: scene,
        plain: plain,
        dark: dark,
        toggle: toggleTheme,
        onScene: (v) => update('scene', v.name, () => scene = v),
        onColor: (v) =>
            update('plain', v.toARGB32().toString(), () => plain = v),
      ),
    ),
  );
}

class LedgerScreen extends StatefulWidget {
  const LedgerScreen({
    super.key,
    required this.onToggleTheme,
    required this.settings,
  });
  final AppearanceSettings settings;

  final VoidCallback onToggleTheme;

  @override
  State<LedgerScreen> createState() => _LedgerScreenState();
}

enum LedgerView {
  dashboard('Dashboard', Icons.dashboard_outlined),
  transactions('Transactions', Icons.receipt_long_outlined),
  accounts('Accounts', Icons.account_balance_wallet_outlined),
  upcoming('Upcoming', Icons.event_repeat),
  goals('Goals', Icons.flag_outlined),
  reports('Reports', Icons.bar_chart),
  settings('Settings', Icons.settings_outlined);

  const LedgerView(this.label, this.icon);
  final IconData icon;
  final String label;
}

enum TransactionAction { edit, delete, restore, permanentlyDelete }

class _LedgerScreenState extends State<LedgerScreen> {
  final api = LedgerApi();
  late Future<Ledger> ledger = api.load();
  LedgerView view = Uri.base.fragment == 'accounts'
      ? LedgerView.accounts
      : LedgerView.dashboard;
  bool inactive = false;
  TransactionSearch search = TransactionSearch();

  void selectView(LedgerView destination) {
    if (destination == view) return;
    setState(() {
      view = destination;
      if (view != LedgerView.reports &&
          view != LedgerView.upcoming &&
          view != LedgerView.settings &&
          view != LedgerView.goals) {
        loadLedger();
      }
    });
  }

  void historyFor(Account account) {
    setState(() {
      search = TransactionSearch.history(account);
      view = LedgerView.transactions;
      loadLedger();
    });
  }

  bool changingDeletion = false;
  int ledgerRevision = 0;

  void loadLedger() {
    ledger = api.load(
      history: view == LedgerView.transactions,
      includeTrash: view == LedgerView.transactions,
    );
  }

  void reload() {
    if (mounted) {
      setState(() {
        ledgerRevision++;
        if (view != LedgerView.reports &&
            view != LedgerView.upcoming &&
            view != LedgerView.settings &&
            view != LedgerView.goals)
          loadLedger();
      });
    }
  }

  Future<void> edit(Transaction transaction, Ledger data) async {
    final saved = await showDialog<bool>(
      context: context,
      barrierDismissible: false,
      builder: (dialogContext) => Dialog(
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 460),
          child: SingleChildScrollView(
            child: EntryForm(
              data: data,
              api: api,
              transaction: transaction,
              onCancel: () => Navigator.of(dialogContext).pop(),
              onSaved: () {
                if (dialogContext.mounted)
                  Navigator.of(dialogContext).pop(true);
              },
            ),
          ),
        ),
      ),
    );
    if (saved == true) reload();
  }

  Future<void> changeDeletion(
    Transaction transaction,
    TransactionAction action,
  ) async {
    if (changingDeletion) return;
    changingDeletion = true;
    final restore = action == TransactionAction.restore;
    final permanent = action == TransactionAction.permanentlyDelete;
    try {
      if (!restore) {
        final confirmed = await showDialog<bool>(
          context: context,
          builder: (dialogContext) => AlertDialog(
            title: Text(
              permanent
                  ? 'Permanently delete this transaction?'
                  : 'Delete transaction?',
            ),
            content: Text(
              permanent
                  ? '${transaction.label} · ${transaction.signedAmount} · ${transaction.date}\n\nThis will erase the entry from Trash.'
                  : transaction.movement != null
                  ? 'Move ${transaction.label} (${transaction.route}, ${transaction.signedAmount}) to Trash and reverse both balances?'
                  : transaction.forOthers
                  ? 'Move “${transaction.label}” to Trash?'
                  : 'Move “${transaction.label}” to Trash and reverse its balance change?',
            ),
            actions: [
              TextButton(
                onPressed: () => Navigator.of(dialogContext).pop(),
                child: const Text('Cancel'),
              ),
              FilledButton(
                onPressed: () => Navigator.of(dialogContext).pop(true),
                style: permanent
                    ? FilledButton.styleFrom(
                        backgroundColor: Theme.of(
                          dialogContext,
                        ).colorScheme.error,
                        foregroundColor: Theme.of(
                          dialogContext,
                        ).colorScheme.onError,
                      )
                    : null,
                child: Text(permanent ? 'Delete permanently' : 'Delete'),
              ),
            ],
          ),
        );
        if (confirmed != true || !mounted) return;
      }
      final path = 'transactions/${transaction.id}';
      if (!await reviewedSave(
        context,
        api,
        restore ? 'POST' : 'DELETE',
        restore ? '$path/restore' : (permanent ? '$path/permanent' : path),
      ))
        return;
      reload();
      notify(
        restore
            ? 'Transaction restored.'
            : (permanent
                  ? 'Transaction permanently deleted.'
                  : 'Transaction moved to Trash.'),
      );
    } on SaveError catch (error) {
      if (permanent) reload();
      notify(
        error.fields['transaction'] ?? 'Could not update the transaction.',
      );
    } catch (_) {
      notify(
        'Could not confirm the change. Check your transactions before trying again.',
      );
    } finally {
      changingDeletion = false;
    }
  }

  void notify(String message) {
    if (mounted)
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(SnackBar(content: Text(message)));
  }

  void transactionAction(
    TransactionAction action,
    Transaction transaction,
    Ledger data,
  ) {
    switch (action) {
      case TransactionAction.edit:
        edit(transaction, data);
      case TransactionAction.delete:
      case TransactionAction.restore:
      case TransactionAction.permanentlyDelete:
        changeDeletion(transaction, action);
    }
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    body: SafeArea(
      child: Column(
        children: [
          ColoredBox(
            color: Theme.of(context).colorScheme.surfaceContainer,
            child: Frame(
              child: Padding(
                padding: const EdgeInsets.symmetric(vertical: 10),
                child: LayoutBuilder(
                  builder: (context, constraints) {
                    final theme = Theme.of(context);
                    final dark = theme.brightness == Brightness.dark;
                    final navigation = PopupMenuButton<LedgerView>(
                      tooltip: 'Navigation menu',
                      icon: const Icon(Icons.menu),
                      position: PopupMenuPosition.under,
                      onSelected: selectView,
                      itemBuilder: (context) => [
                        for (final destination in LedgerView.values)
                          PopupMenuItem(
                            value: destination,
                            child: Semantics(
                              selected: destination == view,
                              child: ListTile(
                                dense: true,
                                shape: RoundedRectangleBorder(
                                  borderRadius: BorderRadius.circular(10),
                                ),
                                selected: destination == view,
                                selectedTileColor:
                                    theme.colorScheme.secondaryContainer,
                                leading: Icon(destination.icon),
                                title: Text(destination.label),
                              ),
                            ),
                          ),
                      ],
                    );
                    final toggle = IconButton(
                      tooltip: dark
                          ? 'Switch to light mode'
                          : 'Switch to dark mode',
                      icon: Icon(
                        dark
                            ? Icons.light_mode_outlined
                            : Icons.dark_mode_outlined,
                      ),
                      onPressed: widget.onToggleTheme,
                    );
                    return Row(
                      children: [
                        navigation,
                        const SizedBox(width: 8),
                        if (constraints.maxWidth >= 480) ...[
                          Text(
                            'BalanceManager',
                            style: theme.textTheme.titleLarge,
                          ),
                          const SizedBox(width: 14),
                          Icon(
                            Icons.chevron_right,
                            size: 18,
                            color: theme.colorScheme.outline,
                          ),
                          const SizedBox(width: 14),
                        ],
                        Expanded(
                          child: Text(
                            view.label,
                            style: theme.textTheme.titleMedium,
                            overflow: TextOverflow.ellipsis,
                          ),
                        ),
                        toggle,
                      ],
                    );
                  },
                ),
              ),
            ),
          ),
          Expanded(
            child: IndexedStack(
              index: switch (view) {
                LedgerView.reports => 1,
                LedgerView.upcoming => 2,
                LedgerView.settings => 3,
                LedgerView.goals => 4,
                _ => 0,
              },
              sizing: StackFit.expand,
              children: [
                FutureBuilder<Ledger>(
                  future: ledger,
                  builder: (context, snapshot) {
                    if (snapshot.connectionState != ConnectionState.done) {
                      return const Center(
                        child: CircularProgressIndicator(
                          semanticsLabel: 'Loading balances',
                        ),
                      );
                    }
                    if (snapshot.hasError) {
                      return Center(
                        child: Column(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            const Text('Could not load BalanceManager.'),
                            TextButton(
                              onPressed: reload,
                              child: const Text('Retry'),
                            ),
                          ],
                        ),
                      );
                    }
                    final data = snapshot.requireData;
                    final showAccounts = view == LedgerView.accounts;
                    final history = view == LedgerView.transactions;
                    final rows = history
                        ? search.results(data)
                        : data.transactions;
                    final transactions = TransactionList(
                      transactions: rows,
                      title: history
                          ? 'Results (${rows.length})'
                          : 'Recent transactions',
                      history: history,
                      onViewAll: () {
                        search = TransactionSearch();
                        selectView(LedgerView.transactions);
                      },
                      onAction: (action, transaction) =>
                          transactionAction(action, transaction, data),
                    );
                    final form = EntryForm(
                      data: data,
                      api: api,
                      onSaved: reload,
                    );
                    return SingleChildScrollView(
                      child: Frame(
                        child: Padding(
                          padding: const EdgeInsets.symmetric(vertical: 24),
                          child: Column(
                            children: [
                              if (view == LedgerView.dashboard) ...[
                                BalancePanel(
                                  scene: widget.settings.scene,
                                  plain: widget.settings.plain,
                                  balance: data.balance,
                                  count: data.accounts.length,
                                  onAccounts: () {
                                    inactive = false;
                                    selectView(LedgerView.accounts);
                                  },
                                ),
                                const SizedBox(height: 20),
                              ],
                              if (history) ...[
                                SearchControls(
                                  key: ObjectKey(search),
                                  data: data,
                                  search: search,
                                  changed: () => setState(() {}),
                                  clear: () => setState(
                                    () => search = TransactionSearch(),
                                  ),
                                ),
                                const SizedBox(height: 12),
                                transactions,
                              ] else if (showAccounts)
                                AccountsView(
                                  data: data,
                                  api: api,
                                  history: historyFor,
                                  inactive: inactive,
                                  onTab: (v) => setState(() => inactive = v),
                                  reload: reload,
                                )
                              else
                                Panels(first: form, second: transactions),
                            ],
                          ),
                        ),
                      ),
                    );
                  },
                ),
                Frame(
                  child: ReportsScreen(
                    api: api,
                    active: view == LedgerView.reports,
                    ledgerRevision: ledgerRevision,
                  ),
                ),
                Frame(
                  child: UpcomingScreen(
                    api: api,
                    active: view == LedgerView.upcoming,
                    onConfirmed: reload,
                  ),
                ),
                Frame(child: SizedBox.expand(child: widget.settings)),
                Frame(
                  child: view == LedgerView.goals
                      ? SizedBox.expand(child: GoalsPage(api: api))
                      : const SizedBox.shrink(),
                ),
              ],
            ),
          ),
        ],
      ),
    ),
  );
}

class Frame extends StatelessWidget {
  const Frame({super.key, required this.child});

  final Widget child;

  @override
  Widget build(BuildContext context) => Center(
    child: ConstrainedBox(
      constraints: const BoxConstraints(maxWidth: 1168),
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 16),
        child: SizedBox(width: double.infinity, child: child),
      ),
    ),
  );
}

class Panels extends StatelessWidget {
  const Panels({super.key, required this.first, required this.second});

  final Widget first;
  final Widget second;

  @override
  Widget build(BuildContext context) => LayoutBuilder(
    builder: (context, constraints) {
      // Keep the form mounted when crossing the mobile breakpoint.
      final stacked = constraints.maxWidth < 760;
      return Flex(
        direction: stacked ? Axis.vertical : Axis.horizontal,
        crossAxisAlignment: stacked
            ? CrossAxisAlignment.stretch
            : CrossAxisAlignment.start,
        mainAxisSize: stacked ? MainAxisSize.min : MainAxisSize.max,
        children: [
          Expanded(flex: stacked ? 0 : 3, child: first),
          const SizedBox(width: 20, height: 20),
          Expanded(flex: stacked ? 0 : 5, child: second),
        ],
      );
    },
  );
}

class Panel extends StatelessWidget {
  const Panel({
    super.key,
    this.trailing,
    required this.title,
    required this.child,
  });

  final Widget? trailing;
  final String title;
  final Widget child;

  @override
  Widget build(BuildContext context) => Container(
    width: double.infinity,
    padding: const EdgeInsets.all(20),
    decoration: BoxDecoration(
      color: Theme.of(context).colorScheme.surfaceContainerLow,
      borderRadius: BorderRadius.circular(16),
      border: Border.all(color: Theme.of(context).colorScheme.outlineVariant),
    ),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Row(
          children: [
            Expanded(
              child: Semantics(
                header: true,
                child: Text(
                  title,
                  style: Theme.of(context).textTheme.titleLarge,
                ),
              ),
            ),
            if (trailing != null) trailing!,
          ],
        ),
        SizedBox(height: trailing == null ? 18 : 10),
        child,
      ],
    ),
  );
}

class TransactionList extends StatelessWidget {
  const TransactionList({
    super.key,
    required this.transactions,
    required this.title,
    required this.history,
    required this.onViewAll,
    required this.onAction,
  });

  final List<Transaction> transactions;
  final String title;
  final bool history;
  final VoidCallback onViewAll;
  final void Function(TransactionAction, Transaction) onAction;

  @override
  Widget build(BuildContext context) => Panel(
    title: title,
    trailing: history
        ? null
        : TextButton(onPressed: onViewAll, child: const Text('View all')),
    child: transactions.isEmpty
        ? Text(history ? 'No matching transactions.' : 'No transactions yet.')
        : Column(
            children: [
              for (final transaction in transactions)
                LedgerRow(
                  transaction.label,
                  transaction.details,
                  transaction.signedAmount,
                  kind: transaction.kind,
                  icon: transaction.locked
                      ? Icons.lock_outline
                      : transaction.kind == 'adjustment'
                      ? Icons.tune
                      : switch (transaction.movement) {
                          'Withdraw' => Icons.atm,
                          'Deposit' => Icons.savings_outlined,
                          'Transfer' => Icons.swap_horiz,
                          _ => switch (transaction.kind) {
                            'income' => Icons.south_west_rounded,
                            'expense' => Icons.north_east_rounded,
                            _ => Icons.people_outline,
                          },
                        },
                  footer: transaction.deleted && !transaction.readOnly
                      ? Wrap(
                          spacing: 8,
                          children: [
                            TextButton(
                              onPressed: () => onAction(
                                TransactionAction.restore,
                                transaction,
                              ),
                              child: const Text('Restore'),
                            ),
                            TextButton(
                              onPressed: () => onAction(
                                TransactionAction.permanentlyDelete,
                                transaction,
                              ),
                              style: TextButton.styleFrom(
                                foregroundColor: Theme.of(
                                  context,
                                ).colorScheme.error,
                              ),
                              child: const Text('Delete permanently'),
                            ),
                          ],
                        )
                      : null,
                  action: transaction.deleted || transaction.readOnly
                      ? null
                      : PopupMenuButton<TransactionAction>(
                          tooltip: 'Actions for ${transaction.label}',
                          onSelected: (action) => onAction(action, transaction),
                          itemBuilder: (context) => const [
                            PopupMenuItem(
                              value: TransactionAction.edit,
                              child: Text('Edit'),
                            ),
                            PopupMenuItem(
                              value: TransactionAction.delete,
                              child: Text('Delete'),
                            ),
                          ],
                        ),
                ),
            ],
          ),
  );
}

class LedgerRow extends StatelessWidget {
  const LedgerRow(
    this.label,
    this.detail,
    this.amount, {
    super.key,
    this.action,
    this.footer,
    required this.icon,
    required this.kind,
  });
  final String kind;
  final String label;
  final String detail;
  final String amount;
  final Widget? action;
  final Widget? footer;
  final IconData icon;

  @override
  Widget build(BuildContext context) => Column(
    children: [
      Divider(height: 1, color: Theme.of(context).colorScheme.outlineVariant),
      Padding(
        padding: const EdgeInsets.symmetric(vertical: 12),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            EntryIcon(icon, entryColor(context, kind)),
            const SizedBox(width: 12),
            Expanded(
              flex: 3,
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    label,
                    style: const TextStyle(fontWeight: FontWeight.w600),
                  ),
                  if (detail.isNotEmpty)
                    Text(detail, style: Theme.of(context).textTheme.bodySmall),
                ],
              ),
            ),
            const SizedBox(width: 12),
            Flexible(
              flex: 2,
              child: Align(
                alignment: Alignment.topRight,
                child: Text(
                  amount,
                  textAlign: TextAlign.end,
                  style: TextStyle(
                    fontWeight: FontWeight.w700,
                    color: kind == "income" || kind == "expense"
                        ? entryColor(context, kind)
                        : null,
                  ),
                ),
              ),
            ),
            if (action != null) action!,
          ],
        ),
      ),
      if (footer != null)
        Align(alignment: Alignment.centerLeft, child: footer!),
    ],
  );
}

class EntryForm extends StatefulWidget {
  const EntryForm({
    super.key,

    required this.data,
    required this.api,
    required this.onSaved,
    this.transaction,
    this.onCancel,
  });

  final Ledger data;
  final LedgerApi api;
  final VoidCallback onSaved;
  final Transaction? transaction;
  final VoidCallback? onCancel;

  @override
  State<EntryForm> createState() => _EntryFormState();
}

class _EntryFormState extends State<EntryForm> {
  late final amount = TextEditingController(
    text: widget.transaction?.amount ?? '',
  );
  late final date = TextEditingController(
    text: widget.transaction?.date ?? widget.data.today,
  );
  late final description = TextEditingController(
    text: widget.transaction?.description,
  );
  late String? account = widget.transaction?.accountId;
  late String? destination = widget.transaction?.destinationId;
  late String kind = widget.transaction?.kind ?? 'expense';
  bool twoSources = false;
  bool get transfer => kind == 'transfer';
  Account? get source =>
      widget.data.accounts.where((a) => a.id == account).firstOrNull;

  String? message;
  bool saving = false;
  Map<String, String> errors = {};
  bool get forOthers => widget.transaction?.forOthers ?? kind == 'for_others';

  @override
  void dispose() {
    amount.dispose();
    date.dispose();
    description.dispose();
    super.dispose();
  }

  Future<void> save() async {
    if (saving) return;
    if (widget.transaction?.date != date.text) {
      final error = dateError(date.text, widget.data.today);
      if (error != null) {
        setState(() => errors = {'date': error});
        return;
      }
    }
    if (transfer) {
      final value = BigInt.tryParse(amount.text.trim());
      if (source == null ||
          destination == null ||
          account == destination ||
          value == null ||
          value <= BigInt.zero) {
        setState(
          () => errors = {
            if (source == null) 'account_id': 'Choose a source account.',
            if (destination == null || account == destination)
              'destination_account_id': 'Choose a different destination.',
            if (value == null || value <= BigInt.zero)
              'amount': 'Enter a positive whole-yen amount.',
          },
        );
        return;
      }
      if (widget.transaction == null && value > BigInt.parse(source!.balance)) {
        setState(
          () => errors = {'amount': 'Insufficient funds in ${source!.name}.'},
        );
        return;
      }
    }
    final onSaved = widget.onSaved;
    setState(() {
      saving = true;
      errors = {};
      message = null;
    });
    try {
      final fields = {
        if (!forOthers) 'account_id': account ?? '',
        if (transfer) 'destination_account_id': destination!,
        'amount': amount.text,
        'date': date.text,
        'description': description.text,
      };
      final transaction = widget.transaction;
      if (!await reviewedSave(
        context,
        widget.api,
        transaction == null ? 'POST' : 'PUT',
        transaction == null ? 'transactions' : 'transactions/${transaction.id}',
        {
          ...fields,
          if (transaction == null) 'kind': kind,
          if (kind == 'expense' && twoSources) 'chooseSource': true,
        },
      ))
        return;
    } on SaveError catch (error) {
      if (mounted)
        setState(() {
          errors = error.fields;
          message = error.fields['transaction'];
        });
      return;
    } catch (_) {
      if (mounted)
        setState(
          () => message =
              'Could not confirm the save. Check your records before trying again.',
        );
      return;
    } finally {
      if (mounted) setState(() => saving = false);
    }
    if (mounted && widget.transaction == null && forOthers) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Payment recorded in Transactions.')),
      );
    }
    onSaved();
  }

  Future<void> pickDate() async {
    final firstDate = DateTime(1900);
    final lastDate = lastLedgerDate(widget.data.today);
    final typed = DateTime.tryParse(date.text);
    final selected = await showDatePicker(
      context: context,
      firstDate: firstDate,
      lastDate: lastDate,
      initialDate:
          typed != null &&
              !typed.isBefore(firstDate) &&
              !typed.isAfter(lastDate)
          ? typed
          : DateTime.parse(widget.data.today),
    );
    if (mounted && selected != null)
      date.text = selected.toIso8601String().split('T').first;
  }

  @override
  Widget build(BuildContext context) {
    final editing = widget.transaction != null;
    final addingTransaction = !editing;
    final form = Panel(
      title: editing
          ? (transfer ? 'Edit transfer' : 'Edit transaction')
          : 'Add transaction',
      child: AutofillGroup(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          spacing: 16,
          children: [
            if (addingTransaction)
              Semantics(
                label: 'Transaction type',
                container: true,
                child: SegmentedButton<String>(
                  style: SegmentedButton.styleFrom(
                    padding: const EdgeInsets.symmetric(horizontal: 4),
                  ),
                  showSelectedIcon: false,
                  segments: [
                    const ButtonSegment(value: 'income', label: Text('In')),
                    const ButtonSegment(value: 'expense', label: Text('Out')),
                    const ButtonSegment(
                      value: 'for_others',
                      label: Text('Others'),
                    ),
                    ButtonSegment(
                      value: 'transfer',
                      enabled: widget.data.accounts.length >= 2,
                      label: const Text('Transfer'),
                    ),
                  ],
                  selected: {kind},
                  onSelectionChanged: saving
                      ? null
                      : (selection) => setState(() {
                          kind = selection.single;
                          errors = {};
                        }),
                ),
              ),
            if (addingTransaction && widget.data.accounts.length < 2)
              const Text('Add a second account to enable transfers.'),
            if (!forOthers)
              DropdownButtonFormField<String>(
                isExpanded: true,
                initialValue: account,
                items: [
                  for (final choice in widget.data.accounts)
                    DropdownMenuItem(
                      value: choice.id,
                      child: Text(choice.name, overflow: TextOverflow.ellipsis),
                    ),
                ],
                onChanged: saving
                    ? null
                    : (value) => setState(() {
                        account = value;
                        if (destination == value) destination = null;
                        errors = {};
                      }),
                decoration: InputDecoration(
                  labelText: transfer ? 'From account' : 'Account',
                  helperText: transfer && source != null
                      ? 'Available: ${yen(source!.balance)}'
                      : null,
                  errorText: errors['account_id'],
                ),
              )
            else
              const Text(
                'Recorded in Transactions without changing your balance.',
              ),
            if (transfer)
              DropdownButtonFormField<String>(
                key: ValueKey(account),
                initialValue: destination,
                isExpanded: true,
                decoration: InputDecoration(
                  labelText: 'To account',
                  errorText: errors['destination_account_id'],
                ),
                items: [
                  for (final choice in widget.data.accounts)
                    if (choice.id != account)
                      DropdownMenuItem(
                        value: choice.id,
                        child: Text(
                          choice.name,
                          overflow: TextOverflow.ellipsis,
                        ),
                      ),
                ],
                onChanged: saving
                    ? null
                    : (id) => setState(() => destination = id),
              ),
            TextField(
              controller: amount,
              enabled: !saving,
              keyboardType: TextInputType.number,
              onSubmitted: (_) => save(),
              decoration: InputDecoration(
                labelText: 'Amount (¥)',
                errorText: errors['amount'],
              ),
            ),

            TextField(
              controller: date,
              enabled: !saving,
              decoration: InputDecoration(
                labelText: 'Date (YYYY-MM-DD)',
                errorText: errors['date'],
                suffixIcon: IconButton(
                  tooltip: 'Choose date',
                  onPressed: saving ? null : pickDate,
                  icon: const Icon(Icons.calendar_today_outlined),
                ),
              ),
            ),
            TextField(
              controller: description,
              enabled: !saving,
              onSubmitted: (_) => save(),
              decoration: const InputDecoration(
                labelText: 'Description (optional)',
              ),
            ),
            if (kind == 'expense' && widget.data.accounts.length > 1)
              CheckboxListTile(
                contentPadding: EdgeInsets.zero,
                dense: true,
                controlAffinity: ListTileControlAffinity.leading,
                title: const Text('Split payment or transfer first'),
                value: twoSources,
                onChanged: saving
                    ? null
                    : (v) => setState(() => twoSources = v!),
              ),
            if (message != null)
              Semantics(liveRegion: true, child: Text(message!)),
            FilledButton(
              onPressed: saving ? null : save,
              child: Text(
                saving
                    ? 'Saving…'
                    : (editing ? 'Save changes' : 'Save transaction'),
              ),
            ),
            if (widget.onCancel != null)
              TextButton(
                onPressed: saving ? null : widget.onCancel,
                child: const Text('Cancel'),
              ),
          ],
        ),
      ),
    );
    return editing ? PopScope(canPop: !saving, child: form) : form;
  }
}
