// 主题冒烟：不拉网络、不起面板，只验 MD3 主题配方能建出来。
//
// 完整控件测试等接上服务端再补（PanelApp 要 SharedPreferences + 网络）。

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:persona_panel/主题.dart';

void main() {
  test('MD3 主题能建出来', () {
    final theme = buildTheme(brightness: Brightness.light);
    // 卡片 20 / 对话框 28 / 字重只 400+500，见 主题.dart
    expect(theme.cardTheme.shape, isNotNull);
    expect(theme.dialogTheme.shape, isNotNull);
  });
}
