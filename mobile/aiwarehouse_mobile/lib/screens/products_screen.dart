import 'package:flutter/material.dart';
import 'package:image_picker/image_picker.dart';
import 'package:mobile_scanner/mobile_scanner.dart';

import '../core/app_strings.dart';
import '../core/app_theme.dart';
import '../models/catalog_models.dart';
import '../services/app_state.dart';
import '../widgets/app_modals.dart';

class ProductsScreen extends StatefulWidget {
  const ProductsScreen({super.key, required this.app});
  final AppState app;

  @override
  State<ProductsScreen> createState() => _ProductsScreenState();
}

class _ProductsScreenState extends State<ProductsScreen> {
  final _search = TextEditingController();
  final _imagePicker = ImagePicker();
  List<CatalogProduct> _products = [];
  bool _loading = true;
  String? _error;
  String? _stockFilter;
  int _offset = 0;
  bool _hasMore = false;

  @override
  void initState() {
    super.initState();
    _load(reset: true);
  }

  @override
  void dispose() {
    _search.dispose();
    super.dispose();
  }

  Future<void> _load({bool reset = false}) async {
    if (reset) _offset = 0;
    setState(() { _loading = true; _error = null; });
    try {
      final page = await widget.app.api.listProducts(
        search: _search.text,
        stockStatus: _stockFilter,
        offset: _offset,
        limit: 25,
      );
      if (!mounted) return;
      setState(() {
        _products = reset ? page.items : [..._products, ...page.items];
        _hasMore = page.hasMore;
        _offset = _products.length;
      });
    } catch (error) {
      if (mounted) setState(() => _error = error.toString());
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _scanBarcode() async {
    final barcode = await Navigator.of(context).push<String>(MaterialPageRoute(builder: (_) => const BarcodeScannerScreen()));
    if (barcode == null || !mounted) return;
    try {
      final product = await widget.app.api.productByBarcode(barcode);
      if (mounted) _showProduct(product);
    } catch (error) {
      if (mounted) _showMessage(error.toString());
    }
  }

  Future<void> _searchPhoto() async {
    final image = await _imagePicker.pickImage(source: ImageSource.gallery, imageQuality: 92);
    if (image == null || !mounted) return;
    setState(() { _loading = true; _error = null; });
    try {
      final result = await widget.app.api.searchByImage(image);
      final matches = result['products'] as List? ?? [];
      if (!mounted) return;
      if (result['type'] == 'image_match' && matches.isNotEmpty && matches.first is Map) {
        _showProduct(CatalogProduct.fromJson(Map<String, dynamic>.from(matches.first as Map)));
      } else {
        _showMessage(context.strings.t('notFound'));
      }
    } catch (error) {
      if (mounted) _showMessage(error.toString());
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _createProduct() async {
    final created = await showAppSheet<bool>(
      context: context,
      isScrollControlled: true,
      showDragHandle: true,
      builder: (_) => ProductEditorSheet(app: widget.app),
    );
    if (!mounted || created != true) return;
    await _load(reset: true);
  }

  Future<void> _editProduct(CatalogProduct product) async {
    final changed = await showAppSheet<bool>(
      context: context,
      isScrollControlled: true,
      showDragHandle: true,
      builder: (_) => ProductEditorSheet(app: widget.app, product: product),
    );
    if (!mounted || changed != true) return;
    await _load(reset: true);
  }

  Future<void> _deleteProduct(CatalogProduct product) async {
    final confirm = await showAppDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: Text(context.strings.t('deleteProduct')),
        content: Text(context.strings.t('confirmDelete')),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context, false), child: Text(context.strings.t('cancel'))),
          FilledButton.tonal(onPressed: () => Navigator.pop(context, true), child: Text(context.strings.t('delete'))),
        ],
      ),
    );
    if (!mounted || confirm != true) return;
    try {
      await widget.app.api.deleteProduct(product.id);
      if (mounted) _showMessage(context.strings.t('productDeleted'));
      await _load(reset: true);
    } catch (error) {
      if (mounted) _showMessage(error.toString());
    }
  }

  void _showProduct(CatalogProduct product) {
    showAppSheet<void>(
      context: context,
      isScrollControlled: true,
      showDragHandle: true,
      builder: (_) => ProductDetailsSheet(app: widget.app, product: product),
    );
  }

  void _showMessage(String message) {
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(message)));
  }

  @override
  Widget build(BuildContext context) {
    final s = context.strings;
    final isManager = widget.app.user?.canManageProducts == true;
    return RefreshIndicator(
      onRefresh: () => _load(reset: true),
      child: CustomScrollView(
        physics: const AlwaysScrollableScrollPhysics(),
        slivers: [
          SliverToBoxAdapter(
            child: Padding(
              padding: const EdgeInsets.fromLTRB(16, 8, 16, 12),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(s.t('products'), style: Theme.of(context).textTheme.headlineMedium?.copyWith(fontWeight: FontWeight.w800)),
                  const SizedBox(height: 14),
                  TextField(
                    controller: _search,
                    onSubmitted: (_) => _load(reset: true),
                    decoration: InputDecoration(
                      hintText: s.t('searchProducts'),
                      prefixIcon: const Icon(Icons.search_rounded),
                      suffixIcon: IconButton(onPressed: () => _load(reset: true), icon: const Icon(Icons.arrow_forward_rounded)),
                    ),
                  ),
                  const SizedBox(height: 10),
                  SingleChildScrollView(
                    scrollDirection: Axis.horizontal,
                    child: Row(
                      children: [
                        _FilterChip(label: s.t('all'), selected: _stockFilter == null, onTap: () { setState(() => _stockFilter = null); _load(reset: true); }),
                        const SizedBox(width: 8),
                        _FilterChip(label: s.t('inStock'), selected: _stockFilter == 'in_stock', onTap: () { setState(() => _stockFilter = 'in_stock'); _load(reset: true); }),
                        const SizedBox(width: 8),
                        _FilterChip(label: s.t('soldOut'), selected: _stockFilter == 'sold_out', onTap: () { setState(() => _stockFilter = 'sold_out'); _load(reset: true); }),
                      ],
                    ),
                  ),
                  const SizedBox(height: 12),
                  Wrap(
                    spacing: 8,
                    runSpacing: 8,
                    children: [
                      OutlinedButton.icon(onPressed: _scanBarcode, icon: const Icon(Icons.qr_code_scanner_rounded), label: Text(s.t('scanBarcode'))),
                      OutlinedButton.icon(onPressed: _searchPhoto, icon: const Icon(Icons.image_search_rounded), label: Text(s.t('searchPhoto'))),
                      if (isManager) FilledButton.icon(onPressed: _createProduct, icon: const Icon(Icons.add_rounded), label: Text(s.t('createProduct'))),
                    ],
                  ),
                  if (!isManager) ...[
                    const SizedBox(height: 10),
                    Text(s.t('readOnly'), style: TextStyle(color: Theme.of(context).hintColor, fontSize: 12)),
                  ],
                ],
              ),
            ),
          ),
          if (_error != null)
            SliverToBoxAdapter(child: Padding(padding: const EdgeInsets.all(16), child: Text(_error!, style: TextStyle(color: Theme.of(context).colorScheme.error)))),
          if (_products.isEmpty && !_loading)
            SliverFillRemaining(hasScrollBody: false, child: Center(child: Text(s.t('noProducts'))))
          else
            SliverPadding(
              padding: const EdgeInsets.fromLTRB(16, 0, 16, 20),
              sliver: SliverList.separated(
                itemCount: _products.length,
                separatorBuilder: (_, __) => const SizedBox(height: 10),
                itemBuilder: (context, index) {
                  final product = _products[index];
                  return ProductCard(
                    app: widget.app,
                    product: product,
                    onTap: () => _showProduct(product),
                    onEdit: isManager ? () => _editProduct(product) : null,
                    onDelete: widget.app.user?.canDeleteProducts == true ? () => _deleteProduct(product) : null,
                  );
                },
              ),
            ),
          if (_loading)
            const SliverToBoxAdapter(child: Padding(padding: EdgeInsets.all(24), child: Center(child: CircularProgressIndicator()))),
          if (_hasMore && !_loading)
            SliverToBoxAdapter(child: Padding(padding: const EdgeInsets.all(16), child: Center(child: OutlinedButton(onPressed: () => _load(), child: Text(s.t('loadMore')))))),
        ],
      ),
    );
  }
}

