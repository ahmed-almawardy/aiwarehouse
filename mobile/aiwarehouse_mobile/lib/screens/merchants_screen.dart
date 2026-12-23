import 'package:flutter/material.dart';

import '../core/app_strings.dart';
import '../models/catalog_models.dart';
import '../services/app_state.dart';
import '../widgets/app_modals.dart';

class MerchantsScreen extends StatefulWidget {
  const MerchantsScreen({super.key, required this.app});
  final AppState app;

  @override
  State<MerchantsScreen> createState() => _MerchantsScreenState();
}

class _MerchantsScreenState extends State<MerchantsScreen> {
  List<CatalogMerchant> _merchants = [];
  CatalogMerchant? _selected;
  List<Map<String, dynamic>> _inventory = [];
  bool _loading = true;
  bool _inventoryLoading = false;
  String? _error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    setState(() { _loading = true; _error = null; });
    try {
      final rows = await widget.app.api.getMerchants(includeInactive: true);
      if (!mounted) return;
      setState(() {
        _merchants = rows;
        if (_selected != null) {
          CatalogMerchant? refreshed;
          for (final item in rows) { if (item.id == _selected!.id) { refreshed = item; break; } }
          _selected = refreshed;
        }
      });
      if (_selected != null) await _loadInventory(_selected!);
    } catch (error) {
      if (mounted) setState(() => _error = error.toString());
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _loadInventory(CatalogMerchant merchant) async {
    setState(() { _selected = merchant; _inventoryLoading = true; });
    try {
      final rows = await widget.app.api.merchantInventory(merchant.id);
      if (mounted) setState(() => _inventory = rows);
    } catch (error) {
      if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(error.toString())));
    } finally {
      if (mounted) setState(() => _inventoryLoading = false);
    }
  }

  Future<void> _addMerchant() async {
    final result = await showAppSheet<bool>(
      context: context,
      isScrollControlled: true,
      showDragHandle: true,
      builder: (_) => _MerchantEditorSheet(app: widget.app),
    );
    if (result == true && mounted) {
      await _load();
      if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(context.strings.t('merchantCreated'))));
    }
  }

  Future<void> _toggle(CatalogMerchant merchant) async {
    try {
      final changed = await widget.app.api.updateMerchant(merchant.id, isActive: !merchant.isActive);
      if (!mounted) return;
      setState(() => _merchants = _merchants.map((item) => item.id == changed.id ? changed : item).toList());
      if (_selected?.id == changed.id) setState(() => _selected = changed);
    } catch (error) {
      if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(error.toString())));
    }
  }

  String _typeLabel(String type) {
    final strings = context.strings;
    return switch (type) {
      'marketplace' => strings.t('marketplace'),
      'website' => strings.t('websiteMerchant'),
      'dealer' => strings.t('dealer'),
      _ => strings.t('otherMerchant'),
    };
  }

  @override
  Widget build(BuildContext context) {
    final strings = context.strings;
    if (widget.app.user?.canStockProducts != true) {
      return Center(child: Text(strings.t('permissionDenied')));
    }
    return RefreshIndicator(
      onRefresh: _load,
      child: ListView(
        padding: const EdgeInsets.fromLTRB(16, 10, 16, 24),
        children: [
          Row(children: [
            Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(strings.t('merchants'), style: Theme.of(context).textTheme.headlineMedium?.copyWith(fontWeight: FontWeight.w800)),
              const SizedBox(height: 4),
              Text(strings.t('merchantDirectory'), style: TextStyle(color: Theme.of(context).hintColor, fontSize: 12)),
            ])),
            FilledButton.icon(onPressed: _addMerchant, icon: const Icon(Icons.add_rounded), label: Text(strings.t('addMerchant'))),
          ]),
          const SizedBox(height: 14),
          if (_error != null) Card(child: ListTile(leading: const Icon(Icons.error_outline), title: Text(_error!), trailing: IconButton(onPressed: _load, icon: const Icon(Icons.refresh)))) ,
          if (_loading) const LinearProgressIndicator(),
          if (!_loading && _merchants.isEmpty) Padding(padding: const EdgeInsets.all(28), child: Center(child: Text(strings.t('noMerchants')))),
          for (final merchant in _merchants)
            Card(
              color: _selected?.id == merchant.id ? Theme.of(context).colorScheme.primaryContainer.withOpacity(.55) : null,
              child: ListTile(
                onTap: () => _loadInventory(merchant),
                leading: CircleAvatar(child: const Icon(Icons.storefront_outlined)),
                title: Text(merchant.name, style: const TextStyle(fontWeight: FontWeight.w800)),
                subtitle: Text('${_typeLabel(merchant.type)} · ${merchant.isActive ? strings.t('active') : strings.t('inactive')}'),
                trailing: merchant.isSystem ? const Icon(Icons.lock_outline, size: 18) : PopupMenuButton<String>(
                  onSelected: (_) => _toggle(merchant),
                  itemBuilder: (_) => [PopupMenuItem(value: 'toggle', child: Text(merchant.isActive ? strings.t('deactivate') : strings.t('activate')))],
                ),
              ),
            ),
          const SizedBox(height: 18),
          Text(_selected == null ? strings.t('merchantInventory') : '${strings.t('merchantInventory')} · ${_selected!.name}', style: Theme.of(context).textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w800)),
          const SizedBox(height: 8),
          if (_selected == null) Card(child: Padding(padding: const EdgeInsets.all(20), child: Text(strings.t('chooseMerchantHint')))),
          if (_inventoryLoading) const LinearProgressIndicator(),
          if (_selected != null && !_inventoryLoading && _inventory.isEmpty) Card(child: Padding(padding: const EdgeInsets.all(20), child: Text(strings.t('noStockAtMerchant')))),
          for (final item in _inventory)
            Card(child: ListTile(
              leading: CircleAvatar(backgroundColor: _parseColor(item['color_hex']?.toString()), child: const Icon(Icons.inventory_2_outlined, color: Colors.white, size: 18)),
              title: Text('${item['name'] ?? ''}', style: const TextStyle(fontWeight: FontWeight.w700)),
              subtitle: Text([item['sku'], item['color_name']].where((value) => value != null && '$value'.isNotEmpty).join(' · ')),
              trailing: Column(mainAxisAlignment: MainAxisAlignment.center, crossAxisAlignment: CrossAxisAlignment.end, children: [
                Text('${item['merchant_quantity'] ?? 0}', style: const TextStyle(fontWeight: FontWeight.w900, fontSize: 16)),
                Text(strings.t('units'), style: TextStyle(color: Theme.of(context).hintColor, fontSize: 10)),
              ]),
            )),
        ],
      ),
    );
  }

  Color _parseColor(String? hex) {
    final value = (hex ?? '').replaceFirst('#', '');
    if (!RegExp(r'^[0-9a-fA-F]{6}$').hasMatch(value)) return Theme.of(context).colorScheme.primary;
    return Color(int.parse('FF$value', radix: 16));
  }
}

