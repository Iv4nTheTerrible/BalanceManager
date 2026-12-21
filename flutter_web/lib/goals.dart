import 'package:flutter/material.dart';
import 'ledger.dart';
import 'funding.dart';
import 'appearance.dart';

class GoalsPage extends StatefulWidget {
  const GoalsPage({super.key, required this.api});
  final LedgerApi api;
  @override
  State<GoalsPage> createState() => _GoalsState();
}

class _GoalsState extends State<GoalsPage> {
  late Future<Json> data = widget.api.readData('goals');
  bool completed = false;
  void refresh() => setState(() => data = widget.api.readData('goals'));
  Future<void> edit(Json model, {Json? goal, Json? account}) async {
    final saved = await showDialog<bool>(
      context: context,
      barrierDismissible: false,
      builder: (_) =>
          _Editor(api: widget.api, model: model, goal: goal, account: account),
    );
    if (saved == true && mounted) refresh();
  }

  Future<void> action(Json model, Json goal, String choice) async {
    if (choice == 'Edit goal') return edit(model, goal: goal);
    final path = "goals/${goal['uuid']}";
    try {
      if (choice == 'Complete goal') {
        final saved = await showDialog<bool>(
          context: context,
          barrierDismissible: false,
          builder: (_) =>
              _CompleteGoal(goal: goal, model: model, api: widget.api),
        );
        if (saved == true && mounted) {
          refresh();
          ScaffoldMessenger.of(
            context,
          ).showSnackBar(const SnackBar(content: Text('Goal completed.')));
        }
        return;
      }
      final items =
          (await widget.api.readData('$path/history'))['events'] as List;
      if (!mounted) return;
      await showDialog<void>(
        context: context,
        builder: (ctx) => AlertDialog(
          title: Text(goal['name']),
          content: SizedBox(
            width: 430,
            child: items.isEmpty
                ? const Text('No savings changes yet.')
                : ListView.builder(
                    shrinkWrap: true,
                    itemCount: items.length,
                    itemBuilder: (_, i) {
                      final item = items[i];
                      return ListTile(
                        contentPadding: EdgeInsets.zero,
                        title: Text("${item['account']} · ${item['reason']}"),
                        subtitle: Text(item['day']),
                        trailing: Text(yen(item['delta'])),
                      );
                    },
                  ),
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(ctx),
              child: const Text('Close'),
            ),
          ],
        ),
      );
    } catch (e) {
      if (mounted)
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(
              e is SaveError
                  ? e.fields.values.first
                  : 'Could not load goal history.',
            ),
          ),
        );
    }
  }

  @override
  Widget build(BuildContext context) => FutureBuilder<Json>(
    future: data,
    builder: (context, snap) {
      if (snap.hasError)
        return Center(
          child: TextButton(
            onPressed: refresh,
            child: const Text('Could not load goals. Retry'),
          ),
        );
      if (!snap.hasData)
        return const Center(child: CircularProgressIndicator());
      final model = snap.requireData;
      final theme = Theme.of(context);
      final goals = (model['goals'] as List)
          .cast<Json>()
          .where((g) => (g['completed'] != null) == completed)
          .toList();
      final accounts = (model['accounts'] as List).cast<Json>();
      return ListView(
        padding: const EdgeInsets.symmetric(vertical: 24),
        children: [
          Wrap(
            alignment: WrapAlignment.spaceBetween,
            crossAxisAlignment: WrapCrossAlignment.center,
            runSpacing: 12,
            spacing: 12,
            children: [
              Text('Savings goals', style: theme.textTheme.headlineSmall),
              FilledButton.icon(
                icon: const Icon(Icons.add),
                onPressed: () => edit(model),
                label: const Text('Add goal'),
              ),
            ],
          ),
          const SizedBox(height: 16),
          Align(
            alignment: Alignment.centerLeft,
            child: SegmentedButton<bool>(
              segments: const [
                ButtonSegment(value: false, label: Text('Active')),
                ButtonSegment(value: true, label: Text('Completed')),
              ],
              showSelectedIcon: false,
              selected: {completed},
              onSelectionChanged: (s) => setState(() => completed = s.single),
            ),
          ),
          const SizedBox(height: 18),
          LayoutBuilder(
            builder: (ctx, box) {
              final wide = box.maxWidth >= 840;
              final list = Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  if (goals.isEmpty)
                    Card(
                      margin: EdgeInsets.zero,
                      child: Padding(
                        padding: const EdgeInsets.all(32),
                        child: Column(
                          children: [
                            Icon(
                              Icons.flag_outlined,
                              size: 40,
                              color: theme.colorScheme.primary,
                            ),
                            const SizedBox(height: 12),
                            Text(
                              completed
                                  ? 'No completed goals yet'
                                  : 'What are you saving for?',
                              style: theme.textTheme.titleLarge,
                              textAlign: TextAlign.center,
                            ),
                            if (!completed) ...[
                              const SizedBox(height: 10),
                              const Text(
                                'Add a target and link your accounts to start saving automatically.',
                                textAlign: TextAlign.center,
                              ),
                            ],
                          ],
                        ),
                      ),
                    ),
                  for (final goal in goals)
                    _GoalCard(
                      goal: goal,
                      today: model['today'],
                      onAction: (v) => action(model, goal, v),
                    ),
                ],
              );
              final funding = Card(
                margin: EdgeInsets.zero,
                child: Padding(
                  padding: const EdgeInsets.all(18),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      Text(
                        'Account funding',
                        style: theme.textTheme.titleLarge,
                      ),
                      const SizedBox(height: 6),
                      Text(
                        'Set spending buffers and choose which goals each account funds first.',
                        style: theme.textTheme.bodySmall,
                      ),
                      for (final a in accounts) ...[
                        const Divider(height: 28),
                        ListTile(
                          contentPadding: EdgeInsets.zero,
                          title: Text(a['name']),
                          subtitle: Text(
                            "${yen(a['available'])} outside goals\nBuffer · ${a['mode'] == 'none'
                                ? 'None'
                                : a['mode'] == 'fixed'
                                ? yen(a['value'])
                                : "${a['value']}%"}",
                          ),
                          trailing: const Icon(Icons.tune),
                          onTap: () => edit(model, account: a),
                        ),
                      ],
                    ],
                  ),
                ),
              );
              if (wide)
                return Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Expanded(child: list),
                    const SizedBox(width: 20),
                    SizedBox(width: 330, child: funding),
                  ],
                );
              return Column(
                children: [list, const SizedBox(height: 16), funding],
              );
            },
          ),
        ],
      );
    },
  );
}

