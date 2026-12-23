import 'dart:io';

import 'package:cross_file/cross_file.dart';
import 'package:dio/dio.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:http_parser/http_parser.dart';
import 'package:path_provider/path_provider.dart';
import 'package:share_plus/share_plus.dart' show ShareParams, SharePlus;
import 'package:web_socket_channel/io.dart';
import 'package:web_socket_channel/web_socket_channel.dart';

import '../models/catalog_models.dart';

class CatalogApiException implements Exception {
  CatalogApiException(this.message, {this.statusCode});
  final String message;
  final int? statusCode;
  @override
  String toString() => message;
}

class CatalogApi {
  CatalogApi({required String baseUrl, FlutterSecureStorage? secureStorage})
      : baseUrl = _normalizeBase(baseUrl),
        storage = secureStorage ?? const FlutterSecureStorage() {
    dio = Dio(BaseOptions(
      baseUrl: this.baseUrl,
      connectTimeout: const Duration(seconds: 20),
      receiveTimeout: const Duration(seconds: 45),
      sendTimeout: const Duration(seconds: 60),
      headers: {'Accept': 'application/json'},
    ));
    dio.interceptors.add(InterceptorsWrapper(
      onRequest: (options, handler) async {
        final cookie = await storage.read(key: _cookieKey);
        if (cookie != null && cookie.isNotEmpty) options.headers['Cookie'] = cookie;
        handler.next(options);
      },
      onResponse: (response, handler) async {
        final values = response.headers['set-cookie'];
        if (values != null) {
          for (final value in values) {
            if (value.startsWith('aiw_session=')) {
              await storage.write(key: _cookieKey, value: value.split(';').first);
              break;
            }
          }
        }
        handler.next(response);
      },
      onError: (error, handler) {
        handler.next(error);
      },
    ));
  }

  static const String _cookieKey = 'aiwarehouse_session_cookie';
  final String baseUrl;
  final FlutterSecureStorage storage;
  late final Dio dio;

  static String _normalizeBase(String value) {
    final normalized = value.trim().replaceAll(RegExp(r'/+$'), '');
    if (normalized.isEmpty) throw ArgumentError('AI Warehouse server URL is required.');
    final uri = Uri.tryParse(normalized);
    if (uri == null || !uri.hasScheme || uri.host.isEmpty || !{'http', 'https'}.contains(uri.scheme)) {
      throw ArgumentError('Server URL must start with http:// or https://');
    }
    if (kReleaseMode && uri.scheme != 'https') {
      throw ArgumentError('Release builds must use an HTTPS AI Warehouse server URL.');
    }
    return normalized;
  }

  String resolveUrl(String path) {
    if (path.startsWith('http://') || path.startsWith('https://')) return path;
    return '$baseUrl${path.startsWith('/') ? '' : '/'}$path';
  }

  Uri websocketUri(String path, {Map<String, String>? queryParameters}) {
    final base = Uri.parse(baseUrl);
    final scheme = base.scheme == 'https' ? 'wss' : 'ws';
    return base.replace(
      scheme: scheme,
      path: '${base.path}${path.startsWith('/') ? path : '/$path'}',
      queryParameters: queryParameters,
    );
  }

  Future<String?> get savedCookie async => storage.read(key: _cookieKey);

  Future<CatalogUser> login(String email, String password) async {
    try {
      await dio.post('/api/v1/auth/login', data: {'email': email.trim(), 'password': password});
      return await currentUser();
    } on DioException catch (error) {
      throw _toException(error);
    }
  }

  Future<CatalogUser> currentUser() async {
    final data = await _requestMap(() => dio.get('/api/v1/auth/me'));
    return CatalogUser.fromJson(data);
  }

  Future<void> logout() async {
    try {
      await dio.post('/api/v1/auth/logout');
    } finally {
      await storage.delete(key: _cookieKey);
    }
  }

  Future<CatalogProductPage> listProducts({String search = '', String? stockStatus, int offset = 0, int limit = 25}) async {
    final data = await _requestMap(() => dio.get('/api/v1/admin/products', queryParameters: {
      if (search.trim().isNotEmpty) 'search': search.trim(),
      if (stockStatus != null) 'stock_status': stockStatus,
      'offset': offset,
      'limit': limit,
    }));
    final rawItems = data['items'];
    final items = rawItems is List
        ? rawItems.whereType<Map>().map((item) => CatalogProduct.fromJson(Map<String, dynamic>.from(item))).toList()
        : <CatalogProduct>[];
    return CatalogProductPage(items: items, hasMore: data['has_more'] == true);
  }

