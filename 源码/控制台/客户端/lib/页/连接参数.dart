/// 控制台参数 | 控制台自己的地址、端口、开关（账号参数归机器人控制台）
library;

import 'package:flutter/material.dart';

import '../api.dart';
import '../件.dart';
import '操作输出.dart';

class SettingsPage extends StatefulWidget {
  const SettingsPage({super.key});

  @override
  State<SettingsPage> createState() => _SettingsPageState();
}

class _SettingsPageState extends State<SettingsPage> {
  Map<String, dynamic>? _config;

  /// 表单当前值（键跟服务端配置键一致，多为中文）
  final _form = <String, dynamic>{};
  bool _dirty = false;

  /// 键入中的输入框控制器，按 key 缓存，避免每次 build 新建导致丢焦点
  final _ctrls = <String, TextEditingController>{};

  @override
  void initState() {
    super.initState();
    _pull();
  }

  @override
  void dispose() {
    for (final c in _ctrls.values) {
      c.dispose();
    }
    super.dispose();
  }

  Future<void> _pull() async {
    final d = await PanelApi.config();
    if (!mounted) return;
    // config 路由直接回平铺配置，不带 ok；网络错才是 ok:false
    if (d['ok'] == false) return;
    setState(() {
      _config = d;
      _form.clear();
      // 配置回包里：可能是平铺的键值，也可能在「配置」里
      final src = ((d['配置'] ?? d) as Map).cast<String, dynamic>();
      for (final e in src.entries) {
        if (e.value is Map || e.value is List) continue;
        _form[e.key] = e.value;
      }
      _dirty = false;
      _syncCtrls();
    });
  }

  void _syncCtrls() {
    for (final k in _form.keys) {
      if (_isSwitch(k)) continue;
      final text = '${_form[k] ?? ''}';
      final c = _ctrls[k];
      if (c == null) {
        _ctrls[k] = TextEditingController(text: text);
      } else if (c.text != text) {
        c.text = text;
        c.selection = TextSelection.collapsed(offset: text.length);
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final s = Theme.of(context).colorScheme;
    if (_config == null) return const Center(child: CircularProgressIndicator());
    final keys = _form.keys.toList();
    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        PageHeader(title: '连接参数', actions: [
          FilledButton(
            onPressed: _dirty ? _save : null,
            child: Text(_dirty ? '保存参数' : '没改动'),
          ),
        ]),
        const SizedBox(height: 14),
        CardBox(
          title: '监听与开关',
          children: [
            // 两列布局：左列文本框，右列开关（自动开浏览器、注入后起协议端在同一列）
            Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                // 左列：所有文本框项
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      for (final k in keys)
                        if (!_isSwitch(k))
                          Padding(
                            padding: const EdgeInsets.only(bottom: 14),
                            child: _textField(k),
                          ),
                    ],
                  ),
                ),
                // 右列：所有开关项（自动开浏览器、注入后起协议端在同一列）
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      for (final k in keys)
                        if (_isSwitch(k))
                          Padding(
                            padding: const EdgeInsets.only(bottom: 14),
                            child: _switchTile(k),
                          ),
                    ],
                  ),
                ),
              ],
            ),
            const SizedBox(height: 12),
            Container(
              width: double.infinity,
              padding: const EdgeInsets.all(12),
              decoration: BoxDecoration(
                color: s.surfaceContainer,
                borderRadius: BorderRadius.circular(12),
              ),
              child: Text('改地址或端口要重启控制台才生效 | systemctl --user restart persona-bridge-panel',
                  style: TextStyle(fontSize: 13, color: s.onSurfaceVariant)),
            ),
          ],
        ),
      ],
    );
  }

  bool _isSwitch(String k) {
    final v = _form[k];
    return v == true || v == false || v == '是' || v == '否';
  }

  // 文本框项（保持原始样式）
  Widget _textField(String k) {
    return SizedBox(
      width: 250,
      child: TextField(
        decoration: InputDecoration(labelText: k),
        controller: _ctrls.putIfAbsent(
            k, () => TextEditingController(text: '${_form[k] ?? ''}')),
        onChanged: (v) {
          _form[k] = v;
          if (!_dirty) setState(() => _dirty = true);
        },
      ),
    );
  }

  // 开关项（保持原始样式）
  Widget _switchTile(String k) {
    return SizedBox(
      width: 250,
      child: SwitchListTile(
        contentPadding: EdgeInsets.zero,
        title: Text(k, style: const TextStyle(fontSize: 15)),
        value: _form[k] == true || _form[k] == '是',
        onChanged: (v) => setState(() {
          _form[k] = v;
          _dirty = true;
        }),
      ),
    );
  }

  Future<void> _save() async {
    final r = await PanelApi.saveConfig(_form);
    out.value = '保存参数：${r['输出'] ?? r['message'] ?? ''}';
    if (mounted) setState(() => _dirty = false);
    _pull();
  }
}
