import 'language.dart';
import 'package:flutter/material.dart';

import 'ledger.dart';

class ReportsScreen extends StatefulWidget {
  const ReportsScreen({
    super.key,
    required this.api,
    required this.active,
    required this.ledgerRevision,
  });

  final LedgerApi api;
  final bool active;
  final int ledgerRevision;

  @override
  State<ReportsScreen> createState() => _ReportsScreenState();
}

class _ReportsScreenState extends State<ReportsScreen> {
  Future<LedgerReport>? report;
  int? year;
  int? month;
  int? lastMonth;

  @override
  void initState() {
    super.initState();
    if (widget.active) load();
  }

  @override
  void didUpdateWidget(ReportsScreen oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (widget.active &&
        (!oldWidget.active ||
            widget.ledgerRevision != oldWidget.ledgerRevision))
      load();
  }

  void load() => report = widget.api.loadReport(year: year, month: month);

  void selectPeriod(int selectedYear, int? selectedMonth) {
    setState(() {
      year = selectedYear;
      month = selectedMonth;
      lastMonth = month ?? lastMonth;
      load();
    });
  }

  void movePeriod(LedgerReport data, int step) {
    final selectedMonth = data.month;
    if (selectedMonth == null) {
      selectPeriod(data.year + step, null);
    } else {
      final next = DateTime(data.year, selectedMonth + step);
      selectPeriod(next.year, next.month);
    }
  }

  @override
  Widget build(BuildContext context) => FutureBuilder<LedgerReport>(
    future: report,
    builder: (context, snapshot) {
      if (snapshot.connectionState != ConnectionState.done) {
        return Center(
          child: CircularProgressIndicator(
            semanticsLabel: tr('Loading report'),
          ),
        );
      }
      if (snapshot.hasError) {
        return Center(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Text(tr('Could not load the report.')),
              TextButton(
                onPressed: () => setState(load),
                child: Text(tr('Retry')),
              ),
            ],
          ),
        );
      }
      final data = snapshot.requireData;
      final isMonthly = data.month != null;
      final dateLabels = MaterialLocalizations.of(context);
      final periodLabel = isMonthly
          ? dateLabels.formatMonthYear(DateTime(data.year, data.month!))
          : dateLabels.formatYear(DateTime(data.year));
      return ListView(
        padding: const EdgeInsets.symmetric(vertical: 24),
        children: [
          Wrap(
            alignment: WrapAlignment.spaceBetween,
            crossAxisAlignment: WrapCrossAlignment.center,
            runSpacing: 8,
            children: [
              Semantics(
                header: true,
                child: Text(
                  tr('Reports'),
                  style: Theme.of(context).textTheme.headlineSmall,
                ),
              ),
              SegmentedButton<bool>(
                showSelectedIcon: false,
                segments: [
                  ButtonSegment(value: true, label: Text(tr('Monthly'))),
                  ButtonSegment(value: false, label: Text(tr('Annual'))),
                ],
                selected: {isMonthly},
                onSelectionChanged: (choice) {
                  if (!choice.single) {
                    lastMonth = data.month;
                    selectPeriod(data.year, null);
                    return;
                  }
                  final remembered =
                      lastMonth ??
                      (data.year == data.currentYear ? data.currentMonth : 1);
                  selectPeriod(
                    data.year,
                    data.year == data.currentYear &&
                            remembered > data.currentMonth
                        ? data.currentMonth
                        : remembered,
                  );
                },
              ),
            ],
          ),
          const SizedBox(height: 16),
          Row(
            children: [
              IconButton(
                tooltip: isJapanese
                    ? (isMonthly ? '前月' : '前年')
                    : 'Previous ${isMonthly ? 'month' : 'year'}',
                onPressed: data.year == 1 && (!isMonthly || data.month == 1)
                    ? null
                    : () => movePeriod(data, -1),
                icon: const Icon(Icons.chevron_left),
              ),
              Expanded(
                child: Column(
                  children: [
                    Semantics(
                      header: true,
                      child: Text(
                        periodLabel,
                        style: Theme.of(context).textTheme.titleLarge,
                      ),
                    ),
                    if (data.inProgress)
                      Text(
                        (isJapanese
                            ? '${dateLabels.formatShortDate(data.through)}時点'
                            : 'In progress · through ${dateLabels.formatShortDate(data.through)}'),
                      ),
                  ],
                ),
              ),
              IconButton(
                tooltip: isJapanese
                    ? (isMonthly ? '翌月' : '翌年')
                    : 'Next ${isMonthly ? 'month' : 'year'}',
                onPressed: data.atCurrentPeriod
                    ? null
                    : () => movePeriod(data, 1),
                icon: const Icon(Icons.chevron_right),
              ),
            ],
          ),
          const SizedBox(height: 16),
          SummaryFigures(data: data),
          ExpenseAverages(
            api: widget.api,
            key: ValueKey(widget.ledgerRevision),
          ),
          if (data.inferredOpenings || data.undatedCount > 0) ...[
            const SizedBox(height: 16),
            if (data.inferredOpenings)
              Text(
                tr('Some opening balances were inferred from earlier records.'),
              ),
            if (data.undatedCount > 0)
              Text(
                (isJapanese
                    ? '日付が不明な${data.undatedCount}件は期間別の集計から除外しています。'
                    : '${data.undatedCount} ledger entries have unreadable dates and are excluded from dated totals.'),
              ),
          ],
          if (!isMonthly) ...[
            const SizedBox(height: 24),
            Text(tr('By month'), style: Theme.of(context).textTheme.titleLarge),
            const SizedBox(height: 8),
            for (final row in data.months)
              Card.outlined(
                margin: const EdgeInsets.only(bottom: 8),
                child: ListTile(
                  title: Text(
                    dateLabels.formatMonthYear(DateTime(data.year, row.month)),
                  ),
                  subtitle: Text(
                    '${tr("In")} ${yen(row.totals.inflow)}  ·  ${tr("Out")} ${yen(row.totals.outflow)}'
                    '\n${tr("Adjustments")} ${yen(row.totals.adjustments)}'
                    '\n${tr("Account status changes")} ${yen(row.totals.statusChange)}',
                  ),
                  trailing: Text(
                    yen(row.totals.net),
                    style: const TextStyle(fontWeight: FontWeight.w700),
                  ),
                ),
              ),
          ],
        ],
      );
    },
  );
}

