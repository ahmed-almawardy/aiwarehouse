import 'package:aiwarehouse_mobile/models/catalog_models.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  group('CatalogUser role capabilities', () {
    test('Admin and Dev can manage catalog and view metrics', () {
      final admin = CatalogUser.fromJson({'id': '1', 'email': 'admin@example.com', 'role': 'admin'});
      final dev = CatalogUser.fromJson({'id': '2', 'email': 'dev@example.com', 'role': 'dev'});
      expect(admin.canManageProducts, isTrue);
      expect(admin.canDeleteProducts, isTrue);
      expect(admin.canStockProducts, isTrue);
      expect(admin.canViewMetrics, isTrue);
      expect(dev.canManageProducts, isTrue);
      expect(dev.canStockProducts, isTrue);
      expect(dev.canUseDevVoice, isTrue);
    });

    test('Moderator can edit product metadata but cannot stock/delete; Normal is read-only', () {
      final moderator = CatalogUser.fromJson({'id': 'moderator', 'email': 'moderator@example.com', 'role': 'moderator'});
      expect(moderator.canManageProducts, isTrue);
      expect(moderator.canStockProducts, isFalse);
      expect(moderator.canDeleteProducts, isFalse);
      expect(moderator.canViewMetrics, isTrue);
      expect(moderator.canUseDevVoice, isFalse);

      final normal = CatalogUser.fromJson({'id': 'normal', 'email': 'normal@example.com', 'role': 'normal'});
      expect(normal.canManageProducts, isFalse);
      expect(normal.canStockProducts, isFalse);
      expect(normal.canDeleteProducts, isFalse);
      expect(normal.canViewMetrics, isFalse);
      expect(normal.canUseDevVoice, isFalse);
    });
  });


  test('CatalogProduct parses its color attributes from the API', () {
    final product = CatalogProduct.fromJson({
      'id': 'product-color', 'name': 'Lamp', 'price': '35.00', 'quantity': 4,
      'color_name': 'Matte Black', 'color_hex': '#171717',
    });
    expect(product.colorName, 'Matte Black');
    expect(product.colorHex, '#171717');
  });

  test('Merchant and per-merchant product balance models parse API records', () {
    final merchant = CatalogMerchant.fromJson({
      'id': 'merchant-1', 'name': 'Amazon Egypt', 'slug': 'amazon-egypt',
      'merchant_type': 'marketplace', 'is_active': true, 'is_system': false,
    });
    expect(merchant.name, 'Amazon Egypt');
    expect(merchant.isActive, isTrue);
    final balance = ProductMerchantBalance.fromJson({
      'merchant_id': 'merchant-1', 'merchant_name': 'Amazon Egypt',
      'merchant_type': 'marketplace', 'merchant_active': true, 'quantity': 17,
      'product_prop_id': 'batch-2', 'price': '550.00', 'currency': 'EGP',
      'color_name': 'White', 'color_hex': '#FFFFFF',
      'batch_created_at': '2026-11-15T08:00:00Z',
    });
    expect(balance.quantity, 17);
    expect(balance.merchantName, 'Amazon Egypt');
    expect(balance.productPropId, 'batch-2');
    expect(balance.price, '550.00');
    expect(balance.colorName, 'White');
  });

  test('one barcode-level product parses multiple price quantity color currency batches', () {
    final product = CatalogProduct.fromJson({
      'id': 'samsung-tv',
      'name': 'Samsung TV',
      'barcode': '1234567890123',
      'price': '666.00',
      'currency': 'EGP',
      'quantity': 8,
      'inventory_value_by_currency': [
        {'currency': 'EGP', 'amount': '4750.00'},
        {'currency': 'USD', 'amount': '666.00'},
      ],
      'product_props': [
        {'id': 'batch-1', 'price': '850.00', 'quantity': 3, 'color_name': 'White', 'color_hex': '#FFFFFF', 'currency': 'EGP', 'batch_total_value': '2550.00', 'created_at': '2026-11-14T08:00:00Z'},
        {'id': 'batch-2', 'price': '550.00', 'quantity': 4, 'color_name': 'White', 'color_hex': '#FFFFFF', 'currency': 'EGP', 'batch_total_value': '2200.00', 'created_at': '2026-11-15T08:00:00Z'},
        {'id': 'batch-3', 'price': '666.00', 'quantity': 1, 'color_name': 'Black', 'color_hex': '#000000', 'currency': 'USD', 'batch_total_value': '666.00', 'created_at': '2026-11-16T08:00:00Z'},
      ],
    });

    expect(product.barcode, '1234567890123');
    expect(product.productProps, hasLength(3));
    expect(product.productProps.map((batch) => batch.id), ['batch-1', 'batch-2', 'batch-3']);
    expect(product.productProps.map((batch) => batch.price), ['850.00', '550.00', '666.00']);
    expect(product.productProps.map((batch) => batch.colorName), ['White', 'White', 'Black']);
    expect(product.productProps.map((batch) => batch.currency), ['EGP', 'EGP', 'USD']);
    expect(product.productProps.map((batch) => batch.quantity), [3, 4, 1]);
    expect(product.productProps.map((batch) => batch.batchTotalValue), ['2550.00', '2200.00', '666.00']);
    expect(product.inventoryValueByCurrency.map((entry) => '${entry.amount} ${entry.currency}'), ['4750.00 EGP', '666.00 USD']);
    expect(product.quantity, 8);
  });

  test('DashboardMetrics parses current inventory value grouped by currency', () {
    final metrics = DashboardMetrics.fromJson({
      'products': {'total': 3, 'new_last_30_days': 1, 'in_stock': 2, 'sold_out': 1},
      'users': {'total': 4, 'admins': 1, 'developers': 1, 'moderators': 1, 'normal': 1},
      'inventory_value_by_currency': [
        {'currency': 'EGP', 'amount': '5416.00'},
        {'currency': 'USD', 'amount': '666.00'},
      ],
    });
    expect(metrics.inventoryValueByCurrency.map((row) => '${row.amount} ${row.currency}'), ['5416.00 EGP', '666.00 USD']);
  });

  test('DashboardMetrics parses inventory values grouped by currency', () {
    final metrics = DashboardMetrics.fromJson({
      'products': {'total': 3, 'new_last_30_days': 1, 'in_stock': 2, 'sold_out': 1},
      'users': {'total': 4, 'admins': 1, 'developers': 1, 'moderators': 1, 'normal': 1},
      'inventory_value_by_currency': [
        {'currency': 'EGP', 'amount': '5416.00'},
        {'currency': 'USD', 'amount': '666.00'},
      ],
    });
    expect(metrics.inventoryValueByCurrency.map((row) => '${row.amount} ${row.currency}'), ['5416.00 EGP', '666.00 USD']);
  });

  test('CatalogProduct reads the original image before generated variants', () {
    final product = CatalogProduct.fromJson({
      'id': 'product-1',
      'name': 'Sample product',
      'price': '25.00',
      'quantity': 3,
      'images': [
        {'id': 'variant', 'url': '/media/variant.jpg', 'variant': 'studio', 'image_type': 'generated'},
        {'id': 'original', 'url': '/media/original.jpg', 'variant': 'original', 'image_type': 'original'},
      ],
    });
    expect(product.originalImage, '/media/original.jpg');
    expect(product.isInStock, isTrue);
  });



  test('Product page parses server has_more for correct normal-user pagination', () {
    final page = CatalogProductPage(
      items: [
        CatalogProduct.fromJson({'id': 'p-1', 'name': 'First', 'price': '1', 'quantity': 1}),
      ],
      hasMore: true,
    );
    expect(page.items, hasLength(1));
    expect(page.hasMore, isTrue);
  });

  test('ChatLine retains mode and barcode for resend actions', () {
    final line = ChatLine.fromJson({
      'id': 'message-1',
      'role': 'user',
      'content': 'Find barcode 123456',
      'mode': 'barcode',
      'barcode': '123456',
      'attachment_name': 'label.png',
    });
    expect(line.mode, 'barcode');
    expect(line.barcode, '123456');
    expect(line.attachmentName, 'label.png');
  });

  test('Dashboard metrics correctly parse API number values', () {
    final metrics = DashboardMetrics.fromJson({
      'products': {'total': 20, 'new_last_30_days': 5, 'in_stock': 17, 'sold_out': 3},
      'users': {'total': 8, 'admins': 1, 'developers': 2, 'moderators': 1, 'normal': 4},
    });
    expect(metrics.totalProducts, 20);
    expect(metrics.inStock, 17);
    expect(metrics.soldOut, 3);
    expect(metrics.totalUsers, 8);
  });
}
