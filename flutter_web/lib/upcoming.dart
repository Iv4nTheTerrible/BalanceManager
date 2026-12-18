import 'package:flutter/material.dart';

import 'ledger.dart';

class UpcomingScreen extends StatefulWidget {
  const UpcomingScreen({
    super.key,
    required this.api,
    required this.active,
    required this.onConfirmed,
  });

  final LedgerApi api;
  final bool active;
  final VoidCallback onConfirmed;

  @override
  State<UpcomingScreen> createState() => _UpcomingScreenState();
}

class _UpcomingScreenState extends State<UpcomingScreen> {
  Future<UpcomingData>? schedule;
  bool showConfirmed = false;

  @override
  void initState() {
    super.initState();
    if (widget.active) load();
  }

  @override
  void didUpdateWidget(UpcomingScreen oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (widget.active && !oldWidget.active) load();
  }

  void load() => schedule = widget.api.loadUpcoming();

  Future<void> openForm(
    UpcomingData data, {
    UpcomingItem? item,
    bool confirm = false,
  }) async {
    final saved = await showDialog<bool>(
      context: context,
      barrierDismissible: false,
      builder: (context) => UpcomingForm(
        api: widget.api,
        data: data,
        item: item,
        confirming: confirm,
      ),
    );
    if (!mounted || saved != true) return;
    if (confirm) widget.onConfirmed();
    setState(load);
    if (confirm) notify('Transaction confirmed.');
  }

  Future<void> cancelItem(UpcomingItem item) async {
    final accepted = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Cancel upcoming item?'),
        content: Text(item.label),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context),
            child: const Text('Keep item'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(context, true),
            child: const Text('Cancel item'),
          ),
        ],
      ),
    );
    if (!mounted || accepted != true) return;
    try {
      await widget.api.update('POST', 'upcoming/${item.uuid}/cancel');
    } on SaveError catch (error) {
      notify(error.fields['transaction'] ?? 'Could not cancel the item.');
    } catch (_) {
      notify('Could not confirm cancellation.');
    }
    if (mounted) setState(load);
  }

  void notify(String message) {
    if (mounted)
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(SnackBar(content: Text(message)));
  }

  @override
  Widget build(BuildContext context) => FutureBuilder<UpcomingData>(
    future: schedule,
    builder: (context, snapshot) {
      if (snapshot.connectionState != ConnectionState.done) {
        return const Center(
          child: CircularProgressIndicator(
            semanticsLabel: 'Loading upcoming items',
          ),
        );
      }
      if (snapshot.hasError) {
        return Center(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              const Text('Could not load upcoming items.'),
              TextButton(
                onPressed: () => setState(load),
                child: const Text('Retry'),
              ),
            ],
          ),
        );
      }
      final data = snapshot.requireData;
      final items = data.items
          .where((item) => item.confirmed == showConfirmed)
          .toList();
      return ListView(
        padding: const EdgeInsets.symmetric(vertical: 24),
        children: [
          Wrap(
            alignment: WrapAlignment.spaceBetween,
            crossAxisAlignment: WrapCrossAlignment.center,
            spacing: 12,
            runSpacing: 12,
            children: [
              Semantics(
                header: true,
                child: Text(
                  'Upcoming',
                  style: Theme.of(context).textTheme.headlineSmall,
                ),
              ),
              FilledButton.icon(
                onPressed: () => openForm(data),
                icon: const Icon(Icons.add),
                label: const Text('Add upcoming item'),
              ),
            ],
          ),
          const SizedBox(height: 16),
          Align(
            alignment: Alignment.centerLeft,
            child: SegmentedButton<bool>(
              showSelectedIcon: false,
              segments: const [
                ButtonSegment(value: false, label: Text('Pending')),
                ButtonSegment(value: true, label: Text('Confirmed')),
              ],
              selected: {showConfirmed},
              onSelectionChanged: (choice) =>
                  setState(() => showConfirmed = choice.single),
            ),
          ),
          const SizedBox(height: 12),
          if (items.isEmpty)
            Text(
              showConfirmed ? 'No confirmed items yet.' : 'No pending items.',
            ),
          for (final item in items)
            Card.outlined(
              margin: const EdgeInsets.only(bottom: 12),
              child: Padding(
                padding: const EdgeInsets.all(16),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  spacing: 5,
                  children: [
                    Wrap(
                      spacing: 12,
                      runSpacing: 4,
                      children: [
                        Text(
                          item.label,
                          style: Theme.of(context).textTheme.titleMedium,
                        ),
                        if (!item.confirmed &&
                            item.dueDate.compareTo(data.today) < 0)
                          Text(
                            'Overdue',
                            style: TextStyle(
                              color: Theme.of(context).colorScheme.error,
                            ),
                          ),
                      ],
                    ),
                    Text('${item.direction} · Due ${item.dueDate}'),
                    Text(
                      item.expectedAmount == null
                          ? 'Expected amount unknown'
                          : 'Expected ${yen(item.expectedAmount!)}',
                    ),
                    if (item.accountName != null) Text(item.accountName!),
                    if (item.actualAmount != null)
                      Text(
                        'Actual ${yen(item.actualAmount!)} · ${item.actualDate} · ${item.actualAccountName}',
                      ),
                    if (item.transactionStatus == 'trash')
                      const Text('Linked transaction is in Trash'),
                    if (item.transactionStatus == 'deleted')
                      const Text('Linked transaction was permanently deleted'),
                    if (!item.confirmed)
                      Wrap(
                        spacing: 8,
                        runSpacing: 4,
                        children: [
                          FilledButton(
                            onPressed: () =>
                                openForm(data, item: item, confirm: true),
                            child: const Text('Confirm'),
                          ),
                          TextButton(
                            onPressed: () => openForm(data, item: item),
                            child: const Text('Edit'),
                          ),
                          TextButton(
                            onPressed: () => cancelItem(item),
                            child: const Text('Cancel item'),
                          ),
                        ],
                      ),
                  ],
                ),
              ),
            ),
        ],
      );
    },
  );
}