class _GoalCard extends StatelessWidget {
  const _GoalCard({
    required this.goal,
    required this.today,
    required this.onAction,
  });
  final Json goal;
  final String today;
  final ValueChanged<String> onAction;
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final g = goal;
    final done = g['completed'] != null;
    final saved = BigInt.parse(g['saved']), target = BigInt.parse(g['target']);
    final funded = saved >= target;
    final color = funded || done
        ? entryColor(context, 'income')
        : theme.colorScheme.primary;
    final deadline = g['deadline'];
    final Json? f = g['forecast'];
    return Card(
      margin: const EdgeInsets.only(bottom: 16),
      child: Padding(
        padding: const EdgeInsets.all(20),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Row(
              children: [
                EntryIcon(
                  done || funded ? Icons.check_rounded : Icons.flag_outlined,
                  color,
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: Text(g['name'], style: theme.textTheme.titleLarge),
                ),
                PopupMenuButton<String>(
                  tooltip: "Actions for ${g['name']}",
                  onSelected: onAction,
                  itemBuilder: (_) => [
                    for (final label in [
                      if (!done) 'Edit goal',
                      'History',
                      if (!done) 'Complete goal',
                    ])
                      PopupMenuItem(value: label, child: Text(label)),
                  ],
                ),
              ],
            ),
            const SizedBox(height: 16),
            Wrap(
              alignment: WrapAlignment.spaceBetween,
              children: [
                Text(
                  "${yen(g['saved'])} of ${yen(g['target'])}",
                  style: theme.textTheme.titleMedium,
                ),
                Text(
                  "${saved * BigInt.from(100) ~/ target}%",
                  style: theme.textTheme.titleMedium?.copyWith(color: color),
                ),
              ],
            ),
            const SizedBox(height: 8),
            LinearProgressIndicator(
              value: saved.toDouble() / target.toDouble(),
              color: color,
              minHeight: 9,
              borderRadius: BorderRadius.circular(8),
            ),
            const SizedBox(height: 8),
            Text(
              done
                  ? "Completed · ${g['completed']}"
                  : funded
                  ? 'Funded · Savings reserved'
                  : "${yen((target - saved).toString())} remaining",
              style: theme.textTheme.bodySmall,
            ),
            if (!done) ...[
              const Divider(height: 26),
              if ((g['accounts'] as List).isEmpty)
                Align(
                  alignment: Alignment.centerLeft,
                  child: TextButton.icon(
                    onPressed: () => onAction('Edit goal'),
                    icon: const Icon(Icons.link),
                    label: const Text('Link account'),
                  ),
                ),
              for (final a in g['accounts'])
                Padding(
                  padding: const EdgeInsets.symmetric(vertical: 3),
                  child: Row(
                    children: [
                      Expanded(child: Text(a['name'])),
                      Text(yen(a['amount'])),
                    ],
                  ),
                ),
              if (deadline != null) ...[
                const Divider(height: 26),
                Text(
                  "${!funded && deadline.compareTo(today) < 0 ? 'Overdue' : 'Deadline'} · $deadline",
                  style: theme.textTheme.titleMedium,
                ),
                if (f != null && !funded) ...[
                  if (f['required'] != null)
                    Text("${yen(f['required'])} needed per month"),
                  const SizedBox(height: 8),
                  Text("History · ${f['history']}"),
                  Text("Upcoming · ${f['upcoming']}"),
                ],
              ],
              const SizedBox(height: 16),
              Align(
                alignment: Alignment.centerRight,
                child: FilledButton.tonalIcon(
                  onPressed: () => onAction('Complete goal'),
                  icon: const Icon(Icons.shopping_bag_outlined),
                  label: const Text('Record purchase'),
                ),
              ),
            ],
          ],
        ),
      ),
    );
  }
}