class _FilterChip extends StatelessWidget {
  const _FilterChip({required this.label, required this.selected, required this.onTap});
  final String label;
  final bool selected;
  final VoidCallback onTap;
  @override
  Widget build(BuildContext context) => ChoiceChip(label: Text(label), selected: selected, onSelected: (_) => onTap());
}

class ProductCard extends StatelessWidget {
  const ProductCard({super.key, required this.app, required this.product, required this.onTap, this.onEdit, this.onDelete});
  final AppState app;
  final CatalogProduct product;
  final VoidCallback onTap;
  final VoidCallback? onEdit;
  final VoidCallback? onDelete;

  @override
  Widget build(BuildContext context) {
    final palette = AppPalette.forTheme(app.theme);
    final imageUrl = product.originalImage;
    return Card(
      child: InkWell(
        borderRadius: BorderRadius.circular(18),
        onTap: onTap,
        child: Padding(
          padding: const EdgeInsets.all(12),
          child: Row(
            children: [
              ClipRRect(
                borderRadius: BorderRadius.circular(13),
                child: Container(
                  height: 84,
                  width: 84,
                  color: palette.surfaceAlt,
                  child: imageUrl == null
                      ? Icon(Icons.image_outlined, color: palette.muted, size: 30)
                      : Image.network(app.api.resolveUrl(imageUrl), fit: BoxFit.cover, errorBuilder: (_, __, ___) => Icon(Icons.broken_image_outlined, color: palette.muted)),
                ),
              ),
              const SizedBox(width: 12),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(product.name, maxLines: 2, overflow: TextOverflow.ellipsis, style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 15)),
                    if (product.colorName != null && product.colorName!.isNotEmpty) ...[
                      const SizedBox(height: 4),
                      Row(children: [
                        Container(width: 11, height: 11, decoration: BoxDecoration(color: _colorFromHex(product.colorHex), shape: BoxShape.circle, border: Border.all(color: Theme.of(context).dividerColor))),
                        const SizedBox(width: 6),
                        Text(product.colorName!, style: TextStyle(color: palette.muted, fontSize: 10)),
                      ]),
                    ],
                    if (product.brand != null || product.sku != null) ...[
                      const SizedBox(height: 3),
                      Text([product.brand, product.sku].whereType<String>().join(' · '), maxLines: 1, overflow: TextOverflow.ellipsis, style: TextStyle(color: palette.muted, fontSize: 11)),
                    ],
                    const SizedBox(height: 8),
                    Text('${product.price} ${product.currency}', style: TextStyle(color: palette.primary, fontWeight: FontWeight.w800)),
                    const SizedBox(height: 4),
                    Row(
                      children: [
                        Icon(product.isInStock ? Icons.check_circle_rounded : Icons.remove_circle_rounded, size: 13, color: product.isInStock ? palette.success : palette.danger),
                        const SizedBox(width: 4),
                        Text(product.isInStock ? '${context.strings.t('inStock')} · ${product.quantity}' : context.strings.t('soldOut'), style: TextStyle(color: product.isInStock ? palette.success : palette.danger, fontSize: 11, fontWeight: FontWeight.w600)),
                      ],
                    ),
                  ],
                ),
              ),
              if (onEdit != null || onDelete != null)
                PopupMenuButton<String>(
                  onSelected: (value) => value == 'edit' ? onEdit?.call() : onDelete?.call(),
                  itemBuilder: (_) => [
                    if (onEdit != null) PopupMenuItem(value: 'edit', child: Text(context.strings.t('editProduct'))),
                    if (onDelete != null) PopupMenuItem(value: 'delete', child: Text(context.strings.t('deleteProduct'))),
                  ],
                ),
            ],
          ),
        ),
      ),
    );
  }
}

