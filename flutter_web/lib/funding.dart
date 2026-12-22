import 'language.dart';
import 'dart:math';
import 'package:flutter/material.dart';
import 'ledger.dart';

typedef Json = Map<String, dynamic>;

/// The server rolls back each preview. Resubmit only after the user decides.
Future<bool> reviewedSave(
  BuildContext context,
  LedgerApi api,
  String method,
  String path, [
  Json? fields,
]) async {
  final funding = <String, dynamic>{
    if (fields?['chooseSource'] == true) 'choose': true,
  };
  if ((path == 'transactions' || path.endsWith('/purchase')) &&
      method == 'POST') {
    final rng = Random.secure();
    funding['request'] = List.generate(
      16,
      (_) => rng.nextInt(256).toRadixString(16).padLeft(2, '0'),
    ).join();
  }
  final body = <String, dynamic>{...?fields, 'funding': funding}
    ..remove('chooseSource');
  while (context.mounted) {
    try {
      await api.update(method, path, body);
      return true;
    } on FundingReview catch (e) {
      if (!context.mounted) return false;
      final data = e.data;
      final answer = await showDialog<Json>(
        context: context,
        builder: (ctx) {
          if (data.containsKey('alternatives')) return SourceDialog(data);
          if (data.containsKey('choices')) return ReleaseDialog(data);
          return AlertDialog(
            title: Text(tr(data['title'])),
            scrollable: true,
            content: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                for (final line in data['lines'])
                  Padding(
                    padding: const EdgeInsets.symmetric(vertical: 5),
                    child: Text(serverText(line)),
                  ),
              ],
            ),
            actions: [
              TextButton(
                onPressed: () => Navigator.pop(ctx),
                child: Text(tr('Cancel')),
              ),
              FilledButton(
                onPressed: () => Navigator.pop(ctx, <String, dynamic>{
                  'token': data['token'],
                }),
                child: Text(tr('Confirm')),
              ),
            ],
          );
        },
      );
      if (answer == null) return false;
      funding.addAll(answer);
    } on SaveError catch (e) {
      final warning = e.fields['warning'];
      if (warning == null) rethrow;
      if (!context.mounted) return false;
      final ok = await showDialog<bool>(
        context: context,
        builder: (ctx) => AlertDialog(
          title: Text(tr('Later balance adjustment')),
          content: Text(warning),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(ctx),
              child: Text(tr('Cancel')),
            ),
            FilledButton(
              onPressed: () => Navigator.pop(ctx, true),
              child: Text(tr('Save anyway')),
            ),
          ],
        ),
      );
      if (ok != true) return false;
      body['acknowledge'] = 'true';
    }
  }
  return false;
}

class SourceDialog extends StatefulWidget {
  const SourceDialog(this.data, {super.key});
  final Json data;
  @override
  State<SourceDialog> createState() => _SourceState();
}

class _SourceState extends State<SourceDialog> {
  late final Json d = widget.data;
  late final List<Json> accounts = (d['alternatives'] as List).cast<Json>();
  late final Json? existing = d['existing'];
  late String mode =
      existing?['mode'] ??
      (d['choose'] == true && accounts.isNotEmpty ? 'split' : 'single');
  late String? other = accounts
      .where((a) => a['id'] == existing?['other'])
      .firstOrNull?['id'];
  late String share = existing?['share'] ?? d['needed'];
  @override
  Widget build(BuildContext context) {
    final amount = BigInt.tryParse(share);
    final valid =
        mode == 'single' ||
        (other != null &&
            amount != null &&
            amount > BigInt.zero &&
            (mode == 'split'
                ? amount < BigInt.parse(d['amount'])
                : amount <= BigInt.parse(d['amount'])));
    return AlertDialog(
      scrollable: true,
      title: Text(tr('Fund this purchase')),
      content: SizedBox(
        width: 400,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          mainAxisSize: MainAxisSize.min,
          children: [
            Text(
              (isJapanese
                  ? "${accountLabel(d['source'])}・積立を除いた残高 ${yen(d['available'])}"
                  : "${d['source']} · ${yen(d['available'])} available outside goals"),
            ),
            const SizedBox(height: 6),
            Text(
              (isJapanese
                  ? "購入額 ${yen(d['amount'])}・不足額 ${yen(d['needed'])}"
                  : "Purchase ${yen(d['amount'])} · Shortfall ${yen(d['needed'])}"),
            ),
            const SizedBox(height: 18),
            DropdownButtonFormField<String>(
              initialValue: mode,
              isExpanded: true,
              decoration: InputDecoration(labelText: tr('Payment method')),
              items: [
                DropdownMenuItem(
                  value: 'single',
                  child: Text(tr('Use this account')),
                ),
                if (accounts.isNotEmpty) ...[
                  DropdownMenuItem(
                    value: 'split',
                    child: Text(tr('Split payment')),
                  ),
                  DropdownMenuItem(
                    value: 'transfer',
                    child: Text(tr('Transfer first')),
                  ),
                ],
              ],
              onChanged: (v) => setState(() => mode = v!),
            ),
            const SizedBox(height: 12),
            if (mode == 'single')
              Text(tr('Choose which savings to use if needed.'))
            else ...[
              DropdownButtonFormField<String>(
                initialValue: other,
                isExpanded: true,
                decoration: InputDecoration(labelText: tr('Second account')),
                items: [
                  for (final a in accounts)
                    DropdownMenuItem<String>(
                      value: a['id'],
                      child: Text(
                        (isJapanese
                            ? "${accountLabel(a['name'])}・利用可能額 ${yen(a['free'])}"
                            : "${a['name']} · ${yen(a['free'])} free"),
                        overflow: TextOverflow.ellipsis,
                      ),
                    ),
                ],
                onChanged: (v) => setState(() => other = v),
              ),
              const SizedBox(height: 16),
              TextFormField(
                initialValue: share,
                keyboardType: TextInputType.number,
                decoration: InputDecoration(
                  labelText: tr('From second account (¥)'),
                ),
                onChanged: (v) => setState(() => share = v),
              ),
              if (valid)
                Text(
                  (isJapanese
                      ? "${accountLabel(d['source'])}から ${yen((BigInt.parse(d['amount']) - amount!).toString())}"
                      : "From ${d['source']} · ${yen((BigInt.parse(d['amount']) - amount!).toString())}"),
                ),
            ],
          ],
        ),
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.pop(context),
          child: Text(tr('Cancel')),
        ),
        FilledButton(
          onPressed: !valid
              ? null
              : () => Navigator.pop(context, <String, dynamic>{
                  'mode': mode,
                  if (mode != 'single') ...{'other': other, 'share': share},
                }),
          child: Text(tr('Continue')),
        ),
      ],
    );
  }
}

