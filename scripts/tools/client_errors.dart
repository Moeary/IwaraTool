// What Flutter could not build, in a packaged client.
//
// Flet's own client hands Flutter's errors to Python (``page.on_error``). Its packaging template does not, and
// a release build draws a blank grey block in the widget's place, so nobody ever hears of one. ``flet_build.py``
// copies this file into every packaged client: the errors reach ``app/ui/services/failures.py``, which logs
// them, and the block says what happened.
import 'dart:ui' as ui;

import 'package:flet/flet.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/widgets.dart';

/// The build gives this to each ``FletApp``, which passes on what it hears.
final clientErrors = FletAppErrorsHandler();

void watchClientErrors() {
  final before = FlutterError.onError;
  FlutterError.onError = (details) {
    before?.call(details);
    clientErrors.onError(details.exceptionAsString());
  };
  final dispatcher = ui.PlatformDispatcher.instance;
  final unhandled = dispatcher.onError;
  dispatcher.onError = (error, stack) {
    clientErrors.onError(error.toString());
    return unhandled?.call(error, stack) ?? false;
  };
  RenderErrorBox.textStyle = ui.TextStyle(color: const Color(0xFF303030), fontSize: 13);
  ErrorWidget.builder = (details) => ErrorWidget.withDetails(
        message: '${_notShown(dispatcher.locale.languageCode)}\n${details.exceptionAsString()}',
      );
}

String _notShown(String language) => switch (language) {
      'zh' => '这一部分没能显示',
      'ja' => 'この部分を表示できませんでした',
      _ => 'This part could not be shown',
    };