class _Editor extends StatefulWidget {
  const _Editor({
    required this.api,
    required this.model,
    this.goal,
    this.account,
  });
  final LedgerApi api;
  final Json model;
  final Json? goal, account;
  @override
  State<_Editor> createState() => _EditorState();
}

class _EditorState extends State<_Editor> {
  bool get account => widget.account != null;
  late String name = widget.goal?['name'] ?? '';
  late String target = widget.goal?['target'] ?? '';
  late String mode = widget.account?['mode'] ?? 'none';
  late String amount = widget.account?['value'] ?? '0';
  late final deadline = TextEditingController(text: widget.goal?['deadline']);
  late final List<String> order = account
      ? List<String>.from(widget.account!['goals'])
      : [for (final a in widget.goal?['accounts'] ?? []) a['id'] as String];
  bool busy = false;
  String? error;
  @override
  void dispose() {
    deadline.dispose();
    super.dispose();
  }

  void move(int index, int delta) =>
      setState(() => order.insert(index + delta, order.removeAt(index)));
  Future<void> save() async {
    if (busy) return;
    final date = deadline.text.trim();
    if (date.isNotEmpty && dateError(date, widget.model['today']) != null) {
      setState(() => error = dateError(date, widget.model['today']));
      return;
    }
    setState(() {
      busy = true;
      error = null;
    });
    try {
      final ok = await reviewedSave(
        context,
        widget.api,
        account || widget.goal != null ? 'PUT' : 'POST',
        account
            ? "accounts/${widget.account!['id']}/funding"
            : widget.goal == null
            ? 'goals'
            : "goals/${widget.goal!['uuid']}",
        account
            ? {
                'goals': order,
                'mode': mode,
                'value': mode == 'none' ? '0' : amount,
              }
            : {
                'name': name,
                'target': target,
                'deadline': date,
                'accounts': order,
              },
      );
      if (ok && mounted) Navigator.pop(context, true);
    } catch (e) {
      if (mounted)
        setState(
          () => error = e is SaveError
              ? e.fields.values.first
              : 'Could not save. Check your entries and try again.',
        );
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final today = widget.model['today'] as String;
    final entries = <String, String>{
      for (final row in widget.model[account ? 'goals' : 'accounts'])
        row[account ? 'uuid' : 'id'] as String: row['name'] as String,
    };
    return AlertDialog(
      scrollable: true,
      title: Text(
        account
            ? widget.account!['name']
            : widget.goal == null
            ? 'Add goal'
            : 'Edit goal',
      ),
      content: SizedBox(
        width: 430,
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            const SizedBox(height: 6),
            if (account) ...[
              DropdownButtonFormField<String>(
                initialValue: mode,
                decoration: const InputDecoration(labelText: 'Spending buffer'),
                items: const [
                  DropdownMenuItem(value: 'none', child: Text('None')),
                  DropdownMenuItem(value: 'fixed', child: Text('Fixed amount')),
                  DropdownMenuItem(value: 'percent', child: Text('Percentage')),
                ],
                onChanged: (v) => setState(() => mode = v!),
              ),
              if (mode != 'none') ...[
                const SizedBox(height: 14),
                TextFormField(
                  initialValue: amount,
                  keyboardType: TextInputType.number,
                  decoration: InputDecoration(
                    labelText: mode == 'fixed'
                        ? 'Keep available (¥)'
                        : 'Keep available (%)',
                  ),
                  onChanged: (v) => amount = v,
                ),
              ],
            ] else ...[
              TextFormField(
                initialValue: name,
                decoration: const InputDecoration(labelText: 'Goal name'),
                onChanged: (v) => name = v,
              ),
              const SizedBox(height: 16),
              TextFormField(
                initialValue: target,
                keyboardType: TextInputType.number,
                decoration: const InputDecoration(labelText: 'Target (¥)'),
                onChanged: (v) => target = v,
              ),
              const SizedBox(height: 16),
              TextField(
                controller: deadline,
                decoration: InputDecoration(
                  labelText: 'Deadline (optional)',
                  hintText: 'YYYY-MM-DD',
                  suffixIcon: IconButton(
                    tooltip: 'Choose deadline',
                    icon: const Icon(Icons.calendar_month_outlined),
                    onPressed: () async {
                      final selected = await showDatePicker(
                        context: context,
                        initialDate: dateError(deadline.text, today) == null
                            ? DateTime.parse(deadline.text)
                            : DateTime.parse(today),
                        firstDate: DateTime(1900),
                        lastDate: lastLedgerDate(today),
                      );
                      if (selected != null && mounted)
                        deadline.text = selected
                            .toIso8601String()
                            .split('T')
                            .first;
                    },
                  ),
                ),
              ),
            ],
            const SizedBox(height: 18),
            Text(
              account ? 'Goal priority' : 'Linked accounts',
              style: Theme.of(context).textTheme.titleMedium,
            ),
            Text(
              account
                  ? 'New funds go to the first goal with room.'
                  : 'Accounts contribute in the order shown. Uncheck to disconnect.',
              style: Theme.of(context).textTheme.bodySmall,
            ),
            if (account && order.isEmpty) const Text('No linked goals yet.'),
            for (final key in [
              ...order,
              if (!account) ...entries.keys.where((k) => !order.contains(k)),
            ])
              Row(
                children: [
                  if (!account)
                    Checkbox(
                      value: order.contains(key),
                      onChanged: (v) => setState(() {
                        if (v == true) {
                          order.add(key);
                        } else {
                          order.remove(key);
                        }
                      }),
                    ),
                  Expanded(child: Text(entries[key]!)),
                  if (order.contains(key)) ...[
                    IconButton(
                      tooltip: 'Move up',
                      onPressed: order.first == key
                          ? null
                          : () => move(order.indexOf(key), -1),
                      icon: const Icon(Icons.arrow_upward, size: 19),
                    ),
                    IconButton(
                      tooltip: 'Move down',
                      onPressed: order.last == key
                          ? null
                          : () => move(order.indexOf(key), 1),
                      icon: const Icon(Icons.arrow_downward, size: 19),
                    ),
                  ],
                ],
              ),
            if (error != null)
              Text(
                error!,
                style: TextStyle(color: Theme.of(context).colorScheme.error),
              ),
          ],
        ),
      ),
      actions: [
        TextButton(
          onPressed: busy ? null : () => Navigator.pop(context),
          child: const Text('Cancel'),
        ),
        FilledButton(
          onPressed: busy ? null : save,
          child: Text(account ? 'Save funding' : 'Save goal'),
        ),
      ],
    );
  }
}