class ReleaseDialog extends StatefulWidget {
  const ReleaseDialog(this.data, {super.key});
  final Json data;
  @override
  State<ReleaseDialog> createState() => _ReleaseState();
}

class _ReleaseState extends State<ReleaseDialog> {
  final releases = <String, String>{};
  String? complete;
  late final List<Json> choices = (widget.data['choices'] as List).cast<Json>();
  BigInt? value(Json l) => BigInt.tryParse(releases[l['id']] ?? '0');
  bool valid(Json a) {
    var sum = BigInt.zero;
    for (final l in a['links']) {
      final n = value(l);
      if (n == null || n.isNegative || n > BigInt.parse(l['amount']))
        return false;
      sum += n;
    }
    return sum == BigInt.parse(a['needed']);
  }

  @override
  Widget build(BuildContext context) {
    final used = <String, String>{};
    for (final a in choices) {
      for (final l in a['links']) {
        if ((value(l) ?? BigInt.zero) > BigInt.zero)
          used[l['goal']] = l['name'];
      }
    }
    return AlertDialog(
      scrollable: true,
      title: Text(tr('Choose savings to use')),
      content: SizedBox(
        width: 390,
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            for (final a in choices) ...[
              Text(
                (isJapanese
                    ? "${accountLabel(a['name'])}・取り崩す金額 ${yen(a['needed'])}"
                    : "${a['name']} · Release exactly ${yen(a['needed'])}"),
                style: Theme.of(context).textTheme.titleMedium,
              ),
              for (final l in a['links'])
                Padding(
                  padding: const EdgeInsets.only(top: 16),
                  child: TextFormField(
                    key: ValueKey(l['id']),
                    keyboardType: TextInputType.number,
                    decoration: InputDecoration(
                      labelText: (isJapanese
                          ? "${l['name']}・積立額 ${yen(l['amount'])}"
                          : "${l['name']} · ${yen(l['amount'])} saved"),
                      hintText: '0',
                    ),
                    onChanged: (v) => setState(() {
                      releases[l['id']] = v.trim().isEmpty ? '0' : v.trim();
                      if (complete == l['goal'] &&
                          (value(l) ?? BigInt.zero) <= BigInt.zero)
                        complete = null;
                    }),
                  ),
                ),
              const SizedBox(height: 10),
            ],
            if (widget.data['purchase'] == true)
              for (final e in used.entries)
                CheckboxListTile(
                  contentPadding: EdgeInsets.zero,
                  value: complete == e.key,
                  title: Text(
                    (isJapanese
                        ? '目標を完了・${e.value}'
                        : 'Complete goal · ${e.value}'),
                  ),
                  onChanged: (v) =>
                      setState(() => complete = v == true ? e.key : null),
                ),
          ],
        ),
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.pop(context),
          child: Text(tr('Cancel')),
        ),
        FilledButton(
          onPressed: choices.every(valid)
              ? () => Navigator.pop(context, <String, dynamic>{
                  'releases': releases,
                  if (complete != null) 'complete': complete,
                })
              : null,
          child: Text(tr('Review')),
        ),
      ],
    );
  }
}