Color _colorFromHex(String? value) {
  final hex = (value ?? '').trim().replaceFirst(RegExp(r'^#'), '');
  final rgb = hex.length == 6 ? int.tryParse(hex, radix: 16) : null;
  return Color(0xff000000 | (rgb ?? 0x808080));
}

class _DetailLine extends StatelessWidget {
  const _DetailLine({required this.label, required this.value});

  final String label;
  final String value;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 5),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Expanded(child: Text(label, style: Theme.of(context).textTheme.labelLarge)),
          const SizedBox(width: 12),
          Expanded(flex: 2, child: Text(value, textAlign: TextAlign.end)),
        ],
      ),
    );
  }
}

class ProductDetailsSheet extends StatefulWidget {
  const ProductDetailsSheet({super.key, required this.app, required this.product});
  final AppState app;
  final CatalogProduct product;

  @override
  State<ProductDetailsSheet> createState() => _ProductDetailsSheetState();
}

class _ProductDetailsSheetState extends State<ProductDetailsSheet> {
  List<ProductMerchantBalance> _balances = [];
  List<CatalogMerchant> _merchants = [];
  bool _loadingInventory = true;
  bool _receivingStock = false;
  String? _error;

  @override
  void initState() {
    super.initState();
    _loadInventory();
    if (widget.app.user?.canStockProducts == true) _loadMerchants();
  }

  Future<void> _loadInventory() async {
    setState(() { _loadingInventory = true; _error = null; });
    try {
      final rows = await widget.app.api.productInventory(widget.product.id);
      if (mounted) setState(() => _balances = rows);
    } catch (error) {
      if (mounted) setState(() => _error = error.toString());
    } finally {
      if (mounted) setState(() => _loadingInventory = false);
    }
  }

  Future<void> _loadMerchants() async {
    try {
      final rows = await widget.app.api.getMerchants();
      if (mounted) setState(() => _merchants = rows.where((item) => item.isActive).toList());
    } catch (_) {
      // Read-only product details remain usable if merchant management is unavailable.
    }
  }

