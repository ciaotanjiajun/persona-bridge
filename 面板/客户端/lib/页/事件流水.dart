/// 事件流水 | 同一份 journal 折成「一条事件一行」：时间 | 类别 | 说了什么
library;

import 'dart:async';

import 'package:flutter/material.dart';

import '../api.dart';
import '../件.dart';

class EventsPage extends StatefulWidget {
  const EventsPage({super.key});

  @override
  State<EventsPage> createState() => _EventsPageState();
}

class _EventsPageState extends State<EventsPage> {
  bool _auto = false;
  int _lines = 400;
  final String _uin = '';
  List<String> _rows = [];
  Timer? _timer;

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
    super.dispose();
  }

  Future<void> _pull() async {
    final d = await PanelApi.logs(src: '协议端', lines: _lines, uin: _uin);
    if (!mounted || d['ok'] != true) return;
    setState(() {
      _rows = ((d['行'] as List?) ?? const []).map((e) => e.toString()).toList();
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
                  Text('事件流水', style: TextStyle(fontSize: 18, fontWeight: FontWeight.w500)),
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
              onPressed: () => setState(() => _rows = []),
              child: const Text('清屏'),
            ),
          ],
        ),
        FilterRow(label: '条数', children: [
          Seg<int>(
            segments: const [
              ButtonSegment(value: 200, label: Text('200')),
              ButtonSegment(value: 400, label: Text('400')),
              ButtonSegment(value: 800, label: Text('800')),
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
          padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
          decoration: BoxDecoration(
            color: s.surfaceContainerLow,
            borderRadius: BorderRadius.circular(16),
            border: Border.all(color: s.outlineVariant),
          ),
          child: _rows.isEmpty
              ? const EmptyState('没有事件', icon: Icons.timeline_outlined)
              : ListView.builder(
                  itemCount: _rows.length,
                  itemBuilder: (c, i) {
                    final r = _fold(_rows[i]);
                    return EventRow(r.$1, r.$2, r.$3);
                  },
                ),
        ),
      ],
    );
  }

  /// 把一行日志折成 (时间, 类别, 正文)。认不出的类别归「它」。
  (String, String, String) _fold(String raw) {
    String time = '', body = raw;
    final plain = RegExp(r'^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\s+(.*)$').firstMatch(raw);
    final j = RegExp(r'^(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}[^ ]*)\s+.*?\s{2,}(.*)$')
        .firstMatch(raw);
    if (plain != null) {
      time = plain.group(1)!.substring(11);
      body = plain.group(2)!;
    } else if (j != null) {
      time = j.group(1)!.length >= 19 ? j.group(1)!.substring(11, 19) : j.group(1)!;
      body = j.group(2)!;
    }
    String kind = '它';
    if (RegExp(r'收到包|MsgPush|\[收包\]').hasMatch(body)) kind = '收';
    if (RegExp(r'发包|PbSendMsg|SEND_REQUEST|\[发包\]').hasMatch(body)) kind = '发';
    if (RegExp(r'投递|发送成功').hasMatch(body)) kind = '投';
    if (RegExp(r'失败|错误|✗|error|Error').hasMatch(body)) kind = '错';
    return (time, kind, body);
  }
}
