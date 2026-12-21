import 'funding.dart';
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
  int section = 0;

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

  Future<void> change(UpcomingItem item, String action) async {
    final label = action == 'cancel'
        ? 'Cancel item'
        : action[0].toUpperCase() + action.substring(1);
    if (action != 'resume') {
      final accepted = await showDialog<bool>(
        context: context,
        builder: (context) => AlertDialog(
          title: Text('$label ${item.label}?'),
          content: Text(switch (action) {
            'end' =>
              'Remove pending occurrences from today onward and stop this schedule. Overdue and confirmed items stay.',
            'pause' =>
              'Suspend automatic occurrences until resumed. Individually edited items stay.',
            'skip' => 'Skip only the occurrence due ${item.dueDate}.',
            _ => 'Remove this pending item.',
          }),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(context),
              child: const Text('Go back'),
            ),
            FilledButton(
              onPressed: () => Navigator.pop(context, true),
              child: Text(label),
            ),
          ],
        ),
      );
      if (!mounted || accepted != true) return;
    }
    try {
      final base = item.isSchedule ? 'recurring' : 'upcoming';
      await widget.api.update('POST', '$base/${item.uuid}/$action');
    } on SaveError catch (error) {
      notify(error.fields['transaction'] ?? 'Could not update the item.');
    } catch (_) {
      notify('Could not update the item.');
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
      final items = section == 2
          ? data.schedules
          : data.items
                .where((item) => item.confirmed == (section == 1))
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
            child: SegmentedButton<int>(
              showSelectedIcon: false,
              segments: const [
                ButtonSegment(value: 0, label: Text('Pending')),
                ButtonSegment(value: 1, label: Text('Confirmed')),
                ButtonSegment(value: 2, label: Text('Recurring')),
              ],
              selected: {section},
              onSelectionChanged: (choice) =>
                  setState(() => section = choice.single),
            ),
          ),
          const SizedBox(height: 12),
          if (items.isEmpty)
            Text(
              section == 2
                  ? 'No recurring schedules yet.'
                  : section == 1
                  ? 'No confirmed items yet.'
                  : 'No pending items.',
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
                        if (item.recurring)
                          const Chip(
                            avatar: Icon(Icons.repeat, size: 16),
                            label: Text('Recurring'),
                            visualDensity: VisualDensity.compact,
                          ),
                        if (item.isSchedule) Chip(label: Text(item.status)),
                        if (!item.isSchedule &&
                            !item.confirmed &&
                            item.dueDate.compareTo(data.today) < 0)
                          Text(
                            'Overdue',
                            style: TextStyle(
                              color: Theme.of(context).colorScheme.error,
                            ),
                          ),
                      ],
                    ),
                    if (item.isSchedule) ...[
                      Text(
                        '${item.direction} - ${item.cadence} from ${item.dueDate}',
                      ),
                      if (item.endDate != null) Text('Through ${item.endDate}'),
                      if (item.limit != null) Text('${item.limit} occurrences'),
                    ] else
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
                    if (item.isSchedule && item.status != 'ended')
                      Wrap(
                        spacing: 8,
                        children: [
                          TextButton(
                            onPressed: () => openForm(data, item: item),
                            child: const Text('Edit schedule'),
                          ),
                          if (item.status == 'paused')
                            TextButton(
                              onPressed: () => change(item, 'resume'),
                              child: const Text('Resume'),
                            )
                          else
                            TextButton(
                              onPressed: () => change(item, 'pause'),
                              child: const Text('Pause'),
                            ),
                          TextButton(
                            onPressed: () => change(item, 'end'),
                            child: const Text('End'),
                          ),
                        ],
                      ),
                    if (!item.isSchedule && !item.confirmed)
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
                            child: Text(
                              item.recurring ? 'Edit occurrence' : 'Edit',
                            ),
                          ),
                          TextButton(
                            onPressed: () => change(
                              item,
                              item.recurring ? 'skip' : 'cancel',
                            ),
                            child: Text(
                              item.recurring ? 'Skip' : 'Cancel item',
                            ),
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
    text: widget.confirming ? '' : widget.item?.dueDate ?? widget.data.today,
  );
  late final description = TextEditingController(
    text: widget.item?.description,
  );
  late String kind = widget.item?.kind ?? 'expense';
  late String? account =
      widget.item?.accountId ?? (widget.confirming ? null : '');
  Map<String, String> errors = {};
  bool saving = false;
  bool twoSources = false;

  late final end = TextEditingController(text: widget.item?.endDate);
  late final count = TextEditingController(
    text: widget.item?.limit?.toString(),
  );
  late final interval = TextEditingController(
    text: (widget.item?.interval ?? 1).toString(),
  );
  late String unit = widget.item?.frequency ?? 'day';
  late String repeat = widget.item?.frequency == null
      ? 'never'
      : widget.item!.interval == 1
      ? unit
      : unit == 'week' && widget.item!.interval == 2
      ? 'fortnight'
      : 'custom';
  late String ending = widget.item?.limit != null
      ? 'count'
      : widget.item?.endDate != null
      ? 'date'
      : 'never';
  bool get scheduling => widget.item == null || widget.item!.isSchedule;

  Widget choice(
    String label,
    String value,
    Map<String, String> options,
    ValueChanged<String> select,
  ) => DropdownButtonFormField<String>(
    key: ValueKey(label),
    initialValue: value,
    isExpanded: true,
    decoration: InputDecoration(labelText: label),
    items: [
      for (final e in options.entries)
        DropdownMenuItem(value: e.key, child: Text(e.value)),
    ],
    onChanged: saving ? null : (v) => setState(() => select(v!)),
  );

  Widget number(String label, TextEditingController controller, String field) =>
      TextField(
        controller: controller,
        enabled: !saving,
        keyboardType: TextInputType.number,
        decoration: InputDecoration(labelText: label, errorText: errors[field]),
      );

  @override
  void dispose() {
    end.dispose();
    interval.dispose();
    count.dispose();
    amount.dispose();
    date.dispose();
    description.dispose();
    super.dispose();
  }

  Future<void> pickDate(TextEditingController field) async {
    final today = DateTime.parse(widget.data.today);
    final first = DateTime(1900);
    final last = widget.confirming ? today : lastLedgerDate(widget.data.today);
    final typed = DateTime.tryParse(field.text);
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
      field.text = selected.toIso8601String().split('T').first;
  }

  Future<void> save() async {
    if (saving) return;
    final invalid = dateError(
      date.text,
      widget.data.today,
      actual: widget.confirming,
    );
    final invalidEnd = repeat != 'never' && ending == 'date'
        ? dateError(end.text, widget.data.today)
        : null;
    if (invalid != null ||
        invalidEnd != null ||
        (repeat != 'never' && ending == 'count' && count.text.trim().isEmpty)) {
      setState(
        () => errors = {
          if (invalid != null)
            (widget.confirming ? 'actual_date' : 'due_date'): invalid,
          if (invalidEnd != null) 'end_date': invalidEnd,
          if (ending == 'count' && count.text.trim().isEmpty)
            'occurrence_limit': 'Enter a count.',
        },
      );
      return;
    }
    setState(() {
      saving = true;
      errors = {};
    });
    final item = widget.item;
    try {
      if (widget.confirming) {
        if (!await reviewedSave(
          context,
          widget.api,
          'POST',
          'upcoming/${item!.uuid}/confirm',
          {
            'amount': amount.text,
            'actual_date': date.text,
            if (kind == 'expense' && twoSources) 'chooseSource': true,
            'account_id': account ?? '',
          },
        ))
          return;
      } else {
        await widget.api.update(
          item == null ? 'POST' : 'PUT',
          item == null
              ? 'upcoming'
              : item.isSchedule
              ? 'recurring/${item.uuid}'
              : 'upcoming/${item.uuid}',
          {
            'kind': kind,
            if (scheduling && repeat != 'never') ...{
              'frequency': repeat == 'custom'
                  ? unit
                  : repeat == 'fortnight'
                  ? 'week'
                  : repeat,
              'interval': repeat == 'custom'
                  ? interval.text
                  : repeat == 'fortnight'
                  ? '2'
                  : '1',
              if (ending == 'date') 'end_date': end.text,
              if (ending == 'count') 'occurrence_limit': count.text,
            },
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
                    : widget.item!.isSchedule
                    ? 'Edit schedule'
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
                    onPressed: saving ? null : () => pickDate(date),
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
              if (confirming &&
                  kind == 'expense' &&
                  widget.data.accounts.length > 1)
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
              if (scheduling) ...[
                choice('Repeat', repeat, {
                  if (widget.item == null) 'never': 'Never',
                  'day': 'Daily',
                  'week': 'Weekly',
                  'fortnight': 'Every two weeks',
                  'month': 'Monthly',
                  'year': 'Yearly',
                  'custom': 'Custom',
                }, (v) => repeat = v),
                if (repeat == 'custom') ...[
                  number('Every', interval, 'interval'),
                  choice('Unit', unit, const {
                    'day': 'Days',
                    'week': 'Weeks',
                    'month': 'Months',
                    'year': 'Years',
                  }, (v) => unit = v),
                ],
                if (repeat != 'never') ...[
                  choice('Ends', ending, const {
                    'never': 'Never',
                    'date': 'On a date',
                    'count': 'After a number of occurrences',
                  }, (v) => ending = v),
                  if (ending == 'count')
                    number('Occurrences', count, 'occurrence_limit'),
                  if (ending == 'date')
                    TextField(
                      controller: end,
                      enabled: !saving,
                      keyboardType: TextInputType.datetime,
                      decoration: InputDecoration(
                        labelText: 'End date',
                        hintText: 'YYYY-MM-DD',
                        errorText: errors['end_date'],
                        suffixIcon: IconButton(
                          tooltip: 'Choose end date',
                          onPressed: saving ? null : () => pickDate(end),
                          icon: const Icon(Icons.calendar_today_outlined),
                        ),
                      ),
                    ),
                ],
              ],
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