  Future<void> _receiveStock() async {
    if (_receivingStock) return;
    setState(() => _receivingStock = true);
    try {
      if (_merchants.isEmpty) await _loadMerchants();
      if (!mounted || _merchants.isEmpty) {
        if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(context.strings.t('merchantLoadFailed'))));
        return;
      }
      final result = await showAppSheet<bool>(
        context: context,
        isScrollControlled: true,
        showDragHandle: true,
        builder: (_) => MerchantStockReceiveSheet(app: widget.app, product: widget.product, merchants: _merchants),
      );
      if (result == true && mounted) await _loadInventory();
    } finally {
      if (mounted) setState(() => _receivingStock = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final images = widget.product.images;
    final product = widget.product;
    final strings = context.strings;
    final totalMerchantStock = _balances.fold<int>(0, (sum, item) => sum + item.quantity);
    return SafeArea(
      child: Padding(
        padding: const EdgeInsets.fromLTRB(18, 6, 18, 22),
        child: SingleChildScrollView(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(product.name, style: Theme.of(context).textTheme.headlineSmall?.copyWith(fontWeight: FontWeight.w800)),
              const SizedBox(height: 8),
              Text('${product.price} ${product.currency}', style: Theme.of(context).textTheme.titleLarge?.copyWith(color: Theme.of(context).colorScheme.primary, fontWeight: FontWeight.w800)),
              if (product.colorName != null || product.colorHex != null) ...[
                const SizedBox(height: 9),
                Row(children: [
                  Container(width: 18, height: 18, decoration: BoxDecoration(color: _colorFromHex(product.colorHex), shape: BoxShape.circle, border: Border.all(color: Theme.of(context).dividerColor))),
                  const SizedBox(width: 8),
                  Text('${strings.t('productColor')}: ${product.colorName ?? '—'}  ${product.colorHex ?? ''}', style: Theme.of(context).textTheme.bodyMedium?.copyWith(fontWeight: FontWeight.w700)),
                ]),
              ],
              const SizedBox(height: 12),
              if (images.isNotEmpty)
                SizedBox(
                  height: 190,
                  child: ListView.separated(
                    scrollDirection: Axis.horizontal,
                    itemCount: images.length,
                    separatorBuilder: (_, __) => const SizedBox(width: 10),
                    itemBuilder: (_, index) => ClipRRect(
                      borderRadius: BorderRadius.circular(14),
                      child: Image.network(widget.app.api.resolveUrl(images[index].url), width: 190, fit: BoxFit.cover, errorBuilder: (_, __, ___) => const SizedBox(width: 190, child: Icon(Icons.broken_image_outlined))),
                    ),
                  ),
                ),
              if (images.isNotEmpty || product.barcode != null) ...[
                const SizedBox(height: 10),
                Wrap(spacing: 8, runSpacing: 8, children: [
                  for (final image in images)
                    OutlinedButton.icon(
                      onPressed: () async {
                        try {
                          await widget.app.api.downloadAndShare(
                            '/api/v1/admin/products/${product.id}/images/${image.id}/download',
                            fileName: 'product-${product.id}-${image.variant}.jpg',
                          );
                        } catch (error) {
                          if (context.mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(error.toString())));
                        }
                      },
                      icon: const Icon(Icons.download_outlined, size: 16),
                      label: Text('${strings.t('download')} ${image.variant}', maxLines: 1),
                    ),
                  if (product.barcode != null)
                    OutlinedButton.icon(
                      onPressed: () async {
                        try {
                          await widget.app.api.downloadAndShare(
                            '/api/v1/admin/products/${product.id}/barcode/download',
                            fileName: 'barcode-${product.barcode}.svg',
                          );
                        } catch (error) {
                          if (context.mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(error.toString())));
                        }
                      },
                      icon: const Icon(Icons.qr_code_2_rounded, size: 16),
                      label: Text('${strings.t('download')} ${strings.t('barcode')}'),
                    ),
                ]),
              ],
              const SizedBox(height: 14),
              _DetailLine(label: strings.t('brand'), value: product.brand ?? '—'),
              _DetailLine(label: strings.t('sku'), value: product.sku ?? '—'),
              _DetailLine(label: strings.t('barcode'), value: product.barcode ?? '—'),
              _DetailLine(label: strings.t('quantity'), value: '${_loadingInventory ? product.quantity : totalMerchantStock}'),
              if (product.productProps.isNotEmpty)
                _DetailLine(label: strings.t('productTotalValue'), value: _productInventoryValue(product)),
              _DetailLine(label: strings.t('status'), value: (_loadingInventory ? product.isInStock : totalMerchantStock > 0) ? strings.t('inStock') : strings.t('soldOut')),
              const SizedBox(height: 8),
              Card(
                child: Padding(
                  padding: const EdgeInsets.all(13),
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Row(children: [
                      Expanded(child: Text(strings.t('productBatches'), style: const TextStyle(fontWeight: FontWeight.w800))),
                      if (widget.app.user?.canStockProducts == true)
                        FilledButton.tonalIcon(onPressed: _receivingStock ? null : _receiveStock, icon: const Icon(Icons.add_box_outlined, size: 17), label: Text(strings.t('stockAtMerchant'))),
                    ]),
                    const SizedBox(height: 4),
                    Text(strings.t('productBatchesHint'), style: TextStyle(color: Theme.of(context).hintColor, fontSize: 11)),
                    const SizedBox(height: 10),
                    if (product.productProps.isEmpty) Text(strings.t('noProductBatches'), style: TextStyle(color: Theme.of(context).hintColor, fontSize: 12)),
                    for (final batch in product.productProps)
                      Container(
                        margin: const EdgeInsets.only(bottom: 8),
                        padding: const EdgeInsets.all(10),
                        decoration: BoxDecoration(color: Theme.of(context).colorScheme.surfaceContainerHighest.withValues(alpha: .45), borderRadius: BorderRadius.circular(12)),
                        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                          Row(children: [
                            Container(width: 17, height: 17, decoration: BoxDecoration(color: _colorFromHex(batch.colorHex), shape: BoxShape.circle, border: Border.all(color: Theme.of(context).dividerColor))),
                            const SizedBox(width: 8),
                            Expanded(child: Text('${batch.colorName} · ${batch.price} ${batch.currency}', style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 13))),
                            Text('${batch.quantity} ${strings.t('units')}', style: TextStyle(color: Theme.of(context).colorScheme.primary, fontWeight: FontWeight.w800)),
                          ]),
                          const SizedBox(height: 7),
                          Row(children: [
                            Expanded(child: Text(strings.t('batchTotalValue'), style: TextStyle(color: Theme.of(context).hintColor, fontSize: 11))),
                            Text('${batch.batchTotalValue ?? _calculateBatchTotal(batch)} ${batch.currency}', style: TextStyle(color: Theme.of(context).colorScheme.tertiary, fontWeight: FontWeight.w900, fontSize: 12)),
                          ]),
                          if (batch.merchantStocks.isNotEmpty) ...[
                            const SizedBox(height: 6),
                            Wrap(spacing: 6, runSpacing: 5, children: [
                              for (final allocation in batch.merchantStocks.where((entry) => entry.quantity > 0))
                                Chip(visualDensity: VisualDensity.compact, label: Text('${allocation.merchantName}: ${allocation.quantity}', style: const TextStyle(fontSize: 10))),
                            ]),
                          ],
                        ]),
                      ),
                    const Divider(height: 18),
                    Text(strings.t('merchantInventory'), style: const TextStyle(fontWeight: FontWeight.w800)),
                    const SizedBox(height: 8),
                    if (_loadingInventory) const LinearProgressIndicator(),
                    if (_error != null) Text(_error!, style: TextStyle(color: Theme.of(context).colorScheme.error, fontSize: 12)),
                    if (!_loadingInventory && _balances.isEmpty) Text(strings.t('noMerchantStock'), style: TextStyle(color: Theme.of(context).hintColor, fontSize: 12)),
                    for (final balance in _balances)
                      ListTile(
                        contentPadding: EdgeInsets.zero,
                        dense: true,
                        leading: const Icon(Icons.storefront_outlined),
                        title: Text('${balance.merchantName} · ${balance.colorName ?? ''}', style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 13)),
                        subtitle: Text('${balance.price ?? ''} ${balance.currency ?? ''} · ${balance.merchantType}'),
                        trailing: Text('${balance.quantity}', style: const TextStyle(fontWeight: FontWeight.w800)),
                      ),
                  ]),
                ),
              ),
              _DetailLine(label: strings.t('description'), value: product.description ?? '—'),
              if (product.createdAt != null) _DetailLine(label: strings.t('created'), value: MaterialLocalizations.of(context).formatFullDate(product.createdAt!.toLocal())),
              if (product.updatedAt != null) _DetailLine(label: strings.t('updated'), value: MaterialLocalizations.of(context).formatFullDate(product.updatedAt!.toLocal())),
              if (product.scorePercent != null) _DetailLine(label: strings.t('imageMatch'), value: '${product.scorePercent!.toStringAsFixed(2)}%'),
            ],
          ),
        ),
      ),
    );
  }

  String _calculateBatchTotal(ProductPropBatch batch) {
    final price = double.tryParse(batch.price) ?? 0;
    return (price * batch.quantity).toStringAsFixed(2);
  }

  String _productInventoryValue(CatalogProduct product) {
    if (product.inventoryValueByCurrency.isNotEmpty) {
      return product.inventoryValueByCurrency
          .map((entry) => '${entry.amount} ${entry.currency}')
          .join(' · ');
    }
    final totals = <String, double>{};
    for (final batch in product.productProps) {
      final value = double.tryParse(batch.batchTotalValue ?? _calculateBatchTotal(batch)) ?? 0;
      totals[batch.currency] = (totals[batch.currency] ?? 0) + value;
    }
    return totals.entries.map((entry) => '${entry.value.toStringAsFixed(2)} ${entry.key}').join(' · ');
  }

}

