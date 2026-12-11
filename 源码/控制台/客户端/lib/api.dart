/// 面板 API 客户端 | 连接控制台（persona-bridge 面板）
///
/// 跟以前那份 前端/统一.js 一样：
///   · 同源请求（页面由服务端 :8000 自己发出来，跨不到别的域）
///   · 远程访问才要牌：URL 里 `?令牌=…` / `?token=…` 取一次，之后每条请求自动带
///     `X-Console-Token` 头 —— 本机访问永远不要牌。
/// 所有端点都是 JSON；POST 的请求体也是 JSON。
///
/// 注意：Dart 的标识符只收 ASCII（中文进标识符会被 analyzer 打死），
/// 所以标识符一律英文、注释与界面文案一律中文 —— 阅读体验靠注释撑。
library;

import 'dart:convert';

import 'package:http/http.dart' as http;

class PanelApi {
  PanelApi._();

  /// 同源。`flutter run` 单端调试时可临时指到 `http://127.0.0.1:8000`。
  static String baseUrl = '';

  static String _token = '';

  /// 从 URL 取一次牌（页面刚进来时调用）。
  static void loadToken() {
    final q = Uri.base.queryParameters;
    _token = (q['令牌'] ?? q['token'] ?? '').trim();
  }

  static Map<String, String> _headers() => {
        if (_token.isNotEmpty) 'X-Console-Token': _token,
        'Accept': 'application/json',
      };

  static Uri _uri(String path, [Map<String, String>? query]) =>
      Uri.parse(baseUrl.isEmpty ? path : baseUrl + path).replace(queryParameters: query);

  /// GET 一个 JSON 端点。网络/解析错误不抛，统一回 `{'ok': false, 'message': …}` ——
  /// 界面上每一格自己决定怎么显示错，不要让一个端点挂掉掀翻整页。
  static Future<Map<String, dynamic>> get(String path,
      [Map<String, String>? query]) async {
    try {
      final r = await http
          .get(_uri(path, query), headers: _headers())
          .timeout(const Duration(seconds: 8));
      return _decode(r);
    } catch (e) {
      return {'ok': false, 'message': '$e'};
    }
  }

  /// POST JSON。
  static Future<Map<String, dynamic>> post(String path,
      [Map<String, dynamic>? body]) async {
    try {
      final r = await http
          .post(_uri(path),
              headers: {..._headers(), 'Content-Type': 'application/json'},
              body: jsonEncode(body ?? const {}))
          .timeout(const Duration(seconds: 30));
      return _decode(r);
    } catch (e) {
      return {'ok': false, 'message': '$e'};
    }
  }

  static Map<String, dynamic> _decode(http.Response r) {
    try {
      final o = jsonDecode(utf8.decode(r.bodyBytes));
      if (o is Map<String, dynamic>) return o;
      return {'ok': false, 'message': '回包不是 JSON 对象'};
    } catch (e) {
      return {'ok': false, 'message': '回包解析不了：$e'};
    }
  }

  // ---- 各页用到的端点，薄薄一层，参数对齐老前端 ----

  static Future<Map<String, dynamic>> overview() => get('/api/overview');
  static Future<Map<String, dynamic>> accounts() => get('/api/accounts');

  /// 连接清单：每个号的端口 / 投递 / token / 来源 / 目录 —— 老前端画连接行用的就是这份。
  static Future<Map<String, dynamic>> links() => get('/api/links');

  static Future<Map<String, dynamic>> procs() => get('/api/procs');

  /// 协议端启停：动作 = 启动 / 停止 / 重启，带 uin 定位是哪个号。
  /// 老面板同一套（POST /api/proc）。
  static Future<Map<String, dynamic>> procAction(String action, String uin) =>
      post('/api/proc', {'动作': action, 'uin': uin});
  static Future<Map<String, dynamic>> clean() => get('/api/clean');
  static Future<Map<String, dynamic>> config() => get('/api/config');
  static Future<Map<String, dynamic>> saveConfig(Map<String, dynamic> form) =>
      post('/api/config', form);
  static Future<Map<String, dynamic>> monet() => get('/api/monet');
  static Future<Map<String, dynamic>> build() => get('/api/build');
  static Future<Map<String, dynamic>> visit() => get('/api/访问');
  static Future<Map<String, dynamic>> newAccount(String uin, String platform, String deliver) =>
      post('/api/new-role', {'账号': uin, '平台': platform, '投递': deliver});

  static Future<Map<String, dynamic>> logs({
    String src = '协议端',
    int lines = 300,
    String uin = '',
    String plat = '全部',
  }) {
    // uin 空＝全部号：**不带这个参数**。服务端见「uin」在不在分两种源表 ——
    // 空串也带着它，源表就被收窄成逐号那几路，「来源」筛选只剩一项可切。
    final q = {'源': src, '行数': '$lines', '平台': plat};
    if (uin.isNotEmpty) q['uin'] = uin;
    return get('/api/logs', q);
  }

  static Future<Map<String, dynamic>> logLevel() => get('/api/logs/level');

  static Future<Map<String, dynamic>> deleteAccount(String uin) =>
      post('/api/delete-account', {'uin': uin});
  static Future<Map<String, dynamic>> stopProtocol(String uin) =>
      post('/api/stop-protocol', {'uin': uin});
  static Future<Map<String, dynamic>> unload(dynamic pid) => post('/api/unload', {'pid': pid});
  static Future<Map<String, dynamic>> start(dynamic pid) => post('/api/start', {'pid': pid});
  static Future<Map<String, dynamic>> inject(String pid, String uin, String platform) =>
      post('/api/inject', {'pid': pid, 'uin': uin, '平台': platform});

  /// 登记并注入：先建一份账号信息.yaml（端口/令牌自动），再把载荷挂上。
  static Future<Map<String, dynamic>> registerAccount(String platform, String uin) =>
      post('/api/new-account', {'平台': platform, '账号': [uin]});

  /// 轮询类（哔哩哔哩/抖音）协议端开机自启：{平台, 账号, 开}
  static Future<Map<String, dynamic>> autoStart(String platform, String uin, bool on) =>
      post('/api/auto-start', {'平台': platform, '账号': uin, '开': on});

  /// QQ 自动注入开关：{uin, 开}
  static Future<Map<String, dynamic>> autoInject(String uin, bool on) =>
      post('/api/auto-inject', {'uin': uin, '开': on});

  /// 手按过卸载后恢复自动注入：{pid, uin}
  static Future<Map<String, dynamic>> resumeAuto(dynamic pid, String uin) =>
      post('/api/resume-auto', {'pid': pid, 'uin': uin});
}
