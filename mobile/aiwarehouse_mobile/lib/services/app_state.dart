import 'dart:async';
import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:web_socket_channel/web_socket_channel.dart';

import '../core/app_theme.dart';
import '../models/catalog_models.dart';
import 'catalog_api.dart';

class AppState extends ChangeNotifier {
  AppState() : api = CatalogApi(baseUrl: _resolvedBaseUrl);

  static const String _configuredBaseUrl = String.fromEnvironment(
    'AIWAREHOUSE_BASE_URL',
    defaultValue: '',
  );

  static String get _resolvedBaseUrl {
    if (_configuredBaseUrl.trim().isNotEmpty) return _configuredBaseUrl.trim();
    if (kReleaseMode) {
      throw StateError(
        'Release builds must define AIWAREHOUSE_BASE_URL and use an HTTPS Nginx origin.',
      );
    }
    // Android emulator default; iOS Simulator and physical devices should pass
    // their reachable development URL explicitly with --dart-define.
    return 'http://10.0.2.2:8080';
  }

  final CatalogApi api;
  CatalogUser? user;
  CatalogTheme theme = CatalogTheme.aurum;
  Locale locale = const Locale('ar');
  bool initialized = false;
  bool busy = false;
  bool notificationSound = true;
  List<CatalogNotification> notifications = [];
  int unreadCount = 0;
  String? notificationCursor;
  WebSocketChannel? _notificationChannel;
  StreamSubscription<dynamic>? _notificationSubscription;
  Timer? _reconnectTimer;
  bool _disposed = false;

  bool get isAuthenticated => user != null;

  Future<void> initialize() async {
    final prefs = await SharedPreferences.getInstance();
    final savedTheme = prefs.getString('aiwarehouse_theme') ?? 'aurum';
    final savedLocale = prefs.getString('aiwarehouse_locale') ?? 'ar';
    final migratedTheme = switch (savedTheme) {
      'dark' || 'nocturne' => CatalogTheme.aurum,
      'white' || 'atelier' => CatalogTheme.porcelain,
      'mixed' || 'riviera' => CatalogTheme.sapphire,
      'aurum' => CatalogTheme.aurum,
      'porcelain' => CatalogTheme.porcelain,
      'sapphire' => CatalogTheme.sapphire,
      _ => CatalogTheme.aurum,
    };
    theme = migratedTheme;
    if (savedTheme != migratedTheme.name) await prefs.setString('aiwarehouse_theme', migratedTheme.name);
    locale = Locale(savedLocale == 'en' ? 'en' : 'ar');
    notificationSound = prefs.getBool('aiwarehouse_notification_sound') ?? true;

    final cookie = await api.savedCookie;
    if (cookie != null && cookie.isNotEmpty) {
      try {
        user = await api.currentUser();
        await _startNotifications();
      } catch (error) {
        // Clear only an explicitly rejected/expired session. A transient network
        // failure must not destroy a valid session cookie on the device.
        if (error is CatalogApiException && error.statusCode == 401) {
          await api.storage.delete(key: 'aiwarehouse_session_cookie');
        }
        user = null;
      }
    }
    initialized = true;
    notifyListeners();
  }

  Future<void> login(String email, String password) async {
    busy = true;
    notifyListeners();
    try {
      user = await api.login(email, password);
      await _startNotifications();
    } finally {
      busy = false;
      notifyListeners();
    }
  }

  Future<void> logout() async {
    await _stopNotifications();
    try {
      await api.logout();
    } finally {
      user = null;
      notifications = [];
      unreadCount = 0;
      notifyListeners();
    }
  }

  Future<void> setTheme(CatalogTheme value) async {
    theme = value;
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString('aiwarehouse_theme', value.name);
    notifyListeners();
  }

  Future<void> setLocale(String value) async {
    locale = Locale(value == 'en' ? 'en' : 'ar');
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString('aiwarehouse_locale', locale.languageCode);
    notifyListeners();
  }

