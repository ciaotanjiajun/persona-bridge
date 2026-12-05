/// 运行概览 | 本机 KPI + 服务 + 账号 + QQ 进程 + 存储用量
library;

import 'dart:async';

import 'package:flutter/material.dart';

import '../api.dart';
import '../main.dart' show Look;
import '../主题.dart';
import '../件.dart';

class OverviewPage extends StatefulWidget {
  const OverviewPage({super.key, required this.look});
  final Look look;

  @override
  State<OverviewPage> createState() => _OverviewPageState();
}

class _OverviewPageState extends State<OverviewPage> {
  Map<String, dynamic>? _d;
  Map<String, dynamic>? _capacity;
  String? _err;
  Timer? _timer;

  @override
  void initState() {
    super.initState();
    _pull();
    _timer = Timer.periodic(const Duration(seconds: 3), (_) => _pull());
  }

  @override
  void dispose() {
    _timer?.cancel();
    super.dispose();
  }

  Future<void> _pull() async {
    final d = await PanelApi.overview();
    if (!mounted) return;
    setState(() {
      if (d['ok'] == true) {
        _d = d;
        _err = null;
      } else {
        _err = (d['message'] ?? '读不到').toString();
      }
    });
  }

  Future<void> _pullCapacity() async {
    final d = await PanelApi.clean();
    if (mounted && d['ok'] == true) setState(() => _capacity = d);
  }