class _MerchantEditorSheet extends StatefulWidget {
  const _MerchantEditorSheet({required this.app});
  final AppState app;

  @override
  State<_MerchantEditorSheet> createState() => _MerchantEditorSheetState();
}

class _MerchantEditorSheetState extends State<_MerchantEditorSheet> {
  final _formKey = GlobalKey<FormState>();
  final _name = TextEditingController();
  final _contactName = TextEditingController();
  final _email = TextEditingController();
  final _phone = TextEditingController();
  final _notes = TextEditingController();
  String _type = 'marketplace';
  bool _saving = false;

  @override
  void dispose() {
    _name.dispose(); _contactName.dispose(); _email.dispose(); _phone.dispose(); _notes.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    if (!_formKey.currentState!.validate() || _saving) return;
    setState(() => _saving = true);
    try {
      await widget.app.api.createMerchant(
        name: _name.text,
        type: _type,
        contactName: _contactName.text,
        contactEmail: _email.text,
        contactPhone: _phone.text,
        notes: _notes.text,
      );
      if (mounted) Navigator.pop(context, true);
    } catch (error) {
      if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(error.toString())));
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final strings = context.strings;
    return SafeArea(child: Padding(
      padding: EdgeInsets.fromLTRB(18, 8, 18, MediaQuery.viewInsetsOf(context).bottom + 18),
      child: SingleChildScrollView(child: Form(key: _formKey, child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Text(strings.t('addMerchant'), style: Theme.of(context).textTheme.titleLarge?.copyWith(fontWeight: FontWeight.w800)),
        const SizedBox(height: 14),
        TextFormField(controller: _name, decoration: InputDecoration(labelText: strings.t('merchantName')), validator: (value) => value == null || value.trim().length < 2 ? strings.t('required') : null),
        const SizedBox(height: 10),
        DropdownButtonFormField<String>(value: _type, decoration: InputDecoration(labelText: strings.t('merchantType')), items: [
          DropdownMenuItem(value: 'marketplace', child: Text(strings.t('marketplace'))),
          DropdownMenuItem(value: 'website', child: Text(strings.t('websiteMerchant'))),
          DropdownMenuItem(value: 'dealer', child: Text(strings.t('dealer'))),
          DropdownMenuItem(value: 'other', child: Text(strings.t('otherMerchant'))),
        ], onChanged: (value) => setState(() => _type = value ?? 'dealer')),
        const SizedBox(height: 10),
        TextFormField(controller: _contactName, decoration: InputDecoration(labelText: strings.t('contactName'))),
        const SizedBox(height: 10),
        TextFormField(controller: _email, keyboardType: TextInputType.emailAddress, decoration: InputDecoration(labelText: strings.t('contactEmail'))),
        const SizedBox(height: 10),
        TextFormField(controller: _phone, keyboardType: TextInputType.phone, decoration: InputDecoration(labelText: strings.t('contactPhone'))),
        const SizedBox(height: 10),
        TextFormField(controller: _notes, maxLines: 3, decoration: InputDecoration(labelText: strings.t('notes'))),
        const SizedBox(height: 18),
        FilledButton(onPressed: _saving ? null : _save, child: _saving ? const SizedBox(height: 18, width: 18, child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white)) : Text(strings.t('save'))),
      ]))),
    ));
  }
}
