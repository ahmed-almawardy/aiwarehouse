import 'package:fl_chart/fl_chart.dart';
import 'package:flutter/material.dart';

import '../core/app_strings.dart';
import '../core/app_theme.dart';
import '../models/catalog_models.dart';
import '../services/app_state.dart';

class DashboardScreen extends StatefulWidget {
  const DashboardScreen({super.key, required this.app});
  final AppState app;
  @override
  State<DashboardScreen> createState() => _DashboardScreenState();
}

class _DashboardScreenState extends State<DashboardScreen> {
  DashboardMetrics? _metrics;
  bool _loading = true;
  String? _error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    setState(() { _loading = true; _error = null; });
    try {
      final metrics = await widget.app.api.dashboard();
      if (mounted) setState(() => _metrics = metrics);
    } catch (error) {
      if (mounted) setState(() => _error = error.toString());
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final s = context.strings;
    final palette = AppPalette.forTheme(widget.app.theme);
    final metrics = _metrics;
    return RefreshIndicator(
      onRefresh: _load,
      child: ListView(
        physics: const AlwaysScrollableScrollPhysics(),
        padding: const EdgeInsets.fromLTRB(16, 8, 16, 24),
        children: [
          Row(children: [
            Expanded(child: Text(s.t('dashboard'), style: Theme.of(context).textTheme.headlineMedium?.copyWith(fontWeight: FontWeight.w800))),
            IconButton(onPressed: _load, icon: const Icon(Icons.refresh_rounded)),
          ]),
          const SizedBox(height: 6),
          Text(s.t('catalogOverview'), style: TextStyle(color: palette.muted)),
          const SizedBox(height: 18),
          if (_loading) const LinearProgressIndicator(),
          if (_error != null) ...[
            Text(_error!, style: TextStyle(color: palette.danger)),
            OutlinedButton(onPressed: _load, child: Text(s.t('retry'))),
          ],
          if (metrics != null) ...[
            GridView.count(
              crossAxisCount: 2,
              shrinkWrap: true,
              physics: const NeverScrollableScrollPhysics(),
              mainAxisSpacing: 10,
              crossAxisSpacing: 10,
              childAspectRatio: 1.52,
              children: [
                _MetricCard(title: s.t('totalProducts'), value: metrics.totalProducts, icon: Icons.inventory_2_rounded, color: palette.primary),
                _MetricCard(title: s.t('newProducts'), value: metrics.newProducts, icon: Icons.fiber_new_rounded, color: const Color(0xFF8B6DE9)),
                _MetricCard(title: s.t('inStock'), value: metrics.inStock, icon: Icons.check_circle_rounded, color: palette.success),
                _MetricCard(title: s.t('soldOut'), value: metrics.soldOut, icon: Icons.remove_shopping_cart_rounded, color: palette.danger),
              ],
            ),
            const SizedBox(height: 16),
            Card(
              child: Padding(
                padding: const EdgeInsets.all(16),
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text(s.t('inventoryDistribution'), style: Theme.of(context).textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w800)),
                  const SizedBox(height: 18),
                  SizedBox(
                    height: 180,
                    child: BarChart(
                      BarChartData(
                        maxY: _maxY(metrics).toDouble(),
                        barGroups: [
                          _bar(0, metrics.inStock, palette.success),
                          _bar(1, metrics.soldOut, palette.danger),
                          _bar(2, metrics.newProducts, palette.primary),
                        ],
                        borderData: FlBorderData(show: false),
                        gridData: const FlGridData(show: false),
                        titlesData: FlTitlesData(
                          topTitles: const AxisTitles(sideTitles: SideTitles(showTitles: false)),
                          rightTitles: const AxisTitles(sideTitles: SideTitles(showTitles: false)),
                          leftTitles: const AxisTitles(sideTitles: SideTitles(showTitles: false)),
                          bottomTitles: AxisTitles(sideTitles: SideTitles(
                            showTitles: true,
                            getTitlesWidget: (value, meta) {
                              final labels = [s.t('inStock'), s.t('soldOut'), s.t('newProducts')];
                              final index = value.toInt();
                              if (index < 0 || index >= labels.length) return const SizedBox.shrink();
                              return Padding(padding: const EdgeInsets.only(top: 8), child: Text(labels[index], style: TextStyle(color: palette.muted, fontSize: 10)));
                            },
                          )),
                        ),
                        barTouchData: BarTouchData(enabled: false),
                      ),
                    ),
                  ),
                ]),
              ),
            ),
            if (metrics.inventoryValueByCurrency.isNotEmpty) ...[
              const SizedBox(height: 14),
              Card(
                child: Padding(
                  padding: const EdgeInsets.all(16),
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Text(s.t('inventoryValueTitle'), style: Theme.of(context).textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w800)),
                    const SizedBox(height: 4),
                    Text(s.t('inventoryCurrencyNote'), style: TextStyle(color: palette.muted, fontSize: 11)),
                    const SizedBox(height: 10),
                    for (final total in metrics.inventoryValueByCurrency)
                      Padding(
                        padding: const EdgeInsets.symmetric(vertical: 5),
                        child: Row(children: [
                          Expanded(child: Text(total.currency, style: TextStyle(color: palette.muted, fontWeight: FontWeight.w700))),
                          Text('${total.amount} ${total.currency}', style: TextStyle(color: palette.success, fontWeight: FontWeight.w900, fontSize: 15)),
                        ]),
                      ),
                  ]),
                ),
              ),
            ],
            const SizedBox(height: 14),
            Card(
              child: Padding(
                padding: const EdgeInsets.all(16),
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text(s.t('users'), style: Theme.of(context).textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w800)),
                  const SizedBox(height: 12),
                  _UserRow(label: s.t('admins'), count: metrics.admins, color: palette.primary),
                  _UserRow(label: s.t('developers'), count: metrics.developers, color: const Color(0xFF8B6DE9)),
                  _UserRow(label: s.t('moderators'), count: metrics.moderators, color: const Color(0xFFDB8C32)),
                  _UserRow(label: s.t('normalUsers'), count: metrics.normalUsers, color: palette.success),
                  const Divider(height: 22),
                  Row(mainAxisAlignment: MainAxisAlignment.spaceBetween, children: [Text(s.t('total'), style: TextStyle(color: palette.muted)), Text('${metrics.totalUsers}', style: const TextStyle(fontWeight: FontWeight.w800))]),
                ]),
              ),
            ),
          ],
          if (metrics == null && !_loading && _error == null) Center(child: Text(s.t('noProducts'))),
        ],
      ),
    );
  }

  int _maxY(DashboardMetrics metrics) {
    final max = [metrics.inStock, metrics.soldOut, metrics.newProducts].reduce((a, b) => a > b ? a : b);
    return max < 5 ? 5 : (max * 1.2).ceil();
  }

  BarChartGroupData _bar(int x, int count, Color color) => BarChartGroupData(x: x, barRods: [BarChartRodData(toY: count.toDouble(), color: color, width: 34, borderRadius: const BorderRadius.vertical(top: Radius.circular(8))) ]);
}