  Future<DashboardMetrics> dashboard() async {
    final data = await _requestMap(() => dio.get('/api/v1/admin/dashboard'));
    return DashboardMetrics.fromJson(data);
  }

  Future<CatalogProduct> productByBarcode(String barcode) async {
    final data = await _requestMap(() => dio.get('/api/v1/products/by-barcode/${Uri.encodeComponent(barcode)}'));
    final product = data['product'];
    if (product is! Map) throw CatalogApiException('The barcode result did not include a product.');
    return CatalogProduct.fromJson(Map<String, dynamic>.from(product));
  }

  Future<Map<String, dynamic>> searchByImage(XFile image) async {
    try {
      final form = FormData.fromMap({'file': await _multipartFromXFile(image)});
      final response = await dio.post('/api/v1/products/search-by-image', data: form);
      return Map<String, dynamic>.from(response.data as Map);
    } on DioException catch (error) {
      throw _toException(error);
    }
  }

  Future<Map<String, dynamic>> scanBarcodeImage(String filePath) async {
    try {
      final form = FormData.fromMap({'file': await MultipartFile.fromFile(filePath)});
      final response = await dio.post('/api/v1/products/scan-barcode', data: form);
      return Map<String, dynamic>.from(response.data as Map);
    } on DioException catch (error) {
      throw _toException(error);
    }
  }

  Future<CatalogProduct> createProduct({
    required String name,
    String? brand,
    String? sku,
    String? description,
    required String colorName,
    required String colorHex,
    required String price,
    required int quantity,
    String currency = 'EGP',
    String? merchantId,
    String? barcode,
  }) async {
    final data = await _requestMap(() => dio.post('/api/v1/products', data: {
      'name': name.trim(),
      'brand': _clean(brand),
      'sku': _clean(sku),
      'description': _clean(description),
      'color_name': colorName.trim(),
      'color_hex': colorHex.toUpperCase(),
      if (merchantId != null && merchantId.isNotEmpty) 'merchant_id': merchantId,
      'price': price,
      'quantity': quantity,
      'currency': currency.toUpperCase(),
      if (barcode != null && barcode.trim().isNotEmpty) 'barcode': barcode.trim(),
    }));
    return CatalogProduct.fromJson(Map<String, dynamic>.from(data['product'] as Map));
  }

  Future<CatalogProduct> updateProduct(String id, {String? name, String? brand, String? sku, String? description, String? price, String? currency, String? colorName, String? colorHex}) async {
    final fields = <String, dynamic>{
      if (name != null) 'name': name.trim(),
      if (brand != null) 'brand': _clean(brand),
      if (sku != null) 'sku': _clean(sku),
      if (description != null) 'description': _clean(description),
      if (price != null) 'price': price,
      if (currency != null) 'currency': currency.toUpperCase(),
      if (colorName != null) 'color_name': colorName.trim(),
      if (colorHex != null) 'color_hex': colorHex.toUpperCase(),
    };
    final data = await _requestMap(() => dio.patch('/api/v1/products/${Uri.encodeComponent(id)}', data: fields));
    return CatalogProduct.fromJson(Map<String, dynamic>.from(data['product'] as Map));
  }

  Future<List<CatalogMerchant>> getMerchants({bool includeInactive = false}) async {
    final data = await _requestMap(() => dio.get('/api/v1/admin/merchants', queryParameters: {'include_inactive': includeInactive}));
    return (data['items'] as List? ?? [])
        .whereType<Map>()
        .map((item) => CatalogMerchant.fromJson(Map<String, dynamic>.from(item)))
        .toList();
  }

  Future<CatalogMerchant> createMerchant({required String name, required String type, String? contactName, String? contactEmail, String? contactPhone, String? notes}) async {
    final data = await _requestMap(() => dio.post('/api/v1/admin/merchants', data: {
      'name': name.trim(),
      'merchant_type': type,
      if (_clean(contactName) != null) 'contact_name': _clean(contactName),
      if (_clean(contactEmail) != null) 'contact_email': _clean(contactEmail),
      if (_clean(contactPhone) != null) 'contact_phone': _clean(contactPhone),
      if (_clean(notes) != null) 'notes': _clean(notes),
    }));
    return CatalogMerchant.fromJson(Map<String, dynamic>.from(data['merchant'] as Map));
  }

