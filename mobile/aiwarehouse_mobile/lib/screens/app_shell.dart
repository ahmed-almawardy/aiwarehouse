import 'package:flutter/material.dart';

import '../core/app_strings.dart';
import '../services/app_state.dart';
import '../widgets/app_modals.dart';
import 'chat_screen.dart';
import 'dashboard_screen.dart';
import 'merchants_screen.dart';
import 'products_screen.dart';
import 'settings_screen.dart';

class AppShell extends StatefulWidget {
  const AppShell({super.key, required this.app});
  final AppState app;

  @override
  State<AppShell> createState() => _AppShellState();
}

class _AppShellState extends State<AppShell> {
  int _index = 0;

  List<_Destination> _destinations(BuildContext context) {
    final s = context.strings;
    final items = <_Destination>[
      _Destination(Icons.chat_bubble_outline_rounded, Icons.chat_bubble_rounded, s.t('chat')),
      _Destination(Icons.inventory_2_outlined, Icons.inventory_2_rounded, s.t('products')),
    ];
    if (widget.app.user?.canViewMetrics == true) {
      items.add(_Destination(Icons.space_dashboard_outlined, Icons.space_dashboard_rounded, s.t('dashboard')));
    }
    if (widget.app.user?.canStockProducts == true) {
      items.add(_Destination(Icons.storefront_outlined, Icons.storefront_rounded, s.t('merchants')));
    }
    items.add(_Destination(Icons.tune_rounded, Icons.tune_rounded, s.t('settings')));
    return items;
  }

  @override
  Widget build(BuildContext context) {
    final destinations = _destinations(context);
    final pages = <Widget>[
      ChatScreen(app: widget.app),
      ProductsScreen(app: widget.app),
      if (widget.app.user?.canViewMetrics == true) DashboardScreen(app: widget.app),
      if (widget.app.user?.canStockProducts == true) MerchantsScreen(app: widget.app),
      SettingsScreen(app: widget.app),
    ];
    if (_index >= pages.length) _index = pages.length - 1;

    return Scaffold(
      appBar: AppBar(
        title: Row(
          children: [
            Container(
              height: 34,
              width: 34,
              decoration: BoxDecoration(color: Theme.of(context).colorScheme.primary, borderRadius: BorderRadius.circular(11)),
              child: Icon(Icons.inventory_2_rounded, color: Theme.of(context).colorScheme.onPrimary, size: 19),
            ),
            const SizedBox(width: 10),
            Text('AI Warehouse', style: Theme.of(context).textTheme.titleLarge?.copyWith(fontWeight: FontWeight.w800)),
          ],
        ),
        actions: [
          _NotificationButton(app: widget.app),
          const SizedBox(width: 8),
        ],
      ),
      body: IndexedStack(index: _index, children: pages),
      bottomNavigationBar: NavigationBar(
        selectedIndex: _index,
        onDestinationSelected: (value) => setState(() => _index = value),
        destinations: [
          for (final item in destinations)
            NavigationDestination(icon: Icon(item.icon), selectedIcon: Icon(item.selectedIcon), label: item.label),
        ],
      ),
    );
  }
}

class _Destination {
  const _Destination(this.icon, this.selectedIcon, this.label);
  final IconData icon;
  final IconData selectedIcon;
  final String label;
}

class _NotificationButton extends StatelessWidget {
  const _NotificationButton({required this.app});
  final AppState app;

  @override
  Widget build(BuildContext context) {
    return IconButton(
      tooltip: context.strings.t('notifications'),
      onPressed: () => showAppSheet<void>(
        context: context,
        isScrollControlled: true,
        showDragHandle: true,
        builder: (_) => _NotificationSheet(app: app),
      ),
      icon: Badge(
        isLabelVisible: app.unreadCount > 0,
        label: Text(app.unreadCount > 99 ? '99+' : '${app.unreadCount}'),
        child: const Icon(Icons.notifications_none_rounded),
      ),
    );
  }
}

class _NotificationSheet extends StatefulWidget {
  const _NotificationSheet({required this.app});
  final AppState app;

  @override
  State<_NotificationSheet> createState() => _NotificationSheetState();
}

class _NotificationSheetState extends State<_NotificationSheet> {
  bool _loading = false;
  String? _error;

  Future<void> _refresh() async {
    setState(() { _loading = true; _error = null; });
    try {
      await widget.app.refreshNotifications();
    } catch (error) {
      _error = error.toString();
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final s = context.strings;
    final notifications = widget.app.notifications;
    return SafeArea(
      child: SizedBox(
        height: MediaQuery.sizeOf(context).height * .72,
        child: Column(
          children: [
            Padding(
              padding: const EdgeInsetsDirectional.fromSTEB(20, 4, 14, 12),
              child: Row(
                children: [
                  Expanded(child: Text(s.t('notifications'), style: Theme.of(context).textTheme.titleLarge?.copyWith(fontWeight: FontWeight.w800))),
                  TextButton(onPressed: widget.app.unreadCount == 0 ? null : widget.app.markAllNotificationsRead, child: Text(s.t('markAllRead'))),
                  IconButton(onPressed: _refresh, icon: const Icon(Icons.refresh_rounded)),
                ],
              ),
            ),
            if (_loading) const LinearProgressIndicator(),
            if (_error != null) Padding(padding: const EdgeInsets.all(12), child: Text(_error!, style: TextStyle(color: Theme.of(context).colorScheme.error))),
            Expanded(
              child: notifications.isEmpty
                  ? Center(child: Text(s.t('noNotifications'), style: TextStyle(color: Theme.of(context).hintColor)))
                  : ListView.separated(
                      padding: const EdgeInsets.symmetric(horizontal: 16),
                      itemCount: notifications.length,
                      separatorBuilder: (_, __) => const SizedBox(height: 8),
                      itemBuilder: (context, index) {
                        final item = notifications[index];
                        final unread = item.readAt == null;
                        return Card(
                          child: ListTile(
                            leading: CircleAvatar(
                              backgroundColor: Theme.of(context).colorScheme.primaryContainer,
                              child: Icon(_notificationIcon(item.eventType), color: Theme.of(context).colorScheme.primary),
                            ),
                            title: Text(item.title, style: const TextStyle(fontWeight: FontWeight.w700)),
                            subtitle: Text(item.message),
                            trailing: unread ? Icon(Icons.circle, size: 9, color: Theme.of(context).colorScheme.primary) : null,
                            onTap: unread ? () async { await widget.app.markNotificationRead(item.id); if (mounted) setState(() {}); } : null,
                          ),
                        );
                      },
                    ),
            ),
          ],
        ),
      ),
    );
  }

  IconData _notificationIcon(String type) {
    if (type.contains('out_of_stock')) return Icons.remove_shopping_cart_outlined;
    if (type.contains('created')) return Icons.add_box_outlined;
    return Icons.inventory_2_outlined;
  }
}
