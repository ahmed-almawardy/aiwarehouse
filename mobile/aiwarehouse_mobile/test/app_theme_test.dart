import 'package:aiwarehouse_mobile/core/app_theme.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

double contrastRatio(Color foreground, Color background) {
  final a = foreground.computeLuminance(); final b = background.computeLuminance();
  final lighter = a > b ? a : b; final darker = a > b ? b : a;
  return (lighter + 0.05) / (darker + 0.05);
}

void main() {
  test('all three professional themes use comfortable light workspaces', () {
    for (final mode in CatalogTheme.values) {
      final palette = AppPalette.forTheme(mode);
      expect(palette.background.computeLuminance(), greaterThan(0.85));
      expect(buildTheme(mode).brightness, Brightness.light);
    }
  });
  test('primary action foreground remains readable in every theme', () {
    for (final mode in CatalogTheme.values) {
      final theme = buildTheme(mode);
      expect(contrastRatio(theme.colorScheme.onPrimary, theme.colorScheme.primary), greaterThanOrEqualTo(4.5));
    }
  });
  test('body and muted text meet WCAG AA on workspace surfaces', () {
    for (final mode in CatalogTheme.values) {
      final palette = AppPalette.forTheme(mode);
      expect(contrastRatio(palette.text, palette.surface), greaterThanOrEqualTo(4.5));
      expect(contrastRatio(palette.muted, palette.surface), greaterThanOrEqualTo(4.5));
    }
  });
}