class MerchantStockReceiveSheet extends StatefulWidget {
  const MerchantStockReceiveSheet({super.key, required this.app, required this.product, required this.merchants});
  final AppState app;
  final CatalogProduct product;
  final List<CatalogMerchant> merchants;

  @override
  State<MerchantStockReceiveSheet> createState() => _MerchantStockReceiveSheetState();
}

class _MerchantStockReceiveSheetState extends State<MerchantStockReceiveSheet> {
  final _quantity = TextEditingController();
  final _price = TextEditingController();
  final _colorName = TextEditingController();
  final _colorHex = TextEditingController(text: '#808080');
  final _currency = TextEditingController(text: 'EGP');
  final _note = TextEditingController();
  String? _merchantId;
  String? _productPropId;
  String _mode = 'fifo'; // fifo | selected | new
  bool _saving = false;

  @override
  void initState() {
    super.initState();
    _merchantId = widget.merchants.first.id;
  }

  @override
  void dispose() {
    _quantity.dispose(); _price.dispose(); _colorName.dispose(); _colorHex.dispose(); _currency.dispose(); _note.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    final quantity = int.tryParse(AppStrings.normalizeNumericInput(_quantity.text));
    if (_merchantId == null || quantity == null || quantity < 1) {
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(context.strings.t('stockValidation'))));
      return;
    }
    if (_mode == 'selected' && (_productPropId == null || !widget.product.productProps.any((item) => item.id == _productPropId))) {
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(context.strings.t('selectProductBatch'))));
      return;
    }
    if (_mode == 'new') {
      final price = AppStrings.normalizeNumericInput(_price.text);
      if (price.isEmpty || _colorName.text.trim().isEmpty || !RegExp(r'^#[0-9A-Fa-f]{6}$').hasMatch(_colorHex.text.trim()) || !RegExp(r'^[A-Za-z]{3}$').hasMatch(_currency.text.trim())) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(context.strings.t('batchFieldsRequired'))));
        return;
      }
      final parsedPrice = double.tryParse(price);
      if (parsedPrice == null || !parsedPrice.isFinite || parsedPrice < 0) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(context.strings.t('validPrice'))));
        return;
      }
    }
    setState(() => _saving = true);
    try {
      await widget.app.api.receiveProductStock(
        widget.product.id,
        merchantId: _merchantId!,
        quantity: quantity,
        productPropId: _mode == 'selected' ? _productPropId : null,
        price: _mode == 'new' ? AppStrings.normalizeNumericInput(_price.text) : null,
        colorName: _mode == 'new' ? _colorName.text.trim() : null,
        colorHex: _mode == 'new' ? _colorHex.text.trim().toUpperCase() : null,
        currency: _currency.text.trim().toUpperCase(),
        note: _note.text,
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
    final s = context.strings;
    return SafeArea(child: Padding(
      padding: EdgeInsets.fromLTRB(18, 8, 18, MediaQuery.viewInsetsOf(context).bottom + 20),
      child: SingleChildScrollView(child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Text(s.t('stockAtMerchant'), style: Theme.of(context).textTheme.titleLarge?.copyWith(fontWeight: FontWeight.w800)),
        const SizedBox(height: 8),
        Text(widget.product.name, style: const TextStyle(fontWeight: FontWeight.w700)),
        const SizedBox(height: 14),
        DropdownButtonFormField<String>(
          value: _mode,
          isExpanded: true,
          decoration: InputDecoration(labelText: s.t('stockBatchMode')),
          items: [
            DropdownMenuItem(value: 'fifo', child: Text(s.t('fifoOldestBatch'))),
            DropdownMenuItem(value: 'selected', child: Text(s.t('selectExistingBatch'))),
            DropdownMenuItem(value: 'new', child: Text(s.t('createNewBatch'))),
          ],
          onChanged: _saving ? null : (value) => setState(() { _mode = value ?? 'fifo'; _productPropId = null; }),
        ),
        if (_mode == 'fifo') Padding(padding: const EdgeInsets.only(top: 7), child: Text(s.t('fifoOldestBatchHint'), style: TextStyle(color: Theme.of(context).hintColor, fontSize: 12))),
        if (_mode == 'selected') ...[
          const SizedBox(height: 10),
          DropdownButtonFormField<String>(
            value: _productPropId,
            isExpanded: true,
            decoration: InputDecoration(labelText: s.t('selectProductBatch')),
            items: [for (final batch in widget.product.productProps) DropdownMenuItem(value: batch.id, child: Text('${batch.price} ${batch.currency} · ${batch.colorName} · ${batch.quantity} ${s.t('units')}', overflow: TextOverflow.ellipsis))],
            onChanged: _saving ? null : (value) => setState(() => _productPropId = value),
          ),
        ],
        if (_mode == 'new') ...[
          const SizedBox(height: 10),
          TextField(controller: _price, keyboardType: const TextInputType.numberWithOptions(decimal: true), decoration: InputDecoration(labelText: s.t('batchPrice'))),
          const SizedBox(height: 9),
          TextField(controller: _currency, textCapitalization: TextCapitalization.characters, maxLength: 3, decoration: InputDecoration(labelText: s.t('batchCurrency'))),
          const SizedBox(height: 9),
          TextField(controller: _colorName, decoration: InputDecoration(labelText: s.t('productColor'))),
          const SizedBox(height: 9),
          TextField(controller: _colorHex, textCapitalization: TextCapitalization.characters, maxLength: 7, decoration: InputDecoration(labelText: s.t('colorHex'))),
        ],
        const SizedBox(height: 12),
        DropdownButtonFormField<String>(value: _merchantId, isExpanded: true, decoration: InputDecoration(labelText: s.t('receivingMerchant')), items: [for (final merchant in widget.merchants) DropdownMenuItem(value: merchant.id, child: Text(merchant.name))], onChanged: _saving ? null : (value) => setState(() => _merchantId = value)),
        const SizedBox(height: 12),
        TextField(controller: _quantity, keyboardType: TextInputType.number, decoration: InputDecoration(labelText: s.t('quantityToReceive'))),
        const SizedBox(height: 12),
        TextField(controller: _note, maxLines: 2, decoration: InputDecoration(labelText: s.t('stockNote'))),
        const SizedBox(height: 18),
        FilledButton(onPressed: _saving ? null : _save, child: _saving ? const SizedBox(height: 18, width: 18, child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white)) : Text(s.t('receiveStock'))),
      ])),
    ));
  }
}

