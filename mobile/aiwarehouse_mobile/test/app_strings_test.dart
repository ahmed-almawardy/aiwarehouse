import 'package:aiwarehouse_mobile/core/app_strings.dart';
import 'package:flutter/widgets.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('Arabic-Indic and Persian digits normalize before price/quantity validation', () {
    expect(AppStrings.normalizeNumericInput('١٢٣٫٥٠'), '123.50');
    expect(AppStrings.normalizeNumericInput('۴۵٬۶۷۸'), '45678');
  });

  test('Arabic and English provide the same mobile translation keys', () {
    const arabic = AppStrings(Locale('ar'));
    const english = AppStrings(Locale('en'));
    for (final key in [
      'appName', 'signIn', 'products', 'dashboard', 'settings', 'searchProducts',
      'inStock', 'soldOut', 'createProduct', 'editProduct', 'deleteProduct',
      'price', 'quantity', 'barcode', 'save', 'cancel', 'voice', 'theme', 'language',
      'themeAurum', 'themePorcelain', 'themeSapphire', 'themeAurumDesc', 'themePorcelainDesc',
      'themeSapphireDesc', 'themeCollection', 'themeSelectionHint', 'download', 'chart', 'notificationSound',
      'merchants', 'merchantDirectory', 'addMerchant', 'productColor', 'colorHex',
      'receivingMerchant', 'quantityToReceive', 'stockAtMerchant', 'receiveStock',
    ]) {
      expect(arabic.t(key), isNot(key));
      expect(english.t(key), isNot(key));
    }
  });
}
