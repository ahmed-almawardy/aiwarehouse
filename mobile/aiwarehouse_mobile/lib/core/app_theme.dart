import 'package:flutter/material.dart';

enum CatalogTheme { aurum, porcelain, sapphire }

class AppPalette {
  const AppPalette({
    required this.background,
    required this.surface,
    required this.surfaceAlt,
    required this.text,
    required this.muted,
    required this.border,
    required this.primary,
    required this.primarySoft,
    required this.onPrimary,
    required this.sidebar,
    required this.sidebarText,
    required this.success,
    required this.danger,
  });

  final Color background, surface, surfaceAlt, text, muted, border;
  final Color primary, primarySoft, onPrimary, sidebar, sidebarText, success, danger;

  static AppPalette forTheme(CatalogTheme mode) {
    switch (mode) {
      case CatalogTheme.aurum:
        return const AppPalette(
          background: Color(0xFFF7F9FC), surface: Color(0xFFFFFFFF), surfaceAlt: Color(0xFFF2F5FA),
          text: Color(0xFF17243A), muted: Color(0xFF58677D), border: Color(0xFFE3E8F0),
          primary: Color(0xFF2457B8), primarySoft: Color(0xFFE8EFFB), onPrimary: Color(0xFFFFFFFF),
          sidebar: Color(0xFFFFFFFF), sidebarText: Color(0xFF17243A), success: Color(0xFF26765A), danger: Color(0xFFB7474F),
        );
      case CatalogTheme.porcelain:
        return const AppPalette(
          background: Color(0xFFF7F5F0), surface: Color(0xFFFFFEFB), surfaceAlt: Color(0xFFF1EEE6),
          text: Color(0xFF282B25), muted: Color(0xFF65695F), border: Color(0xFFE4DED2),
          primary: Color(0xFF55745E), primarySoft: Color(0xFFE8EFE8), onPrimary: Color(0xFFFFFFFF),
          sidebar: Color(0xFFFDFCF8), sidebarText: Color(0xFF29352D), success: Color(0xFF397557), danger: Color(0xFFB64E4C),
        );
      case CatalogTheme.sapphire:
        return const AppPalette(
          background: Color(0xFFF3F6F9), surface: Color(0xFFFFFFFF), surfaceAlt: Color(0xFFEDF1F5),
          text: Color(0xFF1C2B3A), muted: Color(0xFF5D6D7B), border: Color(0xFFDDE4EA),
          primary: Color(0xFF276C78), primarySoft: Color(0xFFE4F0F1), onPrimary: Color(0xFFFFFFFF),
          sidebar: Color(0xFF203746), sidebarText: Color(0xFFF5F8FA), success: Color(0xFF34765F), danger: Color(0xFFB74B52),
        );
    }
  }
}

ThemeData buildTheme(CatalogTheme mode) {
  final palette = AppPalette.forTheme(mode);
  const brightness = Brightness.light;
  final scheme = ColorScheme.fromSeed(
    seedColor: palette.primary,
    brightness: brightness,
    surface: palette.surface,
    primary: palette.primary,
    error: palette.danger,
  ).copyWith(
    onPrimary: palette.onPrimary,
    onSurface: palette.text,
    outline: palette.border,
  );

  final radius = BorderRadius.circular(18);
  final modalSurface = palette.surface.withValues(alpha: .68);
  final modalScrim = palette.text.withValues(alpha: .18);
  final modalShadow = palette.text.withValues(alpha: .24);
  return ThemeData(
    useMaterial3: true,
    brightness: brightness,
    colorScheme: scheme,
    scaffoldBackgroundColor: palette.background,
    canvasColor: palette.surface,
    cardColor: palette.surface,
    dividerColor: palette.border,
    hoverColor: palette.primary.withValues(alpha: .08),
    visualDensity: VisualDensity.standard,
    appBarTheme: AppBarTheme(
      backgroundColor: palette.surface,
      foregroundColor: palette.text,
      elevation: 0,
      centerTitle: false,
      surfaceTintColor: Colors.transparent,
      titleTextStyle: TextStyle(color: palette.text, fontSize: 19, fontWeight: FontWeight.w800, letterSpacing: -.35),
    ),
    textTheme: ThemeData(brightness: brightness).textTheme.apply(
      bodyColor: palette.text,
      displayColor: palette.text,
    ),
    inputDecorationTheme: InputDecorationTheme(
      filled: true,
      fillColor: palette.surface,
      hintStyle: TextStyle(color: palette.muted),
      labelStyle: TextStyle(color: palette.muted),
      prefixIconColor: palette.muted,
      contentPadding: const EdgeInsets.symmetric(horizontal: 15, vertical: 14),
      border: OutlineInputBorder(borderRadius: BorderRadius.circular(14), borderSide: BorderSide(color: palette.border)),
      enabledBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(14), borderSide: BorderSide(color: palette.border)),
      focusedBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(14), borderSide: BorderSide(color: palette.primary, width: 1.7)),
    ),
    cardTheme: CardThemeData(
      color: palette.surface,
      elevation: 1,
      shadowColor: Colors.black.withValues(alpha: .045),
      margin: EdgeInsets.zero,
      shape: RoundedRectangleBorder(borderRadius: radius, side: BorderSide(color: palette.border)),
    ),
    filledButtonTheme: FilledButtonThemeData(
      style: FilledButton.styleFrom(
        backgroundColor: palette.primary,
        foregroundColor: palette.onPrimary,
        padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 14),
        textStyle: const TextStyle(fontWeight: FontWeight.w700),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(13)),
      ),
    ),
    outlinedButtonTheme: OutlinedButtonThemeData(
      style: OutlinedButton.styleFrom(
        foregroundColor: palette.text,
        side: BorderSide(color: palette.border),
        padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(13)),
      ),
    ),
    snackBarTheme: SnackBarThemeData(
      behavior: SnackBarBehavior.floating,
      backgroundColor: const Color(0xFF202D42),
      contentTextStyle: const TextStyle(color: Colors.white),
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
    ),
    navigationBarTheme: NavigationBarThemeData(
      backgroundColor: palette.sidebar,
      indicatorColor: mode == CatalogTheme.aurum ? const Color(0xFFEAF0FA) : (mode == CatalogTheme.porcelain ? const Color(0xFFE9EFE8) : const Color(0xFF315363)),
      labelTextStyle: WidgetStatePropertyAll(TextStyle(
        color: palette.sidebarText,
        fontWeight: FontWeight.w600,
        fontSize: 11,
      )),
      iconTheme: WidgetStateProperty.resolveWith((states) {
        final selected = states.contains(WidgetState.selected);
        return IconThemeData(color: selected ? palette.primary : palette.sidebarText.withValues(alpha: .72));
      }),
    ),
    bottomSheetTheme: BottomSheetThemeData(
      backgroundColor: palette.surface,
      modalBackgroundColor: modalSurface,
      modalBarrierColor: modalScrim,
      modalElevation: 6,
      shadowColor: modalShadow,
      surfaceTintColor: Colors.transparent,
      shape: const RoundedRectangleBorder(borderRadius: BorderRadius.vertical(top: Radius.circular(24))),
    ),
    dialogTheme: DialogThemeData(
      backgroundColor: modalSurface,
      barrierColor: modalScrim,
      elevation: 6,
      shadowColor: modalShadow,
      surfaceTintColor: Colors.transparent,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(20)),
    ),
  );
}