  @override
  Widget build(BuildContext context) {
    if (_err != null) {
      return ListView(
          padding: const EdgeInsets.all(16), children: [EmptyState('拉概览失败：$_err')]);
    }
    final d = _d;
    if (d == null) return const Center(child: CircularProgressIndicator());
    final host = ((d['本机'] as Map?) ?? {});
    final tiles = <Map<String, String>>[];
    if (host['内存总量'] != null) {
      final total = (host['内存总量'] as num).toDouble();
      final free = ((host['内存可用'] ?? 0) as num).toDouble();
      tiles.add({'label': '内存', 'value': _size(total - free), 'sub': '共 ${_size(total)}'});
    }
    final load = (host['负载'] as List?) ?? [];
    if (load.isNotEmpty) {
      tiles.add({
        'label': '负载',
        'value': '${load[0]}',
        'sub': load.length > 1 ? '5/15 分 ${load.skip(1).join(' / ')}' : '',
      });
    }
    if (host['开机'] != null) {
      tiles.add({
        'label': '开机',
        'value': _dur((host['开机'] as num).toDouble()),
        'sub': '',
      });
    }

    final services = ((d['服务'] as Map?) ?? {}).cast<String, dynamic>();
    final accts = ((d['账号'] as List?) ?? const []).cast<Map>();
    final qq = ((d['QQ'] as List?) ?? const []).cast<Map>();

    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        Row(
          children: [
            const Expanded(
              child: Text('运行概览',
                  style: TextStyle(fontSize: 18, fontWeight: FontWeight.w500)),
            ),
            Text((d['时间'] ?? '').toString(),
                style: TextStyle(
                    fontSize: 12,
                    color: Theme.of(context).colorScheme.onSurfaceVariant)),
            const SizedBox(width: 12),
            FilledButton.tonal(onPressed: _pull, child: const Text('刷新')),
          ],
        ),
        const SizedBox(height: 14),
        if (tiles.isEmpty)
          const EmptyState('本机信息读不到')
        else
          GridView.count(
            crossAxisCount: tiles.length >= 3 ? 3 : tiles.length,
            shrinkWrap: true,
            physics: const NeverScrollableScrollPhysics(),
            mainAxisSpacing: 10,
            crossAxisSpacing: 10,
            childAspectRatio: 2.9,
            children: [
              for (final t in tiles)
                BigNumberCard(
                  label: t['label']!,
                  value: t['value']!,
                  sub: t['sub']!.isEmpty ? null : t['sub'],
                ),
            ],
          ),
        const SizedBox(height: 16),
        CardBox(
          title: '服务',
          actions: [
            StatusPill(
                services.values.every((s) => (s as Map)['状态'] == 'active')
                    ? '全在跑'
                    : '有停的',
                level: services.values.every((s) => (s as Map)['状态'] == 'active')
                    ? 'on'
                    : 'warn'),
          ],
          children: [
            if (services.isEmpty)
              const EmptyState('没有服务')
            else
              for (final e in services.entries)
                _service(e.key, (e.value as Map).cast<String, dynamic>()),
          ],
        ),
        const SizedBox(height: 16),
        CardBox(
          title: '平台账号',
          children: [
            if (accts.isEmpty)
              const EmptyState('还没有配过号')
            else
              for (final a in accts) _account(a.cast<String, dynamic>()),
          ],
        ),
        const SizedBox(height: 16),
        CardBox(
          title: 'QQ 进程',
          children: [
            if (qq.isEmpty)
              const EmptyState('QQ 没在跑')
            else
              for (final q in qq) _qqProc(q.cast<String, dynamic>()),
          ],
        ),
        const SizedBox(height: 16),
        CardBox(
          title: '存储用量',
          actions: [
            FilledButton.tonal(
              onPressed: _pullCapacity,
              child: Text(_capacity == null ? '读取' : '刷新'),
            ),
          ],
          children: [
            if (_capacity == null)
              const EmptyState('按「读取」算协议侧攒下的包样本、留样与 journal',
                  icon: Icons.sd_storage_outlined)
            else
              ..._capacityRows(_capacity!),
          ],
        ),
        const SizedBox(height: 8),
      ],
    );
  }

  Widget _service(String unit, Map<String, dynamic> b) {
    final s = Theme.of(context).colorScheme;
    final up = b['状态'] == 'active';
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 6),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Container(
                width: 32,
                height: 32,
                decoration: BoxDecoration(
                  color: s.primaryContainer,
                  borderRadius: BorderRadius.circular(Shape.md),
                ),
                child: Icon(Icons.dns_outlined, size: 17, color: s.onPrimaryContainer),
              ),
              const SizedBox(width: 10),
              Expanded(
                child: Text(_serviceName(unit),
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w500)),
              ),
              StatusPill(up ? '在跑' : '停了', level: up ? 'on' : 'err'),
            ],
          ),
          KvGrid(pairs: [
            ['状态', _stateText((b['状态'] ?? '').toString())],
            ['时长', _dur(((b['已活'] ?? 0) as num).toDouble())],
            ['内存', _size(((b['内存'] ?? 0) as num).toDouble())],
            ['进程', '${b['pid'] ?? '无'}'],
            ['重启', (b['重启'] ?? 0) == 0 ? '没重启过' : '${b['重启']} 次'],
            ['单元', unit.contains('@') ? '按号' : '常驻', unit],
          ]),
        ],
      ),
    );
  }

  Widget _account(Map<String, dynamic> b) {
    final online = b['在线'] == true;
    final healthy = b['健康'];
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 6),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              CircleAvatar(radius: 16, child: Text(_firstChar(b['昵称'] ?? b['uin']))),
              const SizedBox(width: 10),
              Expanded(
                child: Text(_nameUin(b['昵称'], b['uin']),
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w500)),
              ),
              StatusPill(online ? '在线' : (b['在线'] == false ? '离线' : '在线未知'),
                  level: online ? 'on' : (b['在线'] == false ? 'err' : '')),
              const SizedBox(width: 6),
              if (healthy == true)
                const StatusPill('通畅', level: 'on')
              else
                StatusPill(b['回话'] == '' || b['回话'] == null ? '没答健康' : '没回话',
                    level: 'warn'),
            ],
          ),
          KvGrid(pairs: [
            ['端口', '${b['端口'] ?? '—'}'],
            ['来源', '${b['消息源'] ?? '—'}'],
            ['级别', '${b['日志级别'] ?? '—'}'],
            ['收包', '${(b['计数'] is Map ? b['计数']['收包'] : 0) ?? 0}'],
            ['发包', '${(b['计数'] is Map ? b['计数']['发包'] : 0) ?? 0}'],
            ['收流', _size(((b['计数'] is Map ? (b['计数']['收到字节'] ?? 0) : 0) as num).toDouble())],
            ['时长', _dur(((b['已活'] ?? 0) as num).toDouble())],
            ['上收', b['距上次收包'] == null ? '—' : '${_dur((b['距上次收包'] as num).toDouble())}前'],
          ]),
        ],
      ),
    );
  }

  Widget _qqProc(Map<String, dynamic> b) {
    final injected = b['已注入'] == true;
    final running = b['载荷在跑'] == true;
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 6),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              CircleAvatar(radius: 16, child: Text(_firstChar(b['昵称'] ?? b['uin']))),
              const SizedBox(width: 10),
              Expanded(
                child: Text(_nameUin(b['昵称'], b['uin']),
                    style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w500)),
              ),
              StatusPill(!injected ? '未挂' : (running ? '在跑' : '已挂'),
                  level: !injected ? '' : (running ? 'on' : 'warn')),
            ],
          ),
          KvGrid(pairs: [
            ['进程', '${b['pid'] ?? ''}'],
            ['时长', _dur(((b['已活'] ?? 0) as num).toDouble())],
            ['内存', _size(((b['内存'] ?? 0) as num).toDouble())],
            ['配置', _pathText(b['配置根']), '${b['配置根'] ?? ''}'],
          ]),
        ],
      ),
    );
  }

  List<Widget> _capacityRows(Map<String, dynamic> d) {
    final items = ((d['项'] as List?) ?? const []).cast<Map>();
    return [
      for (final x in items)
        Padding(
          padding: const EdgeInsets.symmetric(vertical: 6),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  Expanded(
                    child: Text('${x['名'] ?? ''} | ${x['说明'] ?? ''}',
                        style:
                            const TextStyle(fontSize: 15, fontWeight: FontWeight.w500)),
                  ),
                  StatusPill(x['能清'] == true ? '能清' : '自清',
                      level: x['能清'] == true ? 'warn' : ''),
                ],
              ),
              KvGrid(pairs: [
                ['占盘', _size(((x['大小'] ?? 0) as num).toDouble())],
                ['份数', x['文件数'] == null || x['文件数'] == 0 ? '—' : '${x['文件数']} 个'],
                ['备注', '${x['备注'] ?? ''}'],
              ]),
            ],
          ),
        ),
      Padding(
        padding: const EdgeInsets.symmetric(vertical: 6),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text('合计 ${_size(((d['合计'] ?? 0) as num).toDouble())}',
                style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w500)),
            KvGrid(pairs: [
              ['时间', '${d['时间'] ?? ''}'],
            ]),
          ],
        ),
      ),
    ];
  }
}

