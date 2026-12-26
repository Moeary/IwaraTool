// Only the APK registers these services. No session data in control properties.
// SiteLogin: the isolated sign-in window. AppWindow: privacy mode (no preview in recent apps).
// AndroidFiles: a PDF's pages as pictures, and files opened in another app (android/WorkFiles.kt).
import 'package:flet/flet.dart';
import 'package:flutter/services.dart';

class SiteLoginExtension extends FletExtension {
  @override
  FletService? createService(Control control) =>
      switch (control.type) {
        'SiteLogin' => _SiteLogin(control: control),
        'AppWindow' => _AppWindow(control: control),
        'AndroidFiles' => _AndroidFiles(control: control),
        _ => null,
      };
}

class _SiteLogin extends FletService {
  _SiteLogin({required super.control});

  static const _channel = MethodChannel(
    'io.github.moeary.iwaratool/site_sign_in',
  );

  @override
  void init() {
    super.init();
    control.addInvokeMethodListener(_invoke);
  }

  @override
  void dispose() {
    control.removeInvokeMethodListener(_invoke);
    super.dispose();
  }

  Future<dynamic> _invoke(String name, dynamic args) async {
    if (name != 'open') throw ArgumentError('Unknown sign-in action');
    return await _channel.invokeMethod<String>('open', {
          'lang': args['lang'],
          'site': args['site'],
        }) ??
        '';
  }
}

class _AppWindow extends FletService {
  _AppWindow({required super.control});

  static const _channel = MethodChannel('io.github.moeary.iwaratool/window');

  @override
  void init() {
    super.init();
    control.addInvokeMethodListener(_invoke);
  }

  @override
  void dispose() {
    control.removeInvokeMethodListener(_invoke);
    super.dispose();
  }

  Future<dynamic> _invoke(String name, dynamic args) async {
    if (name != 'set_private') throw ArgumentError('Unknown window action');
    return await _channel.invokeMethod<bool>('setPrivate', args['on'] == true) ?? false;
  }
}

class _AndroidFiles extends FletService {
  _AndroidFiles({required super.control});

  static const _channel = MethodChannel('io.github.moeary.iwaratool/files');

  @override
  void init() {
    super.init();
    control.addInvokeMethodListener(_invoke);
  }

  @override
  void dispose() {
    control.removeInvokeMethodListener(_invoke);
    super.dispose();
  }

  Future<dynamic> _invoke(String name, dynamic args) =>
      _channel.invokeMethod<dynamic>(name, args);
}
