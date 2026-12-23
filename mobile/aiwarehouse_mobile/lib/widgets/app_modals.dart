import 'dart:ui' show ImageFilter;

import 'package:flutter/material.dart';

final _blur = ImageFilter.blur(sigmaX: 5, sigmaY: 5);

Future<T?> showAppDialog<T>({
  required BuildContext context,
  required WidgetBuilder builder,
}) {
  return showDialog<T>(
    context: context,
    builder: (context) =>
        BackdropFilter(filter: _blur, child: builder(context)),
  );
}

Future<T?> showAppSheet<T>({
  required BuildContext context,
  required WidgetBuilder builder,
  bool isScrollControlled = false,
  bool? showDragHandle,
}) {
  final navigator = Navigator.of(context);
  final labels = MaterialLocalizations.of(context);
  return navigator.push<T>(
    _AppSheetRoute<T>(
      builder: builder,
      capturedThemes: InheritedTheme.capture(
        from: context,
        to: navigator.context,
      ),
      barrierLabel: labels.scrimLabel,
      barrierOnTapHint: labels.scrimOnTapHint(labels.bottomSheetLabel),
      modalBarrierColor: Theme.of(context).bottomSheetTheme.modalBarrierColor,
      isScrollControlled: isScrollControlled,
      showDragHandle: showDragHandle,
    ),
  );
}

// Blur the native barrier behind the sheet so the drag handle stays sharp.
class _AppSheetRoute<T> extends ModalBottomSheetRoute<T> {
  _AppSheetRoute({
    required super.builder,
    required super.capturedThemes,
    required super.barrierLabel,
    required super.barrierOnTapHint,
    required super.modalBarrierColor,
    required super.isScrollControlled,
    required super.showDragHandle,
  });

  @override
  Widget buildModalBarrier() {
    return BackdropFilter(filter: _blur, child: super.buildModalBarrier());
  }
}