// ---- 显示小工具（跟老面板 JS 同一套规则） ----

String _serviceName(String unit) => const {
          'persona-bridge-qq': 'QQ 桥',
          'persona-bridge-panel': '连接面板',
        }[unit] ??
        unit;

String _stateText(String code) => const {
          'active': '正常',
          'inactive': '已停',
          'failed': '失败',
          'activating': '启动',
          'deactivating': '停止',
          'reloading': '重载',
        }[code] ??
        (code.isEmpty ? '未知' : code);

String _size(double bytes) {
  if (bytes < 1024) return '${bytes.toInt()} B';
  if (bytes < 1024 * 1024) return '${(bytes / 1024).toStringAsFixed(1)} KB';
  if (bytes < 1024 * 1024 * 1024) return '${(bytes / 1048576).toStringAsFixed(1)} MB';
  return '${(bytes / 1073741824).toStringAsFixed(2)} GB';
}

String _dur(double secs) {
  if (secs < 60) return '${secs.toInt()} 秒';
  if (secs < 3600) return '${(secs / 60).toStringAsFixed(0)} 分钟';
  if (secs < 86400) {
    final h = (secs / 3600).floor();
    final m = ((secs % 3600) / 60).floor();
    return m == 0 ? '$h 小时' : '$h 小时 $m 分';
  }
  final d = (secs / 86400).floor();
  final h = ((secs % 86400) / 3600).floor();
  return h == 0 ? '$d 天' : '$d 天 $h 小时';
}

String _firstChar(dynamic name) {
  final t = (name ?? '').toString().trim();
  return t.isEmpty ? '?' : t.characters.first;
}

String _nameUin(dynamic name, dynamic uin) {
  final n = (name ?? '').toString().trim();
  final u = (uin ?? '').toString().trim();
  if (n.isNotEmpty && u.isNotEmpty && n != u) return '$n $u';
  return n.isNotEmpty ? n : (u.isEmpty ? '—' : u);
}

String _pathText(dynamic path) {
  final t = (path ?? '').toString();
  return t.isEmpty ? '没有' : '自定义';
}