class UpcomingForm extends StatefulWidget {
  const UpcomingForm({
    super.key,
    required this.api,
    required this.data,
    required this.item,
    required this.confirming,
  });

  final LedgerApi api;
  final UpcomingData data;
  final UpcomingItem? item;
  final bool confirming;

  @override
  State<UpcomingForm> createState() => _UpcomingFormState();
}

class _UpcomingFormState extends State<UpcomingForm> {
  late final amount = TextEditingController(text: widget.item?.expectedAmount);
  late final date = TextEditingController(
    text: widget.confirming ? '' : widget.item?.dueDate,
  );
  late final description = TextEditingController(
    text: widget.item?.description,
  );
  late String kind = widget.item?.kind ?? 'income';
  late String? account =
      widget.item?.accountId ?? (widget.confirming ? null : '');
  Map<String, String> errors = {};
  bool saving = false;

  @override
  void dispose() {
    amount.dispose();
    date.dispose();
    description.dispose();
    super.dispose();
  }

  Future<void> pickDate() async {
    final today = DateTime.parse(widget.data.today);
    final first = DateTime(1);
    final last = widget.confirming ? today : DateTime(9999, 12, 31);
    final typed = DateTime.tryParse(date.text);
    final selected = await showDatePicker(
      context: context,
      firstDate: first,
      lastDate: last,
      initialDate:
          typed != null && !typed.isBefore(first) && !typed.isAfter(last)
          ? typed
          : today,
    );
    if (mounted && selected != null)
      date.text = selected.toIso8601String().split('T').first;
  }

