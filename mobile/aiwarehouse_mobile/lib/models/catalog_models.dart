class CatalogUser {
  const CatalogUser({required this.id, required this.email, required this.role});

  final String id;
  final String email;
  final String role;

  bool get canManageProducts => role == 'admin' || role == 'dev' || role == 'moderator';
  bool get canStockProducts => role == 'admin' || role == 'dev';
  bool get canDeleteProducts => role == 'admin' || role == 'dev';
  bool get canViewMetrics => role == 'admin' || role == 'dev' || role == 'moderator';
  bool get canUseDevVoice => role == 'dev';

  factory CatalogUser.fromJson(Map<String, dynamic> json) => CatalogUser(
        id: '${json['id'] ?? ''}',
        email: '${json['email'] ?? ''}',
        role: '${json['role'] ?? 'normal'}'.toLowerCase(),
      );
}

class ProductImageRef {
  const ProductImageRef({required this.id, required this.url, required this.variant, required this.imageType});
  final String id;
  final String url;
  final String variant;
  final String imageType;

  factory ProductImageRef.fromJson(Map<String, dynamic> json) => ProductImageRef(
        id: '${json['id'] ?? ''}',
        url: '${json['url'] ?? ''}',
        variant: '${json['variant'] ?? ''}',
        imageType: '${json['image_type'] ?? ''}',
      );
}

class CatalogProduct {
  const CatalogProduct({
    required this.id,
    required this.name,
    required this.price,
    required this.quantity,
    required this.currency,
    this.brand,
    this.sku,
    this.description,
    this.colorName,
    this.colorHex,
    this.status = 'active',
    this.barcode,
    this.images = const [],
    this.productProps = const [],
    this.inventoryValueByCurrency = const [],
    this.createdAt,
    this.updatedAt,
    this.scorePercent,
  });

  final String id;
  final String name;
  final String price;
  final int quantity;
  final String currency;
  final String? brand;
  final String? sku;
  final String? description;
  final String? colorName;
  final String? colorHex;
  final String status;
  final String? barcode;
  final List<ProductImageRef> images;
  final List<ProductPropBatch> productProps;
  final List<InventoryCurrencyTotal> inventoryValueByCurrency;
  final DateTime? createdAt;
  final DateTime? updatedAt;
  final double? scorePercent;

  bool get isInStock => quantity > 0;
  String? get originalImage {
    for (final image in images) {
      if (image.imageType == 'original') return image.url;
    }
    return images.isEmpty ? null : images.first.url;
  }

  factory CatalogProduct.fromJson(Map<String, dynamic> json) {
    final rawImages = json['images'];
    final images = rawImages is List
        ? rawImages.whereType<Map>().map((item) => ProductImageRef.fromJson(Map<String, dynamic>.from(item))).toList()
        : <ProductImageRef>[];
    final rawProps = json['product_props'];
    final productProps = rawProps is List
        ? rawProps.whereType<Map>().map((item) => ProductPropBatch.fromJson(Map<String, dynamic>.from(item))).toList()
        : <ProductPropBatch>[];
    return CatalogProduct(
      id: '${json['id'] ?? json['product_id'] ?? ''}',
      name: '${json['name'] ?? 'Unnamed product'}',
      price: '${json['price'] ?? '0.00'}',
      quantity: _asInt(json['quantity']),
      currency: '${json['currency'] ?? 'EGP'}',
      brand: _asNullableString(json['brand']),
      sku: _asNullableString(json['sku']),
      description: _asNullableString(json['description']),
      colorName: _asNullableString(json['color_name']),
      colorHex: _asNullableString(json['color_hex']),
      status: '${json['status'] ?? 'active'}',
      barcode: _asNullableString(json['barcode']),
      images: images,
      productProps: productProps,
      inventoryValueByCurrency: (json['inventory_value_by_currency'] as List? ?? const [])
          .whereType<Map>()
          .map((row) => InventoryCurrencyTotal.fromJson(Map<String, dynamic>.from(row)))
          .toList(),
      createdAt: _asDate(json['created_at']),
      updatedAt: _asDate(json['updated_at']),
      scorePercent: _asDouble(json['score_percent']),
    );
  }