  Future<CatalogMerchant> updateMerchant(String id, {bool? isActive}) async {
    final data = await _requestMap(() => dio.patch('/api/v1/admin/merchants/${Uri.encodeComponent(id)}', data: {
      if (isActive != null) 'is_active': isActive,
    }));
    return CatalogMerchant.fromJson(Map<String, dynamic>.from(data['merchant'] as Map));
  }

  Future<List<ProductMerchantBalance>> productInventory(String productId) async {
    final data = await _requestMap(() => dio.get('/api/v1/admin/products/${Uri.encodeComponent(productId)}/inventory'));
    return (data['items'] as List? ?? [])
        .whereType<Map>()
        .map((item) => ProductMerchantBalance.fromJson(Map<String, dynamic>.from(item)))
        .toList();
  }

  Future<CatalogProduct> receiveProductStock(
    String productId, {
    required String merchantId,
    required int quantity,
    String? productPropId,
    String? price,
    String? colorName,
    String? colorHex,
    String currency = 'EGP',
    String? note,
  }) async {
    final data = await _requestMap(() => dio.post('/api/v1/products/${Uri.encodeComponent(productId)}/stock', data: {
      'merchant_id': merchantId,
      'quantity': quantity,
      if (productPropId != null && productPropId.isNotEmpty) 'product_prop_id': productPropId,
      if (_clean(price) != null) 'price': price,
      if (_clean(colorName) != null) 'color_name': _clean(colorName),
      if (_clean(colorHex) != null) 'color_hex': colorHex!.toUpperCase(),
      if (price != null || colorName != null || colorHex != null) 'currency': currency.toUpperCase(),
      if (_clean(note) != null) 'note': _clean(note),
    }));
    return CatalogProduct.fromJson(Map<String, dynamic>.from(data['product'] as Map));
  }

  Future<List<Map<String, dynamic>>> merchantInventory(String merchantId, {int offset = 0, int limit = 50}) async {
    final data = await _requestMap(() => dio.get('/api/v1/admin/merchants/${Uri.encodeComponent(merchantId)}/inventory', queryParameters: {'offset': offset, 'limit': limit}));
    return (data['items'] as List? ?? []).whereType<Map>().map((item) => Map<String, dynamic>.from(item)).toList();
  }

  Future<void> deleteProduct(String id) async {
    try {
      await dio.delete('/api/v1/products/${Uri.encodeComponent(id)}');
    } on DioException catch (error) {
      throw _toException(error);
    }
  }

  Future<void> uploadProductImage(String id, XFile image) async {
    try {
      final form = FormData.fromMap({'file': await _multipartFromXFile(image)});
      await dio.post('/api/v1/products/${Uri.encodeComponent(id)}/images', data: form);
    } on DioException catch (error) {
      throw _toException(error);
    }
  }

  Future<List<Map<String, dynamic>>> conversations() async {
    final data = await _requestMap(() => dio.get('/api/v1/chat/conversations', queryParameters: {'limit': 50}));
    return (data['items'] as List? ?? []).whereType<Map>().map((e) => Map<String, dynamic>.from(e)).toList();
  }

  Future<Map<String, dynamic>> createConversation({String title = 'New conversation'}) async {
    final data = await _requestMap(() => dio.post('/api/v1/chat/conversations', data: {'title': title}));
    return Map<String, dynamic>.from(data['conversation'] as Map);
  }

  Future<Map<String, dynamic>> conversation(String id) async {
    return _requestMap(() => dio.get('/api/v1/chat/conversations/${Uri.encodeComponent(id)}'));
  }

  Future<Map<String, dynamic>> sendChat(String conversationId, String message, {String mode = 'database', String? messageId, String? barcode, XFile? imageFile}) async {
    try {
      final form = FormData.fromMap({
        'message': message,
        'mode': mode,
        if (messageId != null) 'message_id': messageId,
        if (barcode != null) 'barcode': barcode,
        if (imageFile != null) 'file': await _multipartFromXFile(imageFile),
      });
      final response = await dio.post('/api/v1/chat/conversations/${Uri.encodeComponent(conversationId)}/messages', data: form);
      return Map<String, dynamic>.from(response.data as Map);
    } on DioException catch (error) {
      throw _toException(error);
    }
  }

