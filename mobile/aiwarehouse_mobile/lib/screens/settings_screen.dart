import 'package:flutter/material.dart';

import '../core/app_strings.dart';
import '../core/app_theme.dart';
import '../services/app_state.dart';

class SettingsScreen extends StatelessWidget {
  const SettingsScreen({super.key, required this.app});
  final AppState app;

  String _themeName(AppStrings s, CatalogTheme mode) => switch (mode) {
        CatalogTheme.aurum => s.t('themeAurum'),
        CatalogTheme.porcelain => s.t('themePorcelain'),
        CatalogTheme.sapphire => s.t('themeSapphire'),
      };

  String _themeDescription(AppStrings s, CatalogTheme mode) => switch (mode) {
        CatalogTheme.aurum => s.t('themeAurumDesc'),
        CatalogTheme.porcelain => s.t('themePorcelainDesc'),
        CatalogTheme.sapphire => s.t('themeSapphireDesc'),
      };

  @override
  Widget build(BuildContext context) {
    final s = context.strings;
    final palette = AppPalette.forTheme(app.theme);
    return ListView(
      padding: const EdgeInsets.fromLTRB(16, 8, 16, 28),
      children: [
        Text(s.t('settings'), style: Theme.of(context).textTheme.headlineMedium?.copyWith(fontWeight: FontWeight.w800)),
        const SizedBox(height: 6),
        Text(s.t('themeCollection'), style: TextStyle(color: palette.muted, fontSize: 12, fontWeight: FontWeight.w600)),
        const SizedBox(height: 18),
        Card(
          child: Padding(
            padding: const EdgeInsets.all(16),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(s.t('language'), style: Theme.of(context).textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w800)),
              const SizedBox(height: 10),
              SegmentedButton<String>(
                segments: [
                  ButtonSegment(value: 'ar', label: Text(s.t('arabic')), icon: const Icon(Icons.translate_rounded)),
                  ButtonSegment(value: 'en', label: Text(s.t('english')), icon: const Icon(Icons.language_rounded)),
                ],
                selected: {app.locale.languageCode},
                onSelectionChanged: (value) => app.setLocale(value.first),
              ),
              const SizedBox(height: 24),
              Row(children: [
                Expanded(child: Text(s.t('theme'), style: Theme.of(context).textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w800))),
                Icon(Icons.auto_awesome_rounded, size: 17, color: palette.primary),
              ]),
              const SizedBox(height: 5),
              Text(s.t('themeSelectionHint'), style: TextStyle(color: palette.muted, fontSize: 11)),
              const SizedBox(height: 13),
              ...CatalogTheme.values.map((mode) {
                final optionPalette = AppPalette.forTheme(mode);
                final selected = app.theme == mode;
                final previewSide = optionPalette.sidebar;
                return Padding(
                  padding: const EdgeInsets.only(bottom: 10),
                  child: InkWell(
                    borderRadius: BorderRadius.circular(16),
                    onTap: () => app.setTheme(mode),
                    child: AnimatedContainer(
                      duration: const Duration(milliseconds: 180),
                      padding: const EdgeInsets.all(11),
                      decoration: BoxDecoration(
                        color: selected ? palette.primarySoft : palette.surfaceAlt,
                        borderRadius: BorderRadius.circular(16),
                        border: Border.all(color: selected ? palette.primary : palette.border, width: selected ? 1.6 : 1),
                      ),
                      child: Row(children: [
                        _ThemePreview(palette: optionPalette),
                        const SizedBox(width: 12),
                        Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                          Text(_themeName(s, mode), style: TextStyle(color: palette.text, fontWeight: FontWeight.w800, fontSize: 13)),
                          const SizedBox(height: 4),
                          Text(_themeDescription(s, mode), style: TextStyle(color: palette.muted, fontSize: 10, height: 1.35)),
                        ])),
                        const SizedBox(width: 8),
                        Icon(selected ? Icons.check_circle_rounded : Icons.circle_outlined,
                          color: selected ? palette.primary : palette.muted, size: 21),
                      ]),
                    ),
                  ),
                );
              }),
            ]),
          ),
        ),
        const SizedBox(height: 12),
        Card(
          child: Column(children: [
            ListTile(
              leading: CircleAvatar(backgroundColor: palette.primarySoft, child: Icon(Icons.person_outline_rounded, color: palette.primary)),
              title: Text(app.user?.email ?? ''),
              subtitle: Text('${s.t('role')}: ${app.user?.role ?? ''}'),
            ),
            const Divider(height: 1),
            SwitchListTile(
              value: app.notificationSound,
              onChanged: app.setNotificationSound,
              secondary: const Icon(Icons.volume_up_outlined),
              title: Text(s.t('notificationSound')),
            ),
            const Divider(height: 1),
            ListTile(
              leading: Icon(Icons.logout_rounded, color: palette.danger),
              title: Text(s.t('logout'), style: TextStyle(color: palette.danger, fontWeight: FontWeight.w700)),
              onTap: () async {
                final confirmed = await showDialog<bool>(context: context, builder: (context) => AlertDialog(
                  title: Text(s.t('logout')),
                  content: Text(s.t('confirmSignOut')),
                  actions: [TextButton(onPressed: () => Navigator.pop(context, false), child: Text(s.t('cancel'))), FilledButton(onPressed: () => Navigator.pop(context, true), child: Text(s.t('logout')))],
                ));
                if (confirmed == true) await app.logout();
              },
            ),
          ]),
        ),
        const SizedBox(height: 18),
        Text('AI Warehouse Mobile 1.0.0', textAlign: TextAlign.center, style: TextStyle(color: palette.muted, fontSize: 11)),
        Text('API: ${app.api.baseUrl}', textAlign: TextAlign.center, style: TextStyle(color: palette.muted, fontSize: 10)),
      ],
    );
  }
}

class _ThemePreview extends StatelessWidget {
  const _ThemePreview({required this.palette});
  final AppPalette palette;

  @override
  Widget build(BuildContext context) {
    return Container(
      width: 88,
      height: 66,
      padding: const EdgeInsets.all(5),
      decoration: BoxDecoration(color: palette.background, borderRadius: BorderRadius.circular(10), border: Border.all(color: palette.border)),
      child: Row(children: [
        Container(width: 19, decoration: BoxDecoration(color: palette.sidebar, borderRadius: BorderRadius.circular(5)),
          child: Column(children: [for (var i = 0; i < 3; i++) Container(height: 3, width: 9, margin: const EdgeInsets.only(top: 7), decoration: BoxDecoration(color: palette.sidebarText.withValues(alpha: .55), borderRadius: BorderRadius.circular(3)))])),
        const SizedBox(width: 4),
        Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Container(height: 7, decoration: BoxDecoration(color: palette.surface, borderRadius: BorderRadius.circular(3))),
          const SizedBox(height: 5),
          Row(children: [for (var i = 0; i < 3; i++) Expanded(child: Container(height: 12, margin: EdgeInsets.only(right: i == 2 ? 0 : 3), decoration: BoxDecoration(color: palette.surfaceAlt, borderRadius: BorderRadius.circular(3))))]),
          const SizedBox(height: 5),
          Expanded(child: Container(width: double.infinity, decoration: BoxDecoration(color: palette.primarySoft, borderRadius: BorderRadius.circular(3)))),
        ])),
      ]),
    );
  }
}