  static int _asInt(dynamic value) => value is int ? value : int.tryParse('$value') ?? 0;
  static double? _asDouble(dynamic value) => value == null ? null : double.tryParse('$value');
  static String? _asNullableString(dynamic value) => value == null ? null : '$value';
  static DateTime? _asDate(dynamic value) => value == null ? null : DateTime.tryParse('$value');
}


class ProductPropMerchantStock {
  const ProductPropMerchantStock({required this.merchantId, required this.merchantName, required this.quantity});
  final String merchantId;
  final String merchantName;
  final int quantity;

  factory ProductPropMerchantStock.fromJson(Map<String, dynamic> json) => ProductPropMerchantStock(
        merchantId: '${json['merchant_id'] ?? ''}',
        merchantName: '${json['merchant_name'] ?? ''}',
        quantity: json['quantity'] is int ? json['quantity'] as int : int.tryParse('${json['quantity']}') ?? 0,
      );
}

class ProductPropBatch {
  const ProductPropBatch({
    required this.id,
    required this.price,
    required this.quantity,
    required this.colorName,
    required this.colorHex,
    required this.currency,
    this.batchTotalValue,
    this.createdAt,
    this.merchantStocks = const [],
  });

  final String id;
  final String price;
  final int quantity;
  final String colorName;
  final String colorHex;
  final String currency;
  final String? batchTotalValue;
  final DateTime? createdAt;
  final List<ProductPropMerchantStock> merchantStocks;

  factory ProductPropBatch.fromJson(Map<String, dynamic> json) {
    final rawStocks = json['merchant_stocks'];
    return ProductPropBatch(
      id: '${json['id'] ?? ''}',
      price: '${json['price'] ?? '0.00'}',
      quantity: json['quantity'] is int ? json['quantity'] as int : int.tryParse('${json['quantity']}') ?? 0,
      colorName: '${json['color_name'] ?? ''}',
      colorHex: '${json['color_hex'] ?? '#808080'}',
      currency: '${json['currency'] ?? 'EGP'}',
      batchTotalValue: json['batch_total_value']?.toString(),
      createdAt: json['created_at'] == null ? null : DateTime.tryParse('${json['created_at']}'),
      merchantStocks: rawStocks is List
          ? rawStocks.whereType<Map>().map((row) => ProductPropMerchantStock.fromJson(Map<String, dynamic>.from(row))).toList()
          : const [],
    );
  }
}


class CatalogMerchant {
  const CatalogMerchant({
    required this.id,
    required this.name,
    required this.slug,
    required this.type,
    required this.isActive,
    this.isSystem = false,
    this.contactName,
    this.contactEmail,
    this.contactPhone,
    this.notes,
  });

  final String id;
  final String name;
  final String slug;
  final String type;
  final bool isActive;
  final bool isSystem;
  final String? contactName;
  final String? contactEmail;
  final String? contactPhone;
  final String? notes;

  factory CatalogMerchant.fromJson(Map<String, dynamic> json) => CatalogMerchant(
        id: '${json['id'] ?? ''}',
        name: '${json['name'] ?? ''}',
        slug: '${json['slug'] ?? ''}',
        type: '${json['merchant_type'] ?? 'dealer'}',
        isActive: json['is_active'] == true,
        isSystem: json['is_system'] == true,
        contactName: json['contact_name']?.toString(),
        contactEmail: json['contact_email']?.toString(),
        contactPhone: json['contact_phone']?.toString(),
        notes: json['notes']?.toString(),
      );
}

class ProductMerchantBalance {
  const ProductMerchantBalance({
    required this.merchantId,
    required this.merchantName,
    required this.quantity,
    this.merchantType = 'dealer',
    this.isActive = true,
    this.productPropId,
    this.price,
    this.currency,
    this.colorName,
    this.colorHex,
    this.batchCreatedAt,
  });

  final String merchantId;
  final String merchantName;
  final int quantity;
  final String merchantType;
  final String? productPropId;
  final String? price;
  final String? currency;
  final String? colorName;
  final String? colorHex;
  final DateTime? batchCreatedAt;
  final bool isActive;

