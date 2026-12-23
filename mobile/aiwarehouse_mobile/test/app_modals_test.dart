import 'package:aiwarehouse_mobile/core/app_theme.dart';
import 'package:aiwarehouse_mobile/widgets/app_modals.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  for (final mode in CatalogTheme.values) {
    testWidgets(
      'dialogs and sheets preserve results and dismissal in ${mode.name}',
      (tester) async {
        final theme = buildTheme(mode);
        expect(theme.dialogTheme.backgroundColor!.a, inExclusiveRange(0, 1));
        expect(
          theme.bottomSheetTheme.modalBackgroundColor!.a,
          inExclusiveRange(0, 1),
        );
        expect(theme.dialogTheme.elevation, greaterThan(0));
        expect(theme.bottomSheetTheme.modalElevation, greaterThan(0));
        await tester.pumpWidget(
          MaterialApp(
            theme: theme,
            home: const Scaffold(body: Text('Workspace')),
          ),
        );
        final context = tester.element(find.text('Workspace'));
        final result = showAppDialog<bool>(
          context: context,
          builder: (context) => AlertDialog(
            title: const Text('Review'),
            actions: [
              TextButton(
                onPressed: () => Navigator.pop(context, true),
                child: const Text('Done'),
              ),
            ],
          ),
        );
        await tester.pumpAndSettle();
        expect(find.byType(BackdropFilter), findsOneWidget);
        await tester.tap(find.text('Done'));
        await tester.pumpAndSettle();
        expect(await result, isTrue);
        expect(find.byType(BackdropFilter), findsNothing);

        for (final drag in [false, true]) {
          final sheet = showAppSheet<void>(
            context: tester.element(find.text('Workspace')),
            isScrollControlled: drag,
            showDragHandle: drag,
            builder: (_) => const SizedBox(
              height: 180,
              child: Center(child: Text('Details')),
            ),
          );
          await tester.pumpAndSettle();
          expect(find.byType(BackdropFilter), findsOneWidget);
          expect(find.text('Details'), findsOneWidget);
          if (drag) {
            await tester.drag(find.byType(BottomSheet), const Offset(0, 260));
          } else {
            await tester.tapAt(const Offset(20, 20));
          }
          await tester.pumpAndSettle();
          expect(find.byType(BottomSheet), findsNothing);
          expect(find.byType(BackdropFilter), findsNothing);
          await sheet;
        }
      },
    );
  }
}