  Future<void> setNotificationSound(bool enabled) async {
    notificationSound = enabled;
    final prefs = await SharedPreferences.getInstance();
    await prefs.setBool('aiwarehouse_notification_sound', enabled);
    notifyListeners();
  }

  Future<void> refreshNotifications() async {
    final data = await api.notifications();
    final rows = data['items'] as List? ?? [];
    notifications = rows.whereType<Map>().map((e) => CatalogNotification.fromJson(Map<String, dynamic>.from(e))).toList();
    unreadCount = (data['unread_count'] as num?)?.toInt() ?? 0;
    notificationCursor = data['cursor']?.toString();
    notifyListeners();
  }

  Future<void> markNotificationRead(String id) async {
    await api.markNotificationRead(id);
    notifications = notifications.map((item) => item.id == id && item.readAt == null
        ? CatalogNotification(id: item.id, title: item.title, message: item.message, eventType: item.eventType, createdAt: item.createdAt, readAt: DateTime.now())
        : item).toList();
    unreadCount = notifications.where((item) => item.readAt == null).length;
    notifyListeners();
  }

  Future<void> markAllNotificationsRead() async {
    await api.markAllNotificationsRead();
    notifications = notifications.map((item) => CatalogNotification(
      id: item.id,
      title: item.title,
      message: item.message,
      eventType: item.eventType,
      createdAt: item.createdAt,
      readAt: item.readAt ?? DateTime.now(),
    )).toList();
    unreadCount = 0;
    notifyListeners();
  }

  Future<void> _startNotifications() async {
    await _stopNotifications();
    try {
      await refreshNotifications();
      await api.hydrateCookieForSocket();
      _connectSocket();
    } catch (_) {
      // Inbox remains available through manual refresh if a socket is unavailable.
    }
  }

  void _connectSocket() {
    if (_disposed || user == null) return;
    try {
      _notificationChannel = api.connectNotifications(cursor: notificationCursor);
      _notificationSubscription = _notificationChannel!.stream.listen(
        (dynamic event) {
          try {
            final decoded = event is String ? event : event.toString();
            final value = _decodeJson(decoded);
            if (value['type'] == 'notification' && value['notification'] is Map) {
              final incoming = CatalogNotification.fromJson(Map<String, dynamic>.from(value['notification'] as Map));
              if (!notifications.any((item) => item.id == incoming.id)) {
                notifications = [incoming, ...notifications].take(50).toList();
                if (incoming.readAt == null) unreadCount += 1;
                notificationCursor = '${incoming.createdAt?.toIso8601String() ?? ''}|${incoming.id}';
                if (notificationSound) unawaited(SystemSound.play(SystemSoundType.alert));
                notifyListeners();
              }
            }
          } catch (_) {
            // Ignore malformed frames; the next persisted inbox refresh remains authoritative.
          }
        },
        onError: (_) => _scheduleReconnect(),
        onDone: _scheduleReconnect,
        cancelOnError: true,
      );
    } catch (_) {
      _scheduleReconnect();
    }
  }

  Map<String, dynamic> _decodeJson(String raw) {
    // Use dart:convert without exposing untrusted server data to dynamic UI code.
    return Map<String, dynamic>.from(_jsonDecode(raw) as Map);
  }

  dynamic _jsonDecode(String raw) {
    // Kept behind a tiny wrapper so socket parsing errors stay inside the listener.
    return jsonDecode(raw);
  }

  void _scheduleReconnect() {
    _reconnectTimer?.cancel();
    if (_disposed || user == null) return;
    _reconnectTimer = Timer(const Duration(seconds: 4), _connectSocket);
  }

  Future<void> _stopNotifications() async {
    _reconnectTimer?.cancel();
    _reconnectTimer = null;
    await _notificationSubscription?.cancel();
    _notificationSubscription = null;
    await _notificationChannel?.sink.close();
    _notificationChannel = null;
  }

  @override
  void dispose() {
    _disposed = true;
    unawaited(_stopNotifications());
    super.dispose();
  }
}