  factory ProductMerchantBalance.fromJson(Map<String, dynamic> json) => ProductMerchantBalance(
        merchantId: '${json['merchant_id'] ?? ''}',
        merchantName: '${json['merchant_name'] ?? ''}',
        quantity: json['quantity'] is int ? json['quantity'] as int : int.tryParse('${json['quantity']}') ?? 0,
        merchantType: '${json['merchant_type'] ?? 'dealer'}',
        isActive: json['merchant_active'] == true,
        productPropId: json['product_prop_id']?.toString(),
        price: json['price']?.toString(),
        currency: json['currency']?.toString(),
        colorName: json['color_name']?.toString(),
        colorHex: json['color_hex']?.toString(),
        batchCreatedAt: json['batch_created_at'] == null ? null : DateTime.tryParse('${json['batch_created_at']}'),
      );
}

class CatalogProductPage {
  const CatalogProductPage({required this.items, required this.hasMore});
  final List<CatalogProduct> items;
  final bool hasMore;
}

class InventoryCurrencyTotal {
  const InventoryCurrencyTotal({required this.currency, required this.amount});
  final String currency;
  final String amount;

  factory InventoryCurrencyTotal.fromJson(Map<String, dynamic> json) => InventoryCurrencyTotal(
        currency: '${json['currency'] ?? 'EGP'}',
        amount: '${json['amount'] ?? '0.00'}',
      );
}

class DashboardMetrics {
  const DashboardMetrics({required this.totalProducts, required this.newProducts, required this.inStock, required this.soldOut, required this.totalUsers, required this.admins, required this.developers, required this.moderators, required this.normalUsers, this.inventoryValueByCurrency = const []});

  final int totalProducts;
  final int newProducts;
  final int inStock;
  final int soldOut;
  final int totalUsers;
  final int admins;
  final int developers;
  final int moderators;
  final int normalUsers;
  final List<InventoryCurrencyTotal> inventoryValueByCurrency;

  factory DashboardMetrics.fromJson(Map<String, dynamic> json) {
    // Counts are per variant ('variants'); older servers sent them as 'products'.
    final products = Map<String, dynamic>.from((json['variants'] ?? json['products']) as Map? ?? {});
    final users = Map<String, dynamic>.from(json['users'] as Map? ?? {});
    int n(dynamic value) => value is int ? value : int.tryParse('$value') ?? 0;
    return DashboardMetrics(
      totalProducts: n(products['total']),
      newProducts: n(products['new_last_30_days']),
      inStock: n(products['in_stock']),
      soldOut: n(products['sold_out']),
      totalUsers: n(users['total']),
      admins: n(users['admins']),
      developers: n(users['developers']),
      moderators: n(users['moderators']),
      normalUsers: n(users['normal']),
      inventoryValueByCurrency: (json['inventory_value_by_currency'] as List? ?? const [])
          .whereType<Map>()
          .map((row) => InventoryCurrencyTotal.fromJson(Map<String, dynamic>.from(row)))
          .toList(),
    );
  }
}

class ChatLine {
  const ChatLine({required this.id, required this.role, required this.content, this.createdAt, this.mode, this.barcode, this.attachmentName, this.response});
  final String id;
  final String role;
  final String content;
  final DateTime? createdAt;
  final String? mode;
  final String? barcode;
  final String? attachmentName;
  final Map<String, dynamic>? response;

  factory ChatLine.fromJson(Map<String, dynamic> json) => ChatLine(
        id: '${json['id'] ?? ''}',
        role: '${json['role'] ?? 'assistant'}',
        content: '${json['content'] ?? ''}',
        createdAt: json['created_at'] == null ? null : DateTime.tryParse('${json['created_at']}'),
        mode: json['mode']?.toString(),
        barcode: json['barcode']?.toString(),
        attachmentName: json['attachment_name']?.toString(),
        response: json['response'] is Map ? Map<String, dynamic>.from(json['response'] as Map) : null,
      );
}

class CatalogNotification {
  const CatalogNotification({required this.id, required this.title, required this.message, required this.eventType, this.createdAt, this.readAt});
  final String id;
  final String title;
  final String message;
  final String eventType;
  final DateTime? createdAt;
  final DateTime? readAt;

  factory CatalogNotification.fromJson(Map<String, dynamic> json) => CatalogNotification(
        id: '${json['id'] ?? ''}',
        title: '${json['title'] ?? ''}',
        message: '${json['message'] ?? ''}',
        eventType: '${json['event_type'] ?? ''}',
        createdAt: json['created_at'] == null ? null : DateTime.tryParse('${json['created_at']}'),
        readAt: json['read_at'] == null ? null : DateTime.tryParse('${json['read_at']}'),
      );
}
