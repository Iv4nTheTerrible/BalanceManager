import 'language.dart';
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
    if (confirm) notify(tr('Transaction confirmed.'));
  }

  Future<void> change(UpcomingItem item, String action) async {
    final label = action == 'cancel'
        ? tr('Cancel item')
        : tr(action[0].toUpperCase() + action.substring(1));
    if (action != 'resume') {
      final accepted = await showDialog<bool>(
        context: context,
        builder: (context) => AlertDialog(
          title: Text('$label ${item.label}?'),
          content: Text(switch (action) {
            'end' => tr(
              'Remove pending occurrences from today onward and stop this schedule. Overdue and confirmed items stay.',
            ),
            'pause' => tr(
              'Suspend automatic occurrences until resumed. Individually edited items stay.',
            ),
            'skip' =>
              (isJapanese
                  ? '${item.dueDate}の予定だけをスキップします。'
                  : 'Skip only the occurrence due ${item.dueDate}.'),
            _ => tr('Remove this pending item.'),
          }),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(context),
              child: Text(tr('Go back')),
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
      notify(error.fields['transaction'] ?? tr('Could not update the item.'));
    } catch (_) {
      notify(tr('Could not update the item.'));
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
        return Center(
          child: CircularProgressIndicator(
            semanticsLabel: tr('Loading upcoming items'),
          ),
        );
      }
      if (snapshot.hasError) {
        return Center(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Text(tr('Could not load upcoming items.')),
              TextButton(
                onPressed: () => setState(load),
                child: Text(tr('Retry')),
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
                  tr('Upcoming'),
                  style: Theme.of(context).textTheme.headlineSmall,
                ),
              ),
              FilledButton.icon(
                onPressed: () => openForm(data),
                icon: const Icon(Icons.add),
                label: Text(tr('Add upcoming item')),
              ),
            ],
          ),
          const SizedBox(height: 16),
          Align(
            alignment: Alignment.centerLeft,
            child: SegmentedButton<int>(
              showSelectedIcon: false,
              segments: [
                ButtonSegment(value: 0, label: Text(tr('Pending'))),
                ButtonSegment(value: 1, label: Text(tr('Confirmed'))),
                ButtonSegment(value: 2, label: Text(tr('Recurring'))),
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
                  ? tr('No recurring schedules yet.')
                  : section == 1
                  ? tr('No confirmed items yet.')
                  : tr('No pending items.'),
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
                          Chip(
                            avatar: Icon(Icons.repeat, size: 16),
                            label: Text(tr('Recurring')),
                            visualDensity: VisualDensity.compact,
                          ),
                        if (item.isSchedule) Chip(label: Text(tr(item.status))),
                        if (!item.isSchedule &&
                            !item.confirmed &&
                            item.dueDate.compareTo(data.today) < 0)
                          Text(
                            tr('Overdue'),
                            style: TextStyle(
                              color: Theme.of(context).colorScheme.error,
                            ),
                          ),
                      ],
                    ),
                    if (item.isSchedule) ...[
                      Text(
                        (isJapanese
                            ? '${item.direction}・${item.dueDate}から${item.cadence}'
                            : '${item.direction} - ${item.cadence} from ${item.dueDate}'),
                      ),
                      if (item.endDate != null)
                        Text(
                          (isJapanese
                              ? '${item.endDate}まで'
                              : 'Through ${item.endDate}'),
                        ),
                      if (item.limit != null) Text('${item.limit} occurrences'),
                    ] else
                      Text(
                        (isJapanese
                            ? '${item.direction}・予定日 ${item.dueDate}'
                            : '${item.direction} · Due ${item.dueDate}'),
                      ),
                    Text(
                      item.expectedAmount == null
                          ? tr('Expected amount unknown')
                          : (isJapanese
                                ? '予定金額 ${yen(item.expectedAmount!)}'
                                : 'Expected ${yen(item.expectedAmount!)}'),
                    ),
                    if (item.accountName != null)
                      Text(accountLabel(item.accountName!)),
                    if (item.actualAmount != null)
                      Text(
                        (isJapanese
                            ? '確定金額 ${yen(item.actualAmount!)}・${item.actualDate}・${accountLabel(item.actualAccountName ?? "")}'
                            : 'Actual ${yen(item.actualAmount!)} · ${item.actualDate} · ${item.actualAccountName}'),
                      ),
                    if (item.transactionStatus == 'trash')
                      Text(tr('Linked transaction is in Trash')),
                    if (item.transactionStatus == 'deleted')
                      Text(tr('Linked transaction was permanently deleted')),
                    if (item.isSchedule && item.status != 'ended')
                      Wrap(
                        spacing: 8,
                        children: [
                          TextButton(
                            onPressed: () => openForm(data, item: item),
                            child: Text(tr('Edit schedule')),
                          ),
                          if (item.status == 'paused')
                            TextButton(
                              onPressed: () => change(item, 'resume'),
                              child: Text(tr('Resume')),
                            )
                          else
                            TextButton(
                              onPressed: () => change(item, 'pause'),
                              child: Text(tr('Pause')),
                            ),
                          TextButton(
                            onPressed: () => change(item, 'end'),
                            child: Text(tr('End')),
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
                            child: Text(tr('Confirm')),
                          ),
                          TextButton(
                            onPressed: () => openForm(data, item: item),
                            child: Text(
                              item.recurring
                                  ? tr('Edit occurrence')
                                  : tr('Edit'),
                            ),
                          ),
                          TextButton(
                            onPressed: () => change(
                              item,
                              item.recurring ? 'skip' : 'cancel',
                            ),
                            child: Text(
                              item.recurring ? tr('Skip') : tr('Cancel item'),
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
            'occurrence_limit': tr('Enter a count.'),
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
            'transaction': tr(
              'Could not confirm the save. Check Upcoming before trying again.',
            ),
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
              ? (isJapanese
                    ? '${widget.item!.direction}を確定'
                    : 'Confirm ${widget.item!.direction}')
              : (widget.item == null
                    ? tr('Add upcoming item')
                    : widget.item!.isSchedule
                    ? tr('Edit schedule')
                    : tr('Edit upcoming item')),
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
                  segments: [
                    ButtonSegment(value: 'income', label: Text(tr('In'))),
                    ButtonSegment(value: 'expense', label: Text(tr('Out'))),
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
                  labelText: confirming
                      ? tr('Actual date (optional)')
                      : tr('Due date'),
                  hintText: 'YYYY-MM-DD',
                  helperText: confirming
                      ? tr('Defaults to today in Japan.')
                      : null,
                  errorText: errors[confirming ? 'actual_date' : 'due_date'],
                  suffixIcon: IconButton(
                    tooltip: tr('Choose date'),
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
                      ? tr('Actual amount (¥)')
                      : tr('Expected amount (optional)'),
                  errorText: errors[confirming ? 'amount' : 'expected_amount'],
                ),
              ),
              if (!confirming)
                TextField(
                  controller: description,
                  enabled: !saving,
                  decoration: InputDecoration(
                    labelText: tr('Description (optional)'),
                  ),
                ),
              DropdownButtonFormField<String>(
                isExpanded: true,
                initialValue: account,
                decoration: InputDecoration(
                  labelText: confirming
                      ? tr('Account')
                      : tr('Account (optional)'),
                  errorText: errors['account_id'],
                ),
                items: [
                  if (!confirming)
                    DropdownMenuItem(
                      value: '',
                      child: Text(tr('Choose later')),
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
                  title: Text(tr('Split payment or transfer first')),
                  value: twoSources,
                  onChanged: saving
                      ? null
                      : (v) => setState(() => twoSources = v!),
                ),
              if (scheduling) ...[
                choice(tr('Repeat'), repeat, {
                  if (widget.item == null) 'never': tr('Never'),
                  'day': (isJapanese ? '毎日' : 'Daily'),
                  'week': (isJapanese ? '毎週' : 'Weekly'),
                  'fortnight': tr('Every two weeks'),
                  'month': (isJapanese ? '毎月' : 'Monthly'),
                  'year': tr('Yearly'),
                  'custom': tr('Custom'),
                }, (v) => repeat = v),
                if (repeat == 'custom') ...[
                  number(tr('Every'), interval, 'interval'),
                  choice(tr('Unit'), unit, {
                    'day': tr('Days'),
                    'week': tr('Weeks'),
                    'month': tr('Months'),
                    'year': tr('Years'),
                  }, (v) => unit = v),
                ],
                if (repeat != 'never') ...[
                  choice(tr('Ends'), ending, {
                    'never': tr('Never'),
                    'date': tr('On a date'),
                    'count': tr('After a number of occurrences'),
                  }, (v) => ending = v),
                  if (ending == 'count')
                    number(tr('Occurrences'), count, 'occurrence_limit'),
                  if (ending == 'date')
                    TextField(
                      controller: end,
                      enabled: !saving,
                      keyboardType: TextInputType.datetime,
                      decoration: InputDecoration(
                        labelText: tr('End date'),
                        hintText: 'YYYY-MM-DD',
                        errorText: errors['end_date'],
                        suffixIcon: IconButton(
                          tooltip: tr('Choose end date'),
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
            child: Text(tr('Cancel')),
          ),
          FilledButton(
            onPressed: saving ? null : save,
            child: Text(
              saving
                  ? tr('Saving…')
                  : (confirming
                        ? tr('Confirm transaction')
                        : tr('Save upcoming item')),
            ),
          ),
        ],
      ),
    );
  }
}