class SummaryFigures extends StatelessWidget {
  const SummaryFigures({super.key, required this.data});

  final LedgerReport data;

  @override
  Widget build(BuildContext context) => LayoutBuilder(
    builder: (context, constraints) {
      const gap = 12.0;
      final count = constraints.maxWidth >= 720
          ? 3
          : (constraints.maxWidth >= 280 ? 2 : 1);
      final width = (constraints.maxWidth - gap * (count - 1)) / count;
      final figures = {
        tr('Opening balance'): data.openingBalance,
        tr('Closing balance'): data.closingBalance,
        tr('Net cash flow'): data.totals.net,
        tr('In'): data.totals.inflow,
        tr('Out'): data.totals.outflow,
        tr('New account balances'): data.totals.opened,
        tr('Adjustments'): data.totals.adjustments,
        tr('Account status changes'): data.totals.statusChange,
      };
      return Wrap(
        spacing: gap,
        runSpacing: gap,
        children: [
          for (final figure in figures.entries)
            SizedBox(
              width: width,
              child: Card.outlined(
                margin: EdgeInsets.zero,
                child: Padding(
                  padding: const EdgeInsets.all(16),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(figure.key),
                      const SizedBox(height: 6),
                      Text(
                        yen(figure.value),
                        style: Theme.of(context).textTheme.titleLarge,
                      ),
                    ],
                  ),
                ),
              ),
            ),
        ],
      );
    },
  );
}

class ExpenseAverages extends StatefulWidget {
  const ExpenseAverages({super.key, required this.api});
  final LedgerApi api;
  @override
  State<ExpenseAverages> createState() => _AverageState();
}

class _AverageState extends State<ExpenseAverages> {
  String period = '3';
  late Future<Map<String, dynamic>> values = load();
  Future<Map<String, dynamic>> load() =>
      widget.api.readData('reports/averages?period=$period');
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Card(
      margin: const EdgeInsets.only(top: 18),
      child: Padding(
        padding: const EdgeInsets.all(18),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Wrap(
              alignment: WrapAlignment.spaceBetween,
              crossAxisAlignment: WrapCrossAlignment.center,
              spacing: 10,
              children: [
                Text(tr('Expense averages'), style: theme.textTheme.titleLarge),
                DropdownButton<String>(
                  value: period,
                  items: [
                    for (final e in {
                      '30d': tr('Last 30 days'),
                      '3': tr('Last 3 months'),
                      '6': tr('Last 6 months'),
                      '12': tr('Last year'),
                      'all': tr('All history'),
                    }.entries)
                      DropdownMenuItem(value: e.key, child: Text(e.value)),
                  ],
                  onChanged: (v) => setState(() {
                    period = v!;
                    values = load();
                  }),
                ),
              ],
            ),
            FutureBuilder<Map<String, dynamic>>(
              future: values,
              builder: (context, s) {
                if (s.hasError)
                  return TextButton(
                    onPressed: () => setState(() => values = load()),
                    child: Text(tr('Could not load averages. Retry')),
                  );
                if (s.connectionState != ConnectionState.done)
                  return const LinearProgressIndicator();
                final d = s.requireData;
                if (d['days'] == 0)
                  return Text(tr('No recorded expenses yet.'));
                return Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    Text(
                      (isJapanese
                          ? "${d['start']}〜${d['through']}（支出のない日も含む）"
                          : "Out only · ${d['start']} to ${d['through']} · Includes zero-spend days"),
                      style: theme.textTheme.bodySmall,
                    ),
                    const SizedBox(height: 14),
                    Wrap(
                      spacing: 36,
                      runSpacing: 14,
                      children: [
                        for (final e in {
                          'daily': tr('Daily'),
                          'weekly': tr('Weekly'),
                          'monthly': tr('Monthly (30 days)'),
                        }.entries)
                          Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Text(e.value),
                              Text(
                                yen(d[e.key]),
                                style: theme.textTheme.titleLarge,
                              ),
                            ],
                          ),
                      ],
                    ),
                  ],
                );
              },
            ),
          ],
        ),
      ),
    );
  }
}
