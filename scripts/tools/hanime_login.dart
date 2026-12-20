// Only the APK registers these services. No session data in control properties.
// HanimeLogin: the isolated sign-in window. AppWindow: privacy mode (no preview in recent apps).
import 'package:flet/flet.dart';
import 'package:flutter/services.dart';

class HanimeLoginExtension extends FletExtension {
  @override
  FletService? createService(Control control) =>
      control.type == 'HanimeLogin'
          ? _HanimeLogin(control: control)
          : control.type == 'AppWindow'
              ? _AppWindow(control: control)
              : null;
}

class _HanimeLogin extends FletService {
  _HanimeLogin({required super.control});

  static const _channel = MethodChannel(
    'io.github.moeary.iwaratool/hanime_sign_in',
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
    return await _channel.invokeMethod<String>('open', args['lang']) ?? '';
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
