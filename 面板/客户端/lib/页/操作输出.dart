/// 操作输出 | 全局操作回执（注入/卸载/建号…的结果）
///
/// 各页把回执写进 [out]，这一页负责显示。跟老面板的 #out 同一职责。
library;

import 'package:flutter/material.dart';

import '../件.dart';

/// 全局输出槽：各页写入，操作输出页显示。
final ValueNotifier<String> out = ValueNotifier('');

class OutputPage extends StatelessWidget {
  const OutputPage({super.key});

  @override
  Widget build(BuildContext context) {
    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        Row(
          children: [
            const Expanded(
              child: Text('操作输出',
                  style: TextStyle(fontSize: 18, fontWeight: FontWeight.w500)),
            ),
            ValueListenableBuilder<String>(
              valueListenable: out,
              builder: (context, v, _) => TextButton(
                onPressed: v.isEmpty ? null : () => out.value = '',
                child: const Text('清屏'),
              ),
            ),
          ],
        ),
        const SizedBox(height: 14),
        ValueListenableBuilder<String>(
          valueListenable: out,
          builder: (context, v, _) => CardBox(
            title: '结果',
            children: [
              if (v.trim().isEmpty)
                const EmptyState('注入、卸载的结果会显示在这里', icon: Icons.terminal_outlined)
              else
                Container(
                  width: double.infinity,
                  padding: const EdgeInsets.all(16),
                  decoration: BoxDecoration(
                    color: Theme.of(context).colorScheme.surfaceContainerHighest,
                    borderRadius: BorderRadius.circular(16),
                  ),
                  child: SelectableText(
                    v,
                    style: TextStyle(
                      fontSize: 12.5,
                      height: 1.65,
                      fontFamily: 'monospace',
                      color: Theme.of(context).colorScheme.onSurface,
                    ),
                  ),
                ),
            ],
          ),
        ),
      ],
    );
  }
}