class _MetricCard extends StatelessWidget {
  const _MetricCard({required this.title, required this.value, required this.icon, required this.color});
  final String title;
  final int value;
  final IconData icon;
  final Color color;
  @override
  Widget build(BuildContext context) => Card(
        child: Padding(
          padding: const EdgeInsets.all(13),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisAlignment: MainAxisAlignment.spaceBetween, children: [
            Row(children: [Container(padding: const EdgeInsets.all(8), decoration: BoxDecoration(color: color.withValues(alpha: .12), borderRadius: BorderRadius.circular(11)), child: Icon(icon, color: color, size: 18)), const Spacer(), Icon(Icons.trending_up_rounded, color: Theme.of(context).hintColor, size: 17)]),
            Text('$value', style: Theme.of(context).textTheme.headlineSmall?.copyWith(fontWeight: FontWeight.w800)),
            Text(title, maxLines: 2, overflow: TextOverflow.ellipsis, style: TextStyle(color: Theme.of(context).hintColor, fontSize: 11)),
          ]),
        ),
      );
}

class _UserRow extends StatelessWidget {
  const _UserRow({required this.label, required this.count, required this.color});
  final String label;
  final int count;
  final Color color;
  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.symmetric(vertical: 7),
        child: Row(children: [Container(width: 8, height: 8, decoration: BoxDecoration(color: color, shape: BoxShape.circle)), const SizedBox(width: 10), Expanded(child: Text(label)), Text('$count', style: const TextStyle(fontWeight: FontWeight.w800))]),
      );
}