class ProductEditorSheet extends StatefulWidget {
  const ProductEditorSheet({super.key, required this.app, this.product});
  final AppState app;
  final CatalogProduct? product;

  @override
  State<ProductEditorSheet> createState() => _ProductEditorSheetState();

}

class _ProductEditorSheetState extends State<ProductEditorSheet> {
  final _formKey = GlobalKey<FormState>();
  late final TextEditingController _name;
  late final TextEditingController _brand;
  late final TextEditingController _sku;
  late final TextEditingController _description;
  late final TextEditingController _price;
  late final TextEditingController _currency;
  late final TextEditingController _quantity;
  late final TextEditingController _colorName;
  late final TextEditingController _colorHex;
  final _picker = ImagePicker();
  XFile? _imageFile;
  CatalogProduct? _pendingCreatedProduct;
  bool _hasPersistedChanges = false;
  bool _saving = false;
  bool _loadingMerchants = false;
  List<CatalogMerchant> _merchants = [];
  String? _merchantId;

  static const _palette = <Color>[
    Color(0xFF171717), Color(0xFFFFFFFF), Color(0xFF808080), Color(0xFFE53935),
    Color(0xFF1E88E5), Color(0xFF43A047), Color(0xFFFFC107), Color(0xFF8E24AA),
    Color(0xFFFF7043), Color(0xFFEC407A), Color(0xFF795548), Color(0xFF263238),
  ];

  @override
  void initState() {
    super.initState();
    final product = widget.product;
    _name = TextEditingController(text: product?.name ?? '');
    _brand = TextEditingController(text: product?.brand ?? '');
    _sku = TextEditingController(text: product?.sku ?? '');
    _description = TextEditingController(text: product?.description ?? '');
    _price = TextEditingController(text: product?.price ?? '');
    _currency = TextEditingController(text: product?.currency ?? 'EGP');
    _quantity = TextEditingController(text: product == null ? '0' : '');
    _quantity.addListener(_onQuantityChanged);
    _colorName = TextEditingController(text: product?.colorName ?? '');
    _colorHex = TextEditingController(text: product?.colorHex ?? '#808080');
    _colorHex.addListener(_onColorChanged);
    if (widget.app.user?.canStockProducts == true) _loadMerchants();
  }

