/// 运行日志 | 原文一行不落（查问题要全）。筛选：来源/平台/条数
library;

import 'dart:async';

import 'package:flutter/material.dart';

import '../api.dart';
import '../件.dart';
import '操作输出.dart';

class LogsPage extends StatefulWidget {
  const LogsPage({super.key});

  @override
  State<LogsPage> createState() => _LogsPageState();
}

class _LogsPageState extends State<LogsPage> {
  bool _auto = false;
  String _src = '协议端';
  final String _uin = ''; // 号空＝该平台全部（服务端按平台聚各号尾巴）
  int _lines = 300;
  String _plat = '全部';
  List<String> _plats = const ['全部', 'QQ', '哔哩哔哩', '抖音'];
  bool _platOn = true;
  List<String> _rows = [];
  List<String> _sources = ['协议端']; // 等服务端「源们」回来就换全表
  Timer? _timer;
  final _scroll = ScrollController();

  @override
  void initState() {
    super.initState();
    _pull();
    _timer = Timer.periodic(const Duration(seconds: 2), (_) {
      if (_auto) _pull();
    });
  }

  @override
  void dispose() {
    _timer?.cancel();
    _scroll.dispose();
    super.dispose();
  }

  Future<void> _pull() async {
    final d = await PanelApi.logs(src: _src, lines: _lines, uin: _uin, plat: _plat);
    if (!mounted || d['ok'] != true) return;
    setState(() {
      _rows = ((d['行'] as List?) ?? const []).map((e) => e.toString()).toList();
      final s = ((d['源们'] as List?) ?? const []).map((e) => e.toString()).toList();
      if (s.isNotEmpty) {
        // 服务端给什么源就切什么（聊天记录/收发包/钩子/控制台/协议端…）。
        // 以前这里只认「协议端/面板」，where 一过滤「来源」就只剩一项可切。
        _sources = s;
        if (!_sources.contains(_src)) _src = _sources.first;
      }
      final ps = ((d['平台们'] as List?) ?? const []).map((e) => e.toString()).toList();
      if (ps.isNotEmpty) _plats = ps;
      _platOn = d['平台可切'] != false;
      final p = d['平台']?.toString();
      if (p != null && p.isNotEmpty) _plat = p;
    });
  }

  @override
  Widget build(BuildContext context) {
    final s = Theme.of(context).colorScheme;
    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        Row(
          children: [
            const Expanded(
              child:
                  Text('运行日志', style: TextStyle(fontSize: 18, fontWeight: FontWeight.w500)),
            ),
            Seg<bool>(
              segments: const [
                ButtonSegment(value: false, label: Text('手动')),
                ButtonSegment(value: true, label: Text('自动')),
              ],
              selected: {_auto},
              onSelectionChanged: (v) => setState(() => _auto = v.first),
            ),
            const SizedBox(width: 8),
            FilledButton.tonal(onPressed: _pull, child: const Text('刷新')),
            const SizedBox(width: 4),
            TextButton(
              onPressed: () async {
                final r = await PanelApi.get('/api/logs/export/trace', {'账号': _uin, '行数': '3000'});
                out.value = '导出追踪：${r['message'] ?? '已下载'}';
              },
              child: const Text('导出追踪'),
            ),
            TextButton(
              onPressed: () async {
                final r = await PanelApi.get(
                    '/api/logs/export/trace', {'账号': _uin, '行数': '3000', '打包': '是'});
                out.value = '打包留样：${r['message'] ?? '已下载'}';
              },
              child: const Text('打包留样'),
            ),
          ],
        ),
        // 筛选行序照老前端 page-log：平台 → 来源 → 条数（一排一件事，别挤）
        if (_platOn)
          FilterRow(label: '平台', children: [
            Seg<String>(
              segments: [
                for (final n in _plats) ButtonSegment(value: n, label: Text(n)),
              ],
              selected: {_plat},
              onSelectionChanged: (v) {
                setState(() => _plat = v.first);
                _pull();
              },
            ),
          ]),
        FilterRow(label: '来源', children: [
          Seg<String>(
            segments: [
              for (final n in _sources) ButtonSegment(value: n, label: Text(n)),
            ],
            selected: {_src},
            onSelectionChanged: (v) {
              setState(() => _src = v.first);
              _pull();
            },
          ),
        ]),
        FilterRow(label: '条数', children: [
          Seg<int>(
            segments: const [
              ButtonSegment(value: 100, label: Text('100')),
              ButtonSegment(value: 300, label: Text('300')),
              ButtonSegment(value: 1000, label: Text('1000')),
            ],
            selected: {_lines},
            onSelectionChanged: (v) {
              setState(() => _lines = v.first);
              _pull();
            },
          ),
        ]),
        const SizedBox(height: 12),
        Container(
          height: 460,
          padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
          decoration: BoxDecoration(
            color: s.surfaceContainerLow,
            borderRadius: BorderRadius.circular(16),
            border: Border.all(color: s.outlineVariant),
          ),
          child: _rows.isEmpty
              ? const EmptyState('这段时间没有日志', icon: Icons.notes_outlined)
              : ListView.builder(
                  controller: _scroll,
                  itemCount: _rows.length,
                  itemBuilder: (c, i) => LogLine(_rows[i]),
                ),
        ),
      ],
    );
  }
}
