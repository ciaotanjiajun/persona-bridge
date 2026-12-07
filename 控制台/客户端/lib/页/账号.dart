/// 平台账号 | 一行一整个连接：平台/端口/投递/状态/能按的钮
///
/// 规矩（跟老面板一致，2026-11-24 用户定）：协议端只连接、不分人格，这一页是平的连接表。
/// 两套模型（老面板「活片/钮片」）：
///   QQ      注入模型 —— 没挂→〔注入〕/ 挂着没跑→〔启动载荷〕/ 跑着→〔卸载〕+ 自动注入开关
///   轮询类  协议端模型（哔哩哔哩/抖音不注进程）—— 「协议端在跑/停了」+ 自启开关，不摆注入钮
library;

import 'dart:async';

import 'package:flutter/material.dart';

import '../api.dart';
import '../main.dart' show Look;
import '../件.dart';
import '操作输出.dart';

class AccountsPage extends StatefulWidget {
  const AccountsPage({super.key, required this.look});
  final Look look;

  @override
  State<AccountsPage> createState() => _AccountsPageState();
}

class _AccountsPageState extends State<AccountsPage> {
  Map<String, dynamic>? _d; // /api/accounts 活状态（QQ 进程 + 注入态）
  List<dynamic>? _links; // /api/links 连接清单（端口/投递/来源在这里）
  Map<String, dynamic>? _procs; // /api/procs（协议端状态 + 自启名单 —— 轮询类号看这个）
  String? _err;
  int _sel = 0; // 宽屏 List-Detail 里选中的号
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
    final a = await PanelApi.accounts();
    final l = await PanelApi.links();
    final p = await PanelApi.procs();
    if (!mounted) return;
    setState(() {
      if (a['ok'] == false) {
        _err = (a['message'] ?? '读不到').toString();
      } else {
        _d = a;
        _err = null;
      }
      // /api/links：{links: [{平台, 账号: [...]}]} —— 端口/投递/来源/目录 都在这里
      if (l['ok'] != false && l['links'] is List) {
        _links = (l['links'] as List);
      }
      // /api/procs：{协议端: [{uin, 状态, 单元}], 自启名单: [[平台, uin]]}
      if (p['ok'] != false) _procs = p;
    });
  }

  @override
  Widget build(BuildContext context) {
    if (_err != null) {
      return ListView(padding: const EdgeInsets.all(16), children: [EmptyState('拉账号失败：$_err')]);
    }
    final d = _d;
    if (d == null) return const Center(child: CircularProgressIndicator());

    // 活状态表：uin → {pid, 已注入, 载荷在跑, 在跑, 自动注入, 自动注入暂停}
    final flat = ((d['accounts'] ?? []) as List).cast<Map>();
    final live = <String, Map<String, dynamic>>{};
    for (final a in flat) {
      live[(a['账号'] ?? '').toString()] = a.cast<String, dynamic>();
    }

    // 连接清单：分组 [{平台, 账号: [...]}]，每个号自带 端口/投递/来源/目录
    final links = _links ?? const [];
    final linkedUins = <String>{};
    // 扁平成一份号表（清单号 + 孤儿号），宽屏主从分栏用它当主列表
    final rows = <({String platform, Map<String, dynamic> a, Map<String, dynamic>? live, bool orphan})>[];
    for (final g in links.cast<Map>()) {
      for (final raw in ((g['账号'] ?? []) as List).cast<Map>()) {
        final a = raw.cast<String, dynamic>();
        final u = (a['账号'] ?? a['uin'] ?? '').toString();
        linkedUins.add(u);
        rows.add((platform: (g['平台'] ?? a['平台'] ?? '').toString(), a: a, live: live[u], orphan: false));
      }
    }
    for (final a in flat) {
      final u = (a['账号'] ?? '').toString();
      if (!linkedUins.contains(u)) {
        rows.add((platform: (a['平台'] ?? '').toString(), a: a.cast<String, dynamic>(), live: live[u], orphan: true));
      }
    }
    if (_sel >= rows.length) _sel = 0;

    // 宽屏 List-Detail 主从分栏（MD3 Expanded 档 840）：左号列表右详情卡；
    // 窄屏维持卡片流（一卡一号全展开）。断点跟插件扩展页一致。
    return LayoutBuilder(builder: (context, c) {
      if (c.maxWidth >= 840 && rows.isNotEmpty) {
        return Column(children: [
          _head(),
          Expanded(
            // crossAxisAlignment 必须是 start：Row 默认 center，右栏是
            // SingleChildScrollView（只占内容高度），会被垂直居中 ——
            // 详情卡就漂到整页中间，跟左栏的号列表错开一大截。
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
              SizedBox(width: 280, child: _masterList(rows)),
              const SizedBox(width: 16),
              Expanded(
                child: SingleChildScrollView(
                  padding: const EdgeInsets.symmetric(vertical: 12),
                  child: _detailCard(rows[_sel]),
                ),
              ),
              ],
            ),
          ),
        ]);
      }
      return _flow(rows, links, flat, linkedUins);
    });
  }

  /// 页面头：标题 + 登录 / 清残留通道
  Widget _head() => Padding(
        padding: const EdgeInsets.fromLTRB(16, 16, 16, 0),
        child: Row(
          children: [
            const Expanded(
              child: Text('平台账号',
                  style: TextStyle(fontSize: 18, fontWeight: FontWeight.w500)),
            ),
            FilledButton.icon(
              onPressed: _addAccount,
              icon: const Icon(Icons.login, size: 18),
              label: const Text('登录'),
            ),
            const SizedBox(width: 8),
            TextButton(onPressed: _cleanChannels, child: const Text('清残留通道')),
          ],
        ),
      );

  /// 宽屏左栏：号列表（一行一号，InkWell 自带悬停/Tab 焦点）
  Widget _masterList(
      List<({String platform, Map<String, dynamic> a, Map<String, dynamic>? live, bool orphan})> rows) {
    final s = Theme.of(context).colorScheme;
    return ListView.builder(
      // 顶跟右栏详情同起（12）：一个 16 一个 12 会错开一截，看着像没对齐
      padding: const EdgeInsets.symmetric(vertical: 12),
      itemCount: rows.length,
      itemBuilder: (context, i) {
        final r = rows[i];
        final u = (r.a['账号'] ?? r.a['uin'] ?? '').toString();
        final sel = i == _sel;
        return InkWell(
          borderRadius: BorderRadius.circular(16),
          onTap: () => setState(() => _sel = i),
          child: Container(
            padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
            decoration: BoxDecoration(
              color: sel ? s.secondaryContainer : null,
              borderRadius: BorderRadius.circular(16),
            ),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text('${r.a['昵称'] ?? ''}'.isEmpty ? u : '${r.a['昵称']}',
                  style: TextStyle(
                      fontSize: 13,
                      fontWeight: sel ? FontWeight.w600 : FontWeight.w400,
                      color: sel ? s.onSecondaryContainer : s.onSurface)),
              Text('${r.platform} · $u',
                  style: TextStyle(
                      fontSize: 11,
                      color: sel ? s.onSecondaryContainer : s.outline)),
            ]),
          ),
        );
      },
    );
  }

  /// 宽屏右栏：选中号的详情（同一张账号卡）
  Widget _detailCard(
      ({String platform, Map<String, dynamic> a, Map<String, dynamic>? live, bool orphan}) r) {
    return r.orphan ? _orphanCard(r.a) : _accountCard(r.platform, r.a, r.live);
  }

  /// 窄屏：卡片流（一卡一号，全展开）
  Widget _flow(
      List<({String platform, Map<String, dynamic> a, Map<String, dynamic>? live, bool orphan})> rows,
      List<dynamic> links,
      List<Map> flat,
      Set<String> linkedUins) {
    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        Row(
          children: [
            const Expanded(
              child: Text('平台账号',
                  style: TextStyle(fontSize: 18, fontWeight: FontWeight.w500)),
            ),
            FilledButton.icon(
              onPressed: _addAccount,
              icon: const Icon(Icons.login, size: 18),
              label: const Text('登录'),
            ),
            const SizedBox(width: 8),
            TextButton(onPressed: _cleanChannels, child: const Text('清残留通道')),
          ],
        ),
        const SizedBox(height: 14),
        if (rows.isEmpty)
          const EmptyState('连接这边还没有号')
        else
          for (final r in rows)
            Padding(
              padding: const EdgeInsets.only(bottom: 12),
              child: _detailCard(r),
            ),
        const SizedBox(height: 8),
      ],
    );
  }

  /// 一行账号卡。links 给端口/投递/来源/目录，accounts 给 pid/已注入/载荷在跑。
  ///
  /// 两套模型（老面板「活片/钮片」的规矩，B 站号不注进程）：
  ///   QQ（能注入）      → 未挂〔注入〕/ 已挂〔启动载荷〕/ 在跑〔卸载〕+ 自动注入开关
  ///   轮询类（哔哩哔哩/抖音）→ 活不活只看协议端：「协议端在跑/停了」+ 自启开关，**不摆注入钮**
  Widget _accountCard(String platform, Map<String, dynamic> link, Map<String, dynamic>? live) {
    final s = Theme.of(context).colorScheme;
    final u = (link['账号'] ?? link['uin'] ?? '').toString();
    final nickname = (link['昵称'] ?? '').toString();
    final isQQ = platform == 'QQ';
    // 来源是嵌套对象：{键, 名, 一句话, 在听, pid}，拿「名」
    final srcObj = link['来源'];
    final srcName = srcObj is Map ? (srcObj['名'] ?? srcObj['键'] ?? '').toString() : (link['来源'] ?? '').toString();
    final dir = (link['目录'] ?? '').toString();

    // 状态药丸 + 按钮：按平台分两套
    final Widget pill;
    final List<Widget> actions = [];
    final String kvPidLabel;
    final String kvPidValue;

    // 协议端（这个号对应的 systemd 单元）：启停/重启 走 /api/proc
    final ep = _endpointOf(u);
    final epUp = (ep?['状态'] ?? '') == 'active';

    if (isQQ) {
      final pid = live?['pid'];
      final attached = live?['已注入'] == true;
      final running = live?['载荷在跑'] != false;
      kvPidLabel = 'pid';
      kvPidValue = pid == null ? '—' : '$pid';
      if (live == null) {
        // 没有这个号的 QQ 进程：老面板画「没在跑」+ 灰按钮 + 一句为什么
        pill = const StatusPill('没在跑', level: 'warn');
        actions.add(FilledButton.icon(
          onPressed: null,
          icon: const Icon(Icons.play_arrow, size: 18),
          label: const Text('启动载荷'),
        ));
        actions.add(Text('未检测到该账号的 QQ 进程',
            style: TextStyle(fontSize: 11, color: s.onSurfaceVariant)));
      } else {
        pill = StatusPill(!attached ? '未挂' : (running ? '在跑' : '已挂'),
            level: !attached ? '' : (running ? 'on' : 'warn'));
        if (attached && !running) {
          actions.add(FilledButton.icon(
            onPressed: () async {
              final r = await PanelApi.start(pid);
              out.value = '启动载荷 $u：${r['输出'] ?? r['message'] ?? ''}';
              _pull();
            },
            icon: const Icon(Icons.play_arrow, size: 18),
            label: const Text('启动载荷'),
          ));
        } else if (attached && running) {
          actions.add(OutlinedButton(
            onPressed: () async {
              final r = await PanelApi.unload(pid);
              out.value = '卸载 $u：${r['输出'] ?? r['message'] ?? ''}';
              _pull();
            },
            child: const Text('卸载'),
          ));
        } else {
          actions.add(FilledButton.icon(
            onPressed: () async {
              final r = await PanelApi.inject('$pid', u, platform);
              out.value = '注入 $u：${r['输出'] ?? r['message'] ?? ''}';
              _pull();
            },
            icon: const Icon(Icons.arrow_downward, size: 18),
            label: const Text('注入'),
          ));
        }
        actions.add(_autoInjectChip(live));
      }
    } else {
      // 轮询类（哔哩哔哩/抖音）：不注进程，活着与否只看协议端（老面板原话）
      kvPidLabel = '单元';
      kvPidValue = ep == null ? '—' : '${ep['单元'] ?? '—'}';
      if (ep == null) {
        pill = const StatusPill('没有配置', level: 'warn');
      } else if (epUp) {
        pill = const StatusPill('协议端在跑', level: 'on');
      } else {
        pill = const StatusPill('协议端停了', level: 'warn');
      }
      actions.add(_autoStartChip(platform, u));
    }

    // 协议端启停（老面板每个号都有这一组，之前搬 Flutter 时漏了）
    if (ep == null) {
      actions.add(OutlinedButton(
        onPressed: () => _procAction('启动', u),
        child: const Text('启动协议端'),
      ));
    } else if (epUp) {
      actions.add(OutlinedButton(
        onPressed: () => _procAction('重启', u),
        child: const Text('重启协议端'),
      ));
      actions.add(OutlinedButton(
        onPressed: () => _procAction('停止', u),
        child: const Text('停止协议端'),
      ));
    } else {
      actions.add(FilledButton.icon(
        onPressed: () => _procAction('启动', u),
        icon: const Icon(Icons.power_settings_new, size: 18),
        label: const Text('启动协议端'),
      ));
    }

    return Container(
      margin: const EdgeInsets.only(bottom: 10),
      padding: const EdgeInsets.fromLTRB(16, 14, 16, 14),
      decoration: BoxDecoration(
        color: s.surfaceContainer,
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: s.outlineVariant.withValues(alpha: 0.35)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          // 头一行只放：头像 + 名号 + 状态药丸。按钮别挤这一行 ——
          // 窗口一窄药丸/按钮就把名字压歪，整行看着就是「错位」。
          Row(
            children: [
              CircleAvatar(radius: 20, child: Text(_firstChar(nickname.isEmpty ? u : nickname))),
              const SizedBox(width: 10),
              // 名字和状态药丸必须在同一行、紧挨着（名字 Flexible 收窄，药丸紧跟），
              // 别把名字块 Expanded 掉 —— 那样药丸会被顶到卡片最右边，看着跟名字断开。
              // 副标题另起一行，仍是整行宽。
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      children: [
                        Flexible(
                          child: Text(_nameUin(nickname, u),
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                              style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w500)),
                        ),
                        const SizedBox(width: 8),
                        pill,
                      ],
                    ),
                    const SizedBox(height: 2),
                    Text('平台 $platform · 端口 ${link['端口'] ?? '—'} · 投递 ${link['投递'] ?? 'off'}',
                        style: TextStyle(
                            fontSize: 13,
                            color: s.onSurfaceVariant,
                            fontFeatures: const [FontFeature.tabularFigures()])),
                    if (dir.isNotEmpty) ...[
                      const SizedBox(height: 1),
                      Text(_shortPath(dir),
                          style: TextStyle(fontSize: 11, color: s.onSurfaceVariant.withValues(alpha: 0.7))),
                    ],
                  ],
                ),
              ),
            ],
          ),
          const SizedBox(height: 10),
          // 动作单独一行：窄了换行也不动头部
          Wrap(
            spacing: 8,
            runSpacing: 8,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              ...actions,
              IconButton(
                tooltip: '这个号的参数（端口 / 投递 / 令牌）',
                onPressed: () => _accountParams(platform, u),
                icon: const Icon(Icons.tune, size: 20),
              ),
            ],
          ),
          const SizedBox(height: 6),
          KvGrid(pairs: [
            ['端口', '${link['端口'] ?? '—'}'],
            ['来源', srcName.isEmpty ? '—' : srcName],
            ['投递', '${link['投递'] ?? 'off'}'],
            [kvPidLabel, kvPidValue],
            // 协议端（systemd 单元）状态也摆出来：只看载荷看不出协议端死没死
            if (ep != null) ['协议端', '${ep['单元'] ?? ''} · ${_stateText('${ep['状态'] ?? ''}')}'],
          ]),
        ],
      ),
    );
  }

  /// /api/procs 的「协议端」里找这个号：{uin, 端口, 单元, 平台, 状态}
  /// 协议端启停：停止要问一句（停了就不回消息），动作结果写到「操作输出」。
  Future<void> _procAction(String action, String uin) async {
    if (action == '停止') {
      final ok = await showDialog<bool>(
        context: context,
        builder: (c) => AlertDialog(
          title: const Text('停止协议端'),
          content: const Text('停掉之后这个号就不回消息了，直到你再点启动。继续？'),
          actions: [
            TextButton(onPressed: () => Navigator.pop(c, false), child: const Text('算了')),
            FilledButton(onPressed: () => Navigator.pop(c, true), child: const Text('停止')),
          ],
        ),
      );
      if (ok != true) return;
    }
    final r = await PanelApi.procAction(action, uin);
    out.value = '$action协议端 $uin：${r['输出'] ?? r['message'] ?? ''}';
    _pull();
  }

  String _stateText(String code) => const {
        'active': '正常',
        'inactive': '已停',
        'failed': '失败',
        'activating': '启动中',
        'deactivating': '停止中',
        'reloading': '重载中',
      }[code] ??
      (code.isEmpty ? '未知' : code);

  Map<String, dynamic>? _endpointOf(String uin) {
    final list = ((_procs?['协议端'] ?? const []) as List).cast<Map>();
    for (final ep in list) {
      if ((ep['uin'] ?? '').toString() == uin) return ep.cast<String, dynamic>();
    }
    return null;
  }

  /// QQ 的「自动注入」开关：开/关，手按过卸载则显示「已暂停」（点了只恢复，不立刻挂）
  Widget _autoInjectChip(Map<String, dynamic> live) {
    final u = (live['账号'] ?? '').toString();
    final on = live['自动注入'] == true;
    final paused = live['自动注入暂停'] == true;
    if (on && paused) {
      return ActionChip(
        avatar: const Icon(Icons.pause_circle_outline, size: 16),
        label: const Text('自动注入 已暂停'),
        onPressed: () async {
          final r = await PanelApi.resumeAuto(live['pid'], u);
          out.value = '恢复自动 $u：${r['输出'] ?? r['message'] ?? ''}';
          _pull();
        },
      );
    }
    return ActionChip(
      avatar: Icon(on ? Icons.check_circle_outline : Icons.remove_circle_outline, size: 16),
      label: Text('自动注入 ${on ? '开' : '关'}'),
      onPressed: () async {
        final r = await PanelApi.autoInject(u, !on);
        out.value = '自动注入 $u：${r['输出'] ?? r['message'] ?? ''}';
        _pull();
      },
    );
  }

  /// 轮询类的「自启」开关（开机拉起协议端）：读 /api/procs 的 自启名单
  Widget _autoStartChip(String platform, String uin) {
    final list = ((_procs?['自启名单'] ?? const []) as List);
    final on = list.any((x) => x is List && x.length >= 2 && x[0] == platform && '${x[1]}' == uin);
    return ActionChip(
      avatar: Icon(on ? Icons.check_circle_outline : Icons.remove_circle_outline, size: 16),
      label: Text('自启 ${on ? '开' : '关'}'),
      onPressed: () async {
        final r = await PanelApi.autoStart(platform, uin, !on);
        out.value = '自启 $uin：${r['输出'] ?? r['message'] ?? ''}';
        _pull();
      },
    );
  }

  /// 孤儿号：跑着但连接清单没登记 —— 按钮是「登记并注入」。
  Widget _orphanCard(Map<String, dynamic> a) {
    final s = Theme.of(context).colorScheme;
    final u = (a['账号'] ?? '').toString();
    final nickname = (a['昵称'] ?? '').toString();
    final pid = a['pid'];
    final platform = (a['平台'] ?? 'QQ').toString();
    return Container(
      margin: const EdgeInsets.only(bottom: 10),
      padding: const EdgeInsets.fromLTRB(16, 14, 16, 14),
      decoration: BoxDecoration(
        color: s.surfaceContainer,
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: s.outlineVariant.withValues(alpha: 0.35)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              CircleAvatar(radius: 20, child: Text(_firstChar(nickname.isEmpty ? u : nickname))),
              const SizedBox(width: 10),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      children: [
                        Flexible(
                          child: Text(_nameUin(nickname, u),
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                              style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w500)),
                        ),
                        const SizedBox(width: 8),
                        const StatusPill('未登记', level: 'warn'),
                      ],
                    ),
                    const SizedBox(height: 2),
                    Text('平台 $platform · pid ${pid ?? '—'} · 这个号连接这边还没有登记',
                        style: TextStyle(fontSize: 13, color: s.onSurfaceVariant)),
                  ],
                ),
              ),
            ],
          ),
          const SizedBox(height: 10),
          Wrap(spacing: 8, runSpacing: 8, children: [
            FilledButton.icon(
              onPressed: pid == null
                  ? null
                  : () async {
                      final r1 = await PanelApi.registerAccount(platform, u);
                      out.value = '登记 $u：${r1['输出'] ?? r1['message'] ?? ''}';
                      final r2 = await PanelApi.inject('$pid', u, platform);
                      out.value = '注入 $u：${r2['输出'] ?? r2['message'] ?? ''}';
                      _pull();
                    },
              icon: const Icon(Icons.arrow_downward, size: 18),
              label: const Text('登记并注入'),
            ),
          ]),
        ],
      ),
    );
  }

  Future<void> _addAccount() async {
    final ctrl = TextEditingController();
    String platform = 'QQ';
    final ok = await showDialog<bool>(
      context: context,
      builder: (c) => Padding(
        // 键盘弹出防遮挡：软键盘弹出时让弹层上浮，内容可滚
        padding: EdgeInsets.only(bottom: MediaQuery.of(c).viewInsets.bottom),
        child: AlertDialog(
        title: const Text('加一个号'),
        content: StatefulBuilder(
          builder: (c, set) => SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                TextField(
                  controller: ctrl,
                  decoration: const InputDecoration(labelText: '号（纯数字，号本身就是 uin）'),
                ),
                const SizedBox(height: 12),
                Seg<String>(
                  segments: const [
                    ButtonSegment(value: 'QQ', label: Text('QQ')),
                    ButtonSegment(value: '哔哩哔哩', label: Text('哔哩哔哩')),
                    ButtonSegment(value: '抖音', label: Text('抖音')),
                  ],
                  selected: {platform},
                  onSelectionChanged: (s) => set(() => platform = s.first),
                ),
              ],
            ),
          ),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(c, false), child: const Text('取消')),
          FilledButton(onPressed: () => Navigator.pop(c, true), child: const Text('创建')),
        ],
        ),
      ),
    );
    if (ok != true || !mounted) return;
    final r = await PanelApi.newAccount(ctrl.text.trim(), platform, 'off');
    out.value = '建号：${r['输出'] ?? r['message'] ?? ''}';
    _pull();
  }

  Future<void> _accountParams(String platform, String uin) async {
    await showDialog<void>(
      context: context,
      builder: (c) => AlertDialog(
        title: Text('参数 · $uin'),
        content: Text('端口 / 投递 / 令牌 的编辑在这一层（服务端 /api/config）。\n平台 $platform'),
        actions: [
          FilledButton(onPressed: () => Navigator.pop(c), child: const Text('完成')),
        ],
      ),
    );
  }

  Future<void> _cleanChannels() async {
    final r = await PanelApi.post('/api/clean-channels', {});
    out.value = '清残留通道：${r['输出'] ?? r['message'] ?? ''}';
  }
}

String _firstChar(dynamic name) {
  final text = (name ?? '').toString().trim();
  return text.isEmpty ? '?' : text.characters.first;
}

/// 长路径只留 Bot 下面那段：「连接/账号/QQ/1508472365」比整条 /home/... 好认。
String _shortPath(String path) {
  const marker = '/Bot/';
  final i = path.indexOf(marker);
  return i >= 0 ? path.substring(i + marker.length) : path;
}

String _nameUin(dynamic name, dynamic uin) {
  final n = (name ?? '').toString().trim();
  final u = (uin ?? '').toString().trim();
  if (n.isNotEmpty && u.isNotEmpty && n != u) return '$n $u';
  return n.isNotEmpty ? n : (u.isEmpty ? '—' : u);
}