  Future<void> _loadMerchants() async {
    setState(() => _loadingMerchants = true);
    try {
      final merchants = await widget.app.api.getMerchants();
      if (mounted) setState(() {
        _merchants = merchants.where((item) => item.isActive).toList();
        _merchantId ??= _merchants.isEmpty ? null : _merchants.first.id;
      });
    } catch (error) {
      if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(error.toString())));
    } finally {
      if (mounted) setState(() => _loadingMerchants = false);
    }
  }

  void _onQuantityChanged() { if (mounted) setState(() {}); }
  void _onColorChanged() { if (mounted) setState(() {}); }

  @override
  void dispose() {
    _quantity.removeListener(_onQuantityChanged);
    _colorHex.removeListener(_onColorChanged);
    _name.dispose(); _brand.dispose(); _sku.dispose(); _description.dispose(); _price.dispose(); _currency.dispose(); _quantity.dispose(); _colorName.dispose(); _colorHex.dispose();
    super.dispose();
  }

  Future<void> _pickImage() async {
    final image = await _picker.pickImage(source: ImageSource.gallery, imageQuality: 92);
    if (image != null && mounted) setState(() => _imageFile = image);
  }

  String _normalizedHex() {
    var value = _colorHex.text.trim().toUpperCase();
    if (!value.startsWith('#')) value = '#$value';
    return value;
  }

  void _chooseColor(Color color) {
    final hex = '#${color.value.toRadixString(16).substring(2).toUpperCase()}';
    setState(() => _colorHex.text = hex);
  }

  Future<void> _save() async {
    if (!_formKey.currentState!.validate()) return;
    final initialQuantity = widget.product == null ? int.parse(AppStrings.normalizeNumericInput(_quantity.text)) : 0;
    if (widget.product == null && initialQuantity > 0 && widget.app.user?.canStockProducts != true) {
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(context.strings.t('stockAdminDevOnly'))));
      return;
    }
    if (widget.product == null && initialQuantity > 0 && (_merchantId == null || _merchantId!.isEmpty)) {
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(context.strings.t('merchantRequiredForStock'))));
      return;
    }
    setState(() => _saving = true);
    try {
      CatalogProduct saved;
      if (widget.product == null) {
        // Retain the created product ID if a later photo upload fails: retry only the upload.
        saved = _pendingCreatedProduct ?? await widget.app.api.createProduct(
          name: _name.text,
          brand: _brand.text,
          sku: _sku.text,
          description: _description.text,
          colorName: _colorName.text,
          colorHex: _normalizedHex(),
          price: AppStrings.normalizeNumericInput(_price.text),
          currency: _currency.text.trim().toUpperCase(),
          quantity: initialQuantity,
          merchantId: initialQuantity > 0 ? _merchantId : null,
        );
        _pendingCreatedProduct = saved;
        _hasPersistedChanges = true;
      } else {
        saved = await widget.app.api.updateProduct(
          widget.product!.id,
          name: _name.text,
          brand: _brand.text,
          sku: _sku.text,
          description: _description.text,
          price: AppStrings.normalizeNumericInput(_price.text),
          currency: _currency.text.trim().toUpperCase(),
          colorName: _colorName.text.trim().isEmpty ? null : _colorName.text,
          colorHex: _colorName.text.trim().isEmpty ? null : _normalizedHex(),
        );
        _hasPersistedChanges = true;
      }
      if (_imageFile != null) await widget.app.api.uploadProductImage(saved.id, _imageFile!);
      if (mounted) Navigator.pop(context, true);
    } catch (error) {
      if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(error.toString())));
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  String? _requiredText(String? value) => value == null || value.trim().isEmpty ? context.strings.t('required') : null;

  String? _validatePrice(String? value) {
    if (_requiredText(value) != null) return context.strings.t('required');
    final normalized = AppStrings.normalizeNumericInput(value!);
    final parsed = double.tryParse(normalized);
    final validShape = RegExp(r'^\d{1,10}(?:\.\d{1,2})?$').hasMatch(normalized);
    if (!validShape || parsed == null || !parsed.isFinite || parsed < 0 || parsed > 9999999999.99) return context.strings.t('validPrice');
    return null;
  }

  String? _validateQuantity(String? value) {
    if (_requiredText(value) != null) return context.strings.t('required');
    final parsed = int.tryParse(AppStrings.normalizeNumericInput(value!));
    if (parsed == null || parsed < 0 || parsed > 2147483647) return context.strings.t('validQuantity');
    return null;
  }

  String? _validateHex(String? value) => RegExp(r'^#[0-9A-Fa-f]{6}$').hasMatch(_normalizedHex()) ? null : context.strings.t('validColorHex');

  @override
  Widget build(BuildContext context) {
    final s = context.strings;
    final creating = widget.product == null;
    final title = creating ? s.t('createProduct') : s.t('editProduct');
    final currentColor = _colorFromHex(_normalizedHex());
    return SafeArea(
      child: Padding(
        padding: EdgeInsets.fromLTRB(18, 4, 18, MediaQuery.viewInsetsOf(context).bottom + 18),
        child: SingleChildScrollView(
          child: Form(
            key: _formKey,
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Text(title, style: Theme.of(context).textTheme.titleLarge?.copyWith(fontWeight: FontWeight.w800)),
                const SizedBox(height: 16),
                _editorField(_name, s.t('productName'), validator: _requiredText),
                _editorField(_brand, s.t('brand')),
                _editorField(_sku, s.t('sku')),
                _editorField(_description, s.t('description'), maxLines: 3),
                _editorField(_colorName, s.t('productColor'), validator: creating ? _requiredText : null),
                Row(children: [
                  Container(width: 26, height: 26, decoration: BoxDecoration(color: currentColor, shape: BoxShape.circle, border: Border.all(color: Theme.of(context).dividerColor, width: 1.2))),
                  const SizedBox(width: 10),
                  Expanded(child: _editorField(_colorHex, s.t('colorHex'), validator: creating || _colorName.text.trim().isNotEmpty ? _validateHex : null)),
                ]),
                Wrap(spacing: 8, runSpacing: 8, children: [
                  for (final color in _palette)
                    InkWell(onTap: _saving ? null : () => _chooseColor(color), borderRadius: BorderRadius.circular(30), child: Container(width: 28, height: 28, decoration: BoxDecoration(color: color, shape: BoxShape.circle, border: Border.all(color: currentColor.value == color.value ? Theme.of(context).colorScheme.primary : Theme.of(context).dividerColor, width: currentColor.value == color.value ? 3 : 1)))),
                ]),
                const SizedBox(height: 12),
                Row(children: [
                  Expanded(child: _editorField(_price, s.t('price'), keyboardType: const TextInputType.numberWithOptions(decimal: true), validator: _validatePrice)),
                  const SizedBox(width: 10),
                  SizedBox(width: 90, child: _editorField(_currency, s.t('batchCurrency'), validator: (value) => RegExp(r'^[A-Za-z]{3}$').hasMatch((value ?? '').trim()) ? null : s.t('batchFieldsRequired'))),
                ]),
                if (creating) _editorField(_quantity, s.t('initialQuantity'), keyboardType: TextInputType.number, validator: _validateQuantity),
                if (creating && widget.app.user?.canStockProducts == true && int.tryParse(AppStrings.normalizeNumericInput(_quantity.text)) != null && int.parse(AppStrings.normalizeNumericInput(_quantity.text)) > 0) ...[
                  const SizedBox(height: 4),
                  DropdownButtonFormField<String>(
                    value: _merchantId,
                    isExpanded: true,
                    decoration: InputDecoration(labelText: s.t('receivingMerchant')),
                    items: [for (final merchant in _merchants) DropdownMenuItem(value: merchant.id, child: Text(merchant.name, overflow: TextOverflow.ellipsis))],
                    onChanged: _saving ? null : (value) => setState(() => _merchantId = value),
                    validator: (_) => _merchantId == null ? s.t('merchantRequiredForStock') : null,
                  ),
                  if (_loadingMerchants) const LinearProgressIndicator(),
                  if (!_loadingMerchants && _merchants.isEmpty) Text(s.t('merchantLoadFailed'), style: TextStyle(color: Theme.of(context).colorScheme.error, fontSize: 11)),
                ],
                OutlinedButton.icon(onPressed: _pickImage, icon: const Icon(Icons.add_photo_alternate_outlined), label: Text(_imageFile == null ? s.t('attachProductImage') : s.t('imageSelected'))),
                if (!creating) Padding(padding: const EdgeInsets.only(top: 4, bottom: 8), child: Text(s.t('stockSeparateWorkflow'), style: TextStyle(color: Theme.of(context).hintColor, fontSize: 11))),
                const SizedBox(height: 14),
                FilledButton(onPressed: _saving ? null : _save, child: _saving ? const SizedBox(height: 18, width: 18, child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white)) : Text(s.t('save'))),
                const SizedBox(height: 8),
                TextButton(onPressed: _saving ? null : () => Navigator.pop(context, _hasPersistedChanges), child: Text(s.t('cancel'))),
              ],
            ),
          ),
        ),
      ),
    );
  }

  Widget _editorField(TextEditingController controller, String label, {int maxLines = 1, TextInputType? keyboardType, String? Function(String?)? validator}) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 11),
      child: TextFormField(controller: controller, maxLines: maxLines, keyboardType: keyboardType, validator: validator, decoration: InputDecoration(labelText: label)),
    );
  }
}

class BarcodeScannerScreen extends StatefulWidget {
  const BarcodeScannerScreen({super.key});
  @override
  State<BarcodeScannerScreen> createState() => _BarcodeScannerScreenState();
}

class _BarcodeScannerScreenState extends State<BarcodeScannerScreen> {
  bool _handled = false;
  @override
  Widget build(BuildContext context) => Scaffold(
        appBar: AppBar(title: Text(context.strings.t('scanBarcode'))),
        body: Stack(
          children: [
            MobileScanner(
              onDetect: (capture) {
                if (_handled || capture.barcodes.isEmpty) return;
                final value = capture.barcodes.first.rawValue;
                if (value == null || value.trim().isEmpty) return;
                _handled = true;
                Navigator.pop(context, value.trim());
              },
            ),
            Align(
              alignment: Alignment.bottomCenter,
              child: Container(
                margin: const EdgeInsets.all(24),
                padding: const EdgeInsets.all(14),
                decoration: BoxDecoration(color: Colors.black.withValues(alpha: .72), borderRadius: BorderRadius.circular(14)),
                child: Text(context.strings.t('barcodeScanHelp'), style: const TextStyle(color: Colors.white)),
              ),
            ),
          ],
        ),
      );
}