  Future<Map<String, dynamic>> transcribeDevAudio(String filePath, String language) async {
    try {
      final form = FormData.fromMap({
        'language': language,
        'audio': await MultipartFile.fromFile(
          filePath,
          filename: 'aiwarehouse-voice.m4a',
          contentType: MediaType('audio', 'mp4'),
        ),
      });
      final response = await dio.post('/api/v1/dev-assistant/transcribe', data: form);
      return Map<String, dynamic>.from(response.data as Map);
    } on DioException catch (error) {
      throw _toException(error);
    }
  }

  Future<Map<String, dynamic>> sendDevCommand(String command, String language, {String? conversationId}) async {
    final data = await _requestMap(() => dio.post('/api/v1/dev-assistant/command', data: {
      'command': command,
      'language': language,
      if (conversationId != null) 'conversation_id': conversationId,
    }));
    return data;
  }

  Future<Map<String, dynamic>> notifications() async => _requestMap(() => dio.get('/api/v1/admin/notifications', queryParameters: {'limit': 50}));

  Future<void> markNotificationRead(String id) async {
    try {
      await dio.patch('/api/v1/admin/notifications/${Uri.encodeComponent(id)}/read');
    } on DioException catch (error) {
      throw _toException(error);
    }
  }

  Future<void> markAllNotificationsRead() async {
    try {
      await dio.post('/api/v1/admin/notifications/read-all');
    } on DioException catch (error) {
      throw _toException(error);
    }
  }

  WebSocketChannel connectNotifications({String? cursor}) {
    final uri = websocketUri(
      '/api/v1/admin/notifications/ws',
      queryParameters: cursor == null || cursor.isEmpty ? null : {'since': cursor},
    );
    return IOWebSocketChannel.connect(uri, headers: {
      if (savedCookieSync != null) 'Cookie': savedCookieSync!,
    });
  }

  // Use the most recently hydrated cookie when opening the notification socket.
  String? savedCookieSync;
  Future<void> hydrateCookieForSocket() async {
    savedCookieSync = await storage.read(key: _cookieKey);
  }

  Future<void> downloadAndShare(String url, {required String fileName}) async {
    try {
      final response = await dio.get<List<int>>(
        url.startsWith('http') ? url : resolveUrl(url),
        options: Options(responseType: ResponseType.bytes),
      );
      final bytes = Uint8List.fromList(response.data ?? []);
      if (bytes.isEmpty) throw CatalogApiException('The downloaded file is empty.');
      final directory = await getTemporaryDirectory();
      final safeName = fileName.replaceAll(RegExp(r'[^a-zA-Z0-9._-]'), '_');
      final file = File('${directory.path}/$safeName');
      await file.writeAsBytes(bytes, flush: true);
      await SharePlus.instance.share(ShareParams(files: [XFile(file.path)], title: fileName));
    } on DioException catch (error) {
      throw _toException(error);
    }
  }

  Future<MultipartFile> _multipartFromXFile(XFile file) async {
    final name = file.name;
    final bytes = await file.readAsBytes();
    if (bytes.isEmpty) throw CatalogApiException('The selected file is empty.');
    return MultipartFile.fromBytes(
      bytes,
      filename: name.trim().isEmpty ? 'aiwarehouse-upload.bin' : name,
    );
  }

  Future<Map<String, dynamic>> _requestMap(Future<Response<dynamic>> Function() call) async {
    try {
      final response = await call();
      if (response.data is Map) return Map<String, dynamic>.from(response.data as Map);
      throw CatalogApiException('Unexpected server response.');
    } on DioException catch (error) {
      throw _toException(error);
    }
  }

  static String? _clean(String? value) {
    final trimmed = value?.trim();
    return trimmed == null || trimmed.isEmpty ? null : trimmed;
  }

  CatalogApiException _toException(DioException error) {
    final body = error.response?.data;
    String message = 'Request failed. Check your connection and try again.';
    if (body is Map && body['detail'] != null) message = '${body['detail']}';
    else if (error.message != null && error.response == null) message = error.message!;
    return CatalogApiException(message, statusCode: error.response?.statusCode);
  }
}
