/* 桥接引导.js —— 在 QQ 进程里挂消息监听器，把「QQ 解析好的消息」落到文件

用法：python3 构建/桥接调用.py -f 载荷层/桥接引导.js

为什么这么做：字节解析这条路要自己逆 Elem 的每一个新字段（16/37/45/53 全是这么挖的），
腾讯一加字段就得重来。而从 jsapi 拿到的消息里，`elements` 已经是解析好的数组：

    {"msgId":"...","msgSeq":"2262","chatType":1,"msgTime":"...",
     "elements":[{"elementType":1,"textElement":{"content":"AAA","atType":0}}]}

所以主路径换成这里：listener 收到什么就原样写进 bridge-events.jsonl，
外面（编解码/桥接转换.py）再翻成 OneBot 事件。字节解析降级成兜底。

注意：本文件执行完就返回，但挂上去的 listener 会一直在（同一个 JS 上下文）。
*/

(function () {
  var 目录 = dir;                       // 由管道注入：QQHOOK_RUNTIME_DIR
  var 出口 = path.join(目录, 'bridge-events.jsonl');

  if (!globalThis.__qh取会话) {
    globalThis.__qh取会话 = function () {
      if (globalThis.__qhS) return globalThis.__qhS;
      var 试 = [];
      try {
        var W = globalThis.__qhW ||
          (globalThis.__qhW = E.NodeIQQNTStartupSessionWrapper.create());
        var ids = W.getSessionIdList();
        if (ids && ids.get && ids.get('nt')) 试.push(ids.get('nt'));
      } catch (e) { }
      for (var i = 1; i <= 12; i++) 试.push('nt_' + i);   // create() 会造空壳，得自己认
      for (var k = 0; k < 试.length; k++) {
        var t = null;
        try { t = E.NodeIQQNTWrapperSession.getNTWrapperSession(试[k]); } catch (e) { continue; }
        if (!t) continue;
        try {
          if (t.getMsgService()) {
            globalThis.__qhS = t;
            globalThis.__qhSid = 试[k];
            return t;
          }
        } catch (e) { }
      }
      return null;
    };
  }

  var S = globalThis.__qh取会话();
  if (!S) return 'ERR 拿不到正在跑的 session';

  var 写一条 = function (类, 数据) {
    try {
      fs.appendFileSync(出口, JSON.stringify({ 类: 类, 时间: Date.now(), 数据: 数据 }) + '\n');
    } catch (e) {
      try { log('[桥接] 写失败 ' + e); } catch (e2) { }
    }
  };

  // QQ 会按需回调这些方法；没实现的回调会抛错，所以给全一组空实现。
  var 监听器 = {
    onRecvMsg: function (列表) {
      (列表 || []).forEach(function (m) { 写一条('msg', m); });
    },
    onRecvMsgUpdate: function () { },
    onMsgInfoListUpdate: function () { },
    onMsgDel: function (列表) { 写一条('del', 列表); },
    onMsgEventListUpdate: function () { },
    onMsgSettingUpdate: function () { },
    onFirstViewGroupGapListUpdate: function () { },
    onGroupMsgMaskUpdate: function () { },
    onMsgEmojiLikesListUpdate: function () { },
    onSendMsg: function () { },
    onAddSendMsg: function () { }
  };

  // 回调收集：QQ 的这些 API 大都是「发起 + 回调给结果」的（getGroupList、
  // getAllMemberList、getMultiMsg…），返回值是个空对象。所以把回调也落盘，
  // 外面（编解码/桥接转换.py 的 _桥接请求）去文件里等结果。
  var 回调口 = path.join(目录, 'bridge-callbacks.jsonl');
  var 写回调 = function (名, 数据) {
    try {
      fs.appendFileSync(回调口, JSON.stringify({ 回调: 名, 时间: Date.now(), 数据: 数据 }) + '\n');
    } catch (e) { }
  };
  globalThis.__qh写回调 = 写回调;

  if (!globalThis.__qh已挂) {
    S.getMsgService().addKernelMsgListener(监听器);
    globalThis.__qh已挂 = true;
  }

  if (!globalThis.__qh群已挂) {
    var 群监听 = {
      onGroupListUpdate: function (类型, 列表) { 写回调('群列表', { 类型: 类型, 列表: 列表 }); },
      onGroupListChanged: function (列表) { 写回调('群列表', { 类型: 0, 列表: 列表 }); },
      onMemberListChange: function (载荷) { 写回调('成员列表', 载荷); },
      onMemberInfoChange: function (载荷) { 写回调('成员信息', 载荷); },
      onGroupDetailInfoChange: function (载荷) { 写回调('群详情', 载荷); },
      onGroupExtListUpdate: function (载荷) { 写回调('群扩展', 载荷); },
      onGroupNotReachRealLimit: function () { },
      onGroupListUpdateForMqq: function () { }
    };
    try { S.getGroupService().addKernelGroupListener(群监听); globalThis.__qh群已挂 = true; } catch (e) { log('[桥接] 群监听挂不上 ' + e); }
  }

  if (!globalThis.__qh好友已挂) {
    // 好友/资料的回调名是从 wrapper.node 里翻出来的：onBuddyListChangedV2 / onProfileSimpleChanged
    var 好友监听 = {
      onBuddyListChangedV2: function (载荷) { 写回调('好友列表', 载荷); },
      onBuddyListChanged: function (载荷) { 写回调('好友列表', 载荷); },
      onBuddyReqChange: function (载荷) { 写回调('好友申请', 载荷); },
      onBuddyInfoChange: function (载荷) { 写回调('好友信息', 载荷); },
      onProfileSimpleChanged: function (载荷) { 写回调('资料', 载荷); },
      onProfileInfoChanged: function (载荷) { 写回调('资料', 载荷); },
      onSelfStatusChanged: function () { },
      onMemberInfoChange: function () { },
      onDoubtBuddyReqChange: function (载荷) { 写回调('陌生人申请', 载荷); },
      onAddBuddyNeedVerify: function () { },
      onBlockChanged: function () { },
      onRobotListChange: function () { },
      onSmartInfosChanged: function () { }
    };
    // 两个服务用**两个独立对象**：N-API 的 listener 往往按对象的方法集分流，
    // 共用一个对象会串味（上次 getBuddyList 触发的是 onProfileSimpleChanged 就是这个原因）。
    var 好友专属 = {
      onBuddyListChangedV2: function (载荷) { 写回调('好友列表', 载荷); },
      onBuddyListChanged: function (载荷) { 写回调('好友列表', 载荷); },
      onBuddyReqChange: function (载荷) { 写回调('好友申请', 载荷); },
      onBuddyInfoChange: function (载荷) { 写回调('好友信息', 载荷); },
      onDoubtBuddyReqChange: function (载荷) { 写回调('陌生人申请', 载荷); },
      onBlockChanged: function () { },
      onRobotListChange: function () { },
      onSmartInfosChanged: function (载荷) { 写回调('好友信息', 载荷); },
      onAddBuddyNeedVerify: function () { },
      onBuddyCategoryChanged: function (载荷) { 写回调('好友分组', 载荷); }
    };
    var 资料专属 = {
      onProfileSimpleChanged: function (载荷) { 写回调('资料', 载荷); },
      onProfileInfoChanged: function (载荷) { 写回调('资料', 载荷); },
      onSelfStatusChanged: function (载荷) { 写回调('自身状态', 载荷); },
      onStatusUpdate: function () { },
      onProfileDetailInfoChanged: function (载荷) { 写回调('资料详情', 载荷); },
      onStrangerRemarkChanged: function (载荷) { 写回调('陌生人备注', 载荷); }
    };
    try {
      S.getBuddyService().addKernelBuddyListener(好友专属);
      log('[桥接] 好友监听已挂');
    } catch (e) { log('[桥接] 好友监听挂不上 ' + e); }
    try {
      S.getProfileService().addKernelProfileListener(资料专属);
      log('[桥接] 资料监听已挂');
    } catch (e) { log('[桥接] 资料监听挂不上 ' + e); }
    globalThis.__qh好友已挂 = true;
  }
  log('[桥接] 监听器就绪 session=' + globalThis.__qhSid
      + ' 消息=' + (globalThis.__qh已挂 ? 1 : 0)
      + ' 群=' + (globalThis.__qh群已挂 ? 1 : 0)
      + ' 好友=' + (globalThis.__qh好友已挂 ? 1 : 0));
  return '监听器已挂上 session=' + globalThis.__qhSid;
})()