class _CompleteGoal extends StatefulWidget {
  const _CompleteGoal({
    required this.goal,
    required this.model,
    required this.api,
  });
  final Json goal, model;
  final LedgerApi api;
  @override
  State<_CompleteGoal> createState() => _CompleteGoalState();
}

class _CompleteGoalState extends State<_CompleteGoal> {
  late final List<Json> accounts = (widget.model['accounts'] as List)
      .cast<Json>();
  late final List<Json> linked = (widget.goal['accounts'] as List).cast<Json>();
  late String? account =
      linked
          .where((a) => BigInt.parse(a['amount']) > BigInt.zero)
          .firstOrNull?['id'] ??
      linked.firstOrNull?['id'] ??
      (accounts.length == 1 ? accounts.first['id'] : null);
  late String amount = widget.goal['target'];
  late String description = widget.goal['name'];
  String get today => widget.model['today'];
  late final day = TextEditingController(text: today);
  bool record = true, split = false, busy = false;
  String? error;
  @override
  void dispose() {
    day.dispose();
    super.dispose();
  }

  Future<void> pick() async {
    final date = await showDatePicker(
      context: context,
      firstDate: DateTime(1900),
      lastDate: DateTime.parse(today),
      initialDate: DateTime.parse(
        day.text.isNotEmpty && dateError(day.text, today, actual: true) == null
            ? day.text
            : today,
      ),
    );
    if (date != null && mounted)
      day.text = date.toIso8601String().split('T').first;
  }

