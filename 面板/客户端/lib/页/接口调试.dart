/// 接口调试 | 给协议端发一条原始命令（0x8a7 / MessageSvc.PbSendMsg）
library;

import 'package:flutter/material.dart';

import '../api.dart';
import '../件.dart';
import '操作输出.dart';

class DebugPage extends StatefulWidget {
  const DebugPage({super.key});

  @override
  State<DebugPage> createState() => _DebugPageState();
}

class _DebugPageState extends State<DebugPage> {
  final _cmd = TextEditingController();
  final _sub = TextEditingController(text: '0');
  final _body = TextEditingController();

  @override
  void dispose() {
    _cmd.dispose();
    _sub.dispose();
    _body.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        const Text('接口调试', style: TextStyle(fontSize: 18, fontWeight: FontWeight.w500)),
        const SizedBox(height: 14),
        CardBox(
          title: '发一条',
          children: [
            Wrap(
              spacing: 10,
              runSpacing: 10,
              crossAxisAlignment: WrapCrossAlignment.center,
              children: [
                SizedBox(
                  width: 320,
                  child: TextField(
                    controller: _cmd,
                    decoration: const InputDecoration(
                      hintText: '0x8a7 或 MessageSvc.PbSendMsg',
                    ),
                  ),
                ),
                SizedBox(
                  width: 92,
                  child: TextField(
                    controller: _sub,
                    decoration: const InputDecoration(hintText: '子号 0'),
                  ),
                ),
                FilledButton(onPressed: _send, child: const Text('发送')),
                TextButton(
                  onPressed: () {
                    _cmd.clear();
                    _body.clear();
                  },
                  child: const Text('清空'),
                ),
              ],
            ),
            const SizedBox(height: 10),
            TextField(
              controller: _body,
              maxLines: 4,
              minLines: 3,
              decoration: const InputDecoration(
                hintText: '报文十六进制 | 留空就是空体',
              ),
              style: const TextStyle(fontFamily: 'monospace', fontSize: 12.5),
            ),
            const SizedBox(height: 12),
            const EmptyState('发一条看看', icon: Icons.send_outlined),
          ],
        ),
      ],
    );
  }

  Future<void> _send() async {
    final r = await PanelApi.post('/api/debug-send', {
      'cmd': _cmd.text.trim(),
      'sub': _sub.text.trim(),
      'body': _body.text.trim(),
    });
    out.value = '发送：${r['输出'] ?? r['message'] ?? ''}';
  }
}