  Future<void> save() async {
    if (saving) return;
    setState(() {
      saving = true;
      errors = {};
    });
    final item = widget.item;
    try {
      if (widget.confirming) {
        await widget.api.update('POST', 'upcoming/${item!.uuid}/confirm', {
          'amount': amount.text,
          'actual_date': date.text,
          'account_id': account ?? '',
        });
      } else {
        await widget.api.update(
          item == null ? 'POST' : 'PUT',
          item == null ? 'upcoming' : 'upcoming/${item.uuid}',
          {
            'kind': kind,
            'due_date': date.text,
            'expected_amount': amount.text,
            'description': description.text,
            'account_id': account ?? '',
          },
        );
      }
      if (mounted) Navigator.pop(context, true);
    } on SaveError catch (error) {
      if (mounted) setState(() => errors = error.fields);
    } catch (_) {
      if (mounted)
        setState(
          () => errors = {
            'transaction':
                'Could not confirm the save. Check Upcoming before trying again.',
          },
        );
    } finally {
      if (mounted) setState(() => saving = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final confirming = widget.confirming;
    return PopScope(
      canPop: !saving,
      child: AlertDialog(
        scrollable: true,
        title: Text(
          confirming
              ? 'Confirm ${widget.item!.direction}'
              : (widget.item == null
                    ? 'Add upcoming item'
                    : 'Edit upcoming item'),
        ),
        content: SizedBox(
          width: 390,
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            spacing: 14,
            children: [
              if (confirming)
                Text(widget.item!.label)
              else
                SegmentedButton<String>(
                  showSelectedIcon: false,
                  segments: const [
                    ButtonSegment(value: 'income', label: Text('In')),
                    ButtonSegment(value: 'expense', label: Text('Out')),
                  ],
                  selected: {kind},
                  onSelectionChanged: saving
                      ? null
                      : (selection) => setState(() => kind = selection.single),
                ),
              TextField(
                controller: date,
                enabled: !saving,
                keyboardType: TextInputType.datetime,
                decoration: InputDecoration(
                  labelText: confirming ? 'Actual date (optional)' : 'Due date',
                  hintText: 'YYYY-MM-DD',
                  helperText: confirming ? 'Defaults to today in Japan.' : null,
                  errorText: errors[confirming ? 'actual_date' : 'due_date'],
                  suffixIcon: IconButton(
                    tooltip: 'Choose date',
                    onPressed: saving ? null : pickDate,
                    icon: const Icon(Icons.calendar_today_outlined),
                  ),
                ),
              ),
              TextField(
                controller: amount,
                enabled: !saving,
                keyboardType: TextInputType.number,
                decoration: InputDecoration(
                  labelText: confirming
                      ? 'Actual amount (¥)'
                      : 'Expected amount (optional)',
                  errorText: errors[confirming ? 'amount' : 'expected_amount'],
                ),
              ),
              if (!confirming)
                TextField(
                  controller: description,
                  enabled: !saving,
                  decoration: const InputDecoration(
                    labelText: 'Description (optional)',
                  ),
                ),
              DropdownButtonFormField<String>(
                isExpanded: true,
                initialValue: account,
                decoration: InputDecoration(
                  labelText: confirming ? 'Account' : 'Account (optional)',
                  errorText: errors['account_id'],
                ),
                items: [
                  if (!confirming)
                    const DropdownMenuItem(
                      value: '',
                      child: Text('Choose later'),
                    ),
                  for (final choice in widget.data.accounts)
                    DropdownMenuItem(
                      value: choice.id,
                      child: Text(choice.name, overflow: TextOverflow.ellipsis),
                    ),
                ],
                onChanged: saving
                    ? null
                    : (choice) => setState(() => account = choice),
              ),
              if (errors['transaction'] case final String message)
                Semantics(liveRegion: true, child: Text(message)),
            ],
          ),
        ),
        actions: [
          TextButton(
            onPressed: saving ? null : () => Navigator.pop(context),
            child: const Text('Cancel'),
          ),
          FilledButton(
            onPressed: saving ? null : save,
            child: Text(
              saving
                  ? 'Saving…'
                  : (confirming ? 'Confirm transaction' : 'Save upcoming item'),
            ),
          ),
        ],
      ),
    );
  }
}