  Future<void> save() async {
    if (busy) return;
    final date = day.text.trim().isEmpty ? today : day.text.trim();
    if (record) {
      final warning = dateError(date, today, actual: true);
      if (warning != null || account == null) {
        setState(() => error = warning ?? 'Choose the account you paid from.');
        return;
      }
    }
    setState(() {
      busy = true;
      error = null;
    });
    try {
      final path = "goals/${widget.goal['uuid']}";
      final ok = await reviewedSave(
        context,
        widget.api,
        'POST',
        record ? '$path/purchase' : '$path/complete',
        record
            ? {
                'account_id': account,
                'amount': amount.trim(),
                'date': date,
                'description': description.trim().isEmpty
                    ? widget.goal['name']
                    : description.trim(),
                if (split) 'chooseSource': true,
              }
            : null,
      );
      if (ok && mounted) Navigator.pop(context, true);
    } catch (e) {
      if (mounted)
        setState(
          () => error = e is SaveError
              ? e.fields.values.first
              : 'Could not confirm the save. Check Goals before retrying.',
        );
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    scrollable: true,
    title: const Text('Complete goal'),
    content: SizedBox(
      width: 420,
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text(
            "${widget.goal['name']} · ${yen(widget.goal['saved'])} saved",
            style: Theme.of(context).textTheme.titleMedium,
          ),
          SwitchListTile(
            contentPadding: EdgeInsets.zero,
            title: const Text('Record expense'),
            value: record,
            onChanged: busy
                ? null
                : (v) => setState(() {
                    record = v;
                    error = null;
                  }),
          ),
          if (record) ...[
            const Text(
              'Record the purchase once. Any unused savings will be released.',
            ),
            const SizedBox(height: 18),
            TextFormField(
              initialValue: amount,
              keyboardType: TextInputType.number,
              decoration: const InputDecoration(labelText: 'Actual price (¥)'),
              onChanged: (v) => amount = v,
            ),
            const SizedBox(height: 16),
            DropdownButtonFormField<String>(
              initialValue: account,
              isExpanded: true,
              decoration: const InputDecoration(labelText: 'Paid from'),
              items: [
                for (final a in accounts)
                  DropdownMenuItem<String>(
                    value: a['id'],
                    child: Text(
                      "${a['name']} · ${yen(a['balance'])}",
                      overflow: TextOverflow.ellipsis,
                    ),
                  ),
              ],
              onChanged: (v) => setState(() => account = v),
            ),
            if (accounts.length > 1)
              CheckboxListTile(
                contentPadding: EdgeInsets.zero,
                dense: true,
                controlAffinity: ListTileControlAffinity.leading,
                title: const Text('Split payment or transfer first'),
                value: split,
                onChanged: (v) => setState(() => split = v!),
              ),
            const SizedBox(height: 16),
            TextField(
              controller: day,
              decoration: InputDecoration(
                labelText: 'Purchase date',
                hintText: 'YYYY-MM-DD',
                suffixIcon: IconButton(
                  tooltip: 'Choose purchase date',
                  icon: const Icon(Icons.calendar_month_outlined),
                  onPressed: pick,
                ),
              ),
            ),
            const SizedBox(height: 16),
            TextFormField(
              initialValue: description,
              decoration: const InputDecoration(labelText: 'Description'),
              onChanged: (v) => description = v,
            ),
          ] else
            const Text(
              'Finish without a new transaction. Choose this if you already recorded the purchase.',
            ),
          if (error != null)
            Padding(
              padding: const EdgeInsets.only(top: 12),
              child: Text(
                error!,
                style: TextStyle(color: Theme.of(context).colorScheme.error),
              ),
            ),
        ],
      ),
    ),
    actions: [
      TextButton(
        onPressed: busy ? null : () => Navigator.pop(context),
        child: const Text('Cancel'),
      ),
      FilledButton(
        onPressed: busy ? null : save,
        child: Text(record ? 'Review expense' : 'Review completion'),
      ),
    ],
  );
}
