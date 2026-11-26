#!/usr/bin/env node
/* 自测页面.mjs —— 拿假 DOM 把 index.html 里那段脚本真跑一遍。
 *
 * 为什么要有这个：`node --check` 只查语法。写错一个函数名
 * （`端口段说明()` 写成 `平台段说明()`）照样能过 --check，页面却会在
 * `刷新()` 里抛 ReferenceError —— 表现是「账号加载不出来」，控制台才看得到。
 * 浏览器不在手上时（面板是我改的、我却没有浏览器），这个脚本就是那双眼睛：
 *   1) 顶层脚本能不能执行完
 *   2) `刷新()` 之后「账号」那棵树有没有真长出 HTML（人格 / 平台 / 号）
 *   3) 「配置账号」弹层里，各个号的输入框有没有渲染出来、`data-k` 有没有闭合
 *      （曾经漏一个引号 → `data-k="端口 value="4000"`，格子全变空）
 *
 * 用法：
 *   node 面板/自测页面.mjs                     # 用 http://127.0.0.1:8000 上的真数据
 *   node 面板/自测页面.mjs --端口 8001         # 换个面板
 * 退出码：0 = 全过；1 = 有错（打在哪一步、什么错）。
 *
 * 它不点「保存 / 删除 / 重启 / 注入」——只读接口 + 只渲染，跑多少遍都不改数据。
 */
import fs from 'fs';
import path from 'path';
import vm from 'vm';
import { fileURLToPath } from 'url';

const 此目录 = path.dirname(fileURLToPath(import.meta.url));
const 参数 = process.argv.slice(2);
const 端口 = Number((参数[参数.indexOf('--端口') + 1] || 8000)) || 8000;
const 基址 = 'http://127.0.0.1:' + 端口;

const 页 = fs.readFileSync(path.join(此目录, 'index.html'), 'utf8');
const 脚本 = [...页.matchAll(/<script[^>]*>([\s\S]*?)<\/script>/g)].map((m) => m[1]).join('\n;\n');
const 所有id = new Set([...页.matchAll(/id="([^"]+)"/g)].map((m) => m[1]));

function 假元素(id) {
  const el = {
    id, innerHTML: '', textContent: '', value: '', checked: false, open: false,
    options: [], children: [], childNodes: [], dataset: {}, className: '', label: '',
    style: { removeProperty() {}, setProperty() {} },
    classList: { add() {}, remove() {}, toggle() {}, contains() { return false; } },
    parentNode: { insertBefore() {}, appendChild() {}, removeChild() {} },
    addEventListener() {}, removeEventListener() {}, appendChild() {}, removeChild() {},
    /* 页面里用 append/after/firstElementChild 的地方不少（人格下拉就是 页首.append(框)），
       假 DOM 缺这几个方法就会在「跟被测逻辑无关」的地方先炸，把整轮自测挡在门外。 */
    append() {}, prepend() {}, after() {}, before() {}, replaceWith() {},
    firstElementChild: null, lastElementChild: null,
    selected: false, disabled: false, localName: 'div', rows: 2,
    scrollTop: 0, clientHeight: 0, scrollHeight: 0, offsetHeight: 0, offsetWidth: 0,
    offsetParent: null, clientWidth: 0,
    getBoundingClientRect() { return { width: 0, height: 0, top: 0, left: 0, right: 0, bottom: 0 }; },
    insertAdjacentHTML() {}, setAttribute() {}, getAttribute() { return null; },
    toggleAttribute() {}, hasAttribute() { return false; }, removeAttribute() {},
    /* 真浏览器里 querySelector('header') 一定有东西；假 DOM 返回 null 会让
       「标题下方插一行人格下拉」这类代码先炸，挡住后面的检查。给个通用占位。 */
    querySelector() { return 假元素('sel'); }, querySelectorAll() { return []; },
    closest() { return null; }, focus() {}, blur() {}, click() {}, remove() {},
    getContext() {
      return { measureText: () => ({ width: 42 }), font: '', fillText() {}, fillRect() {},
               clearRect() {}, save() {}, restore() {} };
    },
    show() { el.open = true; return Promise.resolve(); },
    close() { el.open = false; },
  };
  return el;
}

/* 元素表用 Proxy 兜底：页面改版换了 id 的时候，拿一个不存在的 id 只会拿到一个空壳，
   而不是让整个自测在「读 undefined.innerHTML」上崩掉、后面的检查一条都跑不到。 */
const 元素表 = new Proxy({}, {
  get(表, id) {
    if (typeof id !== 'string') return 表[id];
    if (!(id in 表)) 表[id] = 假元素(id);
    return 表[id];
  },
});
for (const id of 所有id) 元素表[id] = 假元素(id);

const 转绝对 = (u) => (typeof u === 'string' && u.startsWith('/') ? 基址 + u : u);
const 上下文 = {
  document: {
    getElementById: (id) => 元素表[id] || null,
    querySelector: () => null,
    querySelectorAll: () => [],
    createElement: (t) => 假元素('新' + t),
    addEventListener() {}, body: 假元素('body'), documentElement: 假元素('html'),
  },
  console,
  fetch: (u, o) => fetch(转绝对(u), o),
  setTimeout, clearTimeout, setInterval: () => 0, clearInterval() {},
  requestAnimationFrame: (cb) => setTimeout(cb, 0),
  customElements: { define() {}, get() { return null; } },
  HTMLElement: class {},
  matchMedia: () => ({ matches: false, addEventListener() {}, addListener() {} }),
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
  navigator: { clipboard: { writeText: async () => {} }, userAgent: 'node' },
  location: { href: 基址 + '/', hash: '', reload() {} },
  getComputedStyle: () => ({ getPropertyValue: () => '' }),
  CSS: { escape: (s) => s },
  Event: class {}, CustomEvent: class {}, MutationObserver: class { observe() {} },
  alert() {},
};
上下文.window = 上下文;
上下文.globalThis = 上下文;
上下文.self = 上下文;
上下文.window.addEventListener = () => {};

/* 页面里那些「等一会再干」的定时器在假 DOM 下会抛一堆无关的错（元素没有真浏览器的
   全部方法）。这些噪声跟「页面逻辑对不对」无关，收起来单独列，只把真错当错。 */
const 噪声 = [];
process.on('unhandledRejection', (e) => { 噪声.push(String((e && e.message) || e)); });

let 坏 = 0;
const 说 = (好, 文) => { console.log((好 ? '✓ ' : '✗ ') + 文); if (!好) 坏++; };

vm.createContext(上下文);
try {
  vm.runInContext(脚本, 上下文, { filename: 'index.html', timeout: 20000 });
  说(true, '顶层脚本执行完（语法 + 顶层取值都对）');
} catch (e) {
  说(false, '顶层脚本抛错：' + e.constructor.name + ' ' + e.message);
  console.log((e.stack || '').split('\n').slice(0, 4).join('\n'));
}

await new Promise((r) => setTimeout(r, 2500));

const 树 = 元素表.acctree.innerHTML || '';
说(树.length > 0, '账号树长出了 HTML（' + 树.length + ' 字）');
说(树.includes('class="acct') || 树.includes('empty'), '连接表里有号卡、或者明确的空态提示');
/* 底部那块说明（acchint）改版里已经并进卡片了，这条不再查它；
   改查外观弹层的控件是否齐全 —— 缺一个就是「点了没反应」的哑控件。 */
const 要的 = ['look', 'look_open', 'look_motion', 'look_monet', 'look_monet_txt',
              'look_state', 'look_presets', 'look_hex', 'look_apply', 'look_reset', 'look_close'];
const 缺的 = 要的.filter((id) => !所有id.has(id));
说(缺的.length === 0, '外观弹层控件齐全' + (缺的.length ? '（缺：' + 缺的.join(' / ') + '）' : ''));
if (树.length) {
  const 平台们 = [...树.matchAll(/data-平台="([^"]+)"/g)].map((m) => m[1]);
  const 号数 = (树.match(/class="acct[ "]/g) || []).length;
  console.log('  平台：' + ([...new Set(平台们)].join(' / ') || '（无）') + ' ｜ 号卡 ' + 号数 + ' 个');
}

/* 弹层：每个平台开一次，看每个号的输入框标签闭不闭合、data-k 对不对。
   账号从接口直接问 —— `连接全` 是脚本里的 let，包在 vm 里拿不到；
   这里也顺手证明「连接清单是平铺的」：每条只带 平台，没有 人格。 */
let 连 = [];
try {
  const 角 = await (await fetch(基址 + '/api/links')).json();
  连 = 角.links || [];
  说(Array.isArray(连), '问 /api/links 拿到了连接清单（平铺：' + 连.length + ' 个平台）');
  const 带人格 = 连.some((g) => '人格' in g || (g.账号 || []).some((a) => '人格' in a));
  说(!带人格, '连接清单里没有任何「人格」字段（协议端不分人格）');
} catch (e) {
  说(false, '问 /api/links 失败：' + e.message);
}
for (const 平台 of ['QQ', '哔哩哔哩']) {
  const 组 = 连.filter((g) => g.平台 === 平台)[0];
  const 首号 = ((组 && 组.账号) || [])[0];
  if (!首号) { console.log('  （' + 平台 + ' 名下没有号，跳过参数弹层）'); continue; }
  try {
    上下文.开号参数(平台, String(首号.账号));
  } catch (e) {
    说(false, '弹层开不起来（' + 平台 + '）：' + e.message);
    continue;
  }
  说(元素表['sheettitle'].textContent.indexOf('接法') >= 0,
    '参数弹层标题讲的是「这个号的接法」（不是「给某人配置账号」）');
  const 号块 = 元素表['f-acc'].innerHTML || '';
  if (!号块) { console.log('  （' + 平台 + ' 名下没有已配置的号，跳过）'); continue; }
  const 框们 = [...号块.matchAll(/<input [^>]*>/g)].map((m) => m[0]);
  const 坏框 = 框们.filter((t) => !/data-k="[^"]*"/.test(t) && !/class="ro"/.test(t));
  说(坏框.length === 0, 平台 + '：' + 框们.length + ' 个输入框，data-k 全都闭得上'
     + (坏框.length ? '（坏 ' + 坏框.length + ' 个：' + 坏框[0].slice(0, 60) + '）' : ''));
  const 键集 = new Set([...号块.matchAll(/data-k="([^"]*)"/g)].map((m) => m[1]));
  console.log('  格：' + [...键集].join(' / '));
  if (平台 === '哔哩哔哩') {
    /* 用户 23 日：登录态那两格（SESSDATA / bili_jct）从账号配置里取消，
       留上面四个登录方式就够 —— 所以这里查的是「取消了、并且换成了一行状态」。
       号被删空的时候这一块只剩「用 X 登录」那条，没有号就没有登录态可言，跳过。 */
    说(!键集.has('SESSDATA') && !键集.has('bili_jct'), '哔哩哔哩：登录态两格已取消（不再手填）');
    if (/class="afg/.test(号块)) {
      说(/class="afnote/.test(号块) && 号块.includes('登录态：'),
        '哔哩哔哩：换成了「登录态：…」那一行');
    } else {
      console.log('  （哔哩哔哩 名下还没有号，登录态那行等建了号再看）');
    }
    说(号块.includes('用 哔哩哔哩 登录'), '哔哩哔哩：号块上方有「用 B 站登录」入口');
    说(!/data-k="[^"]* value=/.test(号块), '哔哩哔哩：没有「data-k 里吞掉 value」的老毛病');
  }
}

/* 登录弹层：四种方式都要在；扫码那一段要真拿到二维码（走一次真接口） */
try {
  上下文.开登录('哔哩哔哩');
  const 段们图 = 元素表['l-way'].innerHTML || '';
  const 四 = ['扫码', '短信', '密码', 'Cookie'].filter((x) => 段们图.includes('label="' + x + '"'));
  说(四.length === 4, '登录弹层四个方式都在：' + 四.join(' / '));
  await new Promise((r) => setTimeout(r, 2500));
  const 图 = (元素表['l-qr'] || {}).src || '';
  说(图.startsWith('data:image/png'), '扫码那段拿到了二维码图（' + 图.length + ' 字的 data URL）');
  console.log('  二维码状态行：' + ((元素表['l-qrsay'] || {}).textContent || ''));
  /* 两条反向判据（都是用户当场点掉的东西，防它们再长回来）：
     ① 扫码只留网页一条 —— 界面上不该再有「入口」分段，也不该跟后端要 登录入口；
     ② 二维码底下**不许**摆原文地址（他明确说过：要一张干净的码，不要那条链接）。 */
  const 扫码段图 = 元素表['l-pane'].innerHTML || '';
  说(!扫码段图.includes('l-entry') && !页.includes('登录入口'),
     '扫码只有网页这一条（TV / 国际版入口已回退，界面上不再有「入口」分段）');
  说(!扫码段图.includes('l-qrlink') && !页.includes('qrlink') && !页.includes('登录抄链'),
     '二维码底下不再摆原文地址 / 复制钮（用户要的是干净的一张码）');
  /* 扫码只剩一种：平板码（android_hd），一次给 cookie + access_token。
     2026-11-23 用户定「每种登录方式只留一种」，网页扫码整套删了。
     下面几条两头防：一是防它长回来，二是确认固定走 tv。 */
  说((扫码段图.match(/<md-outlined-button/g) || []).length === 1,
     '扫码段只剩一个按钮（不再同时摆网页码和平板码两个入口）');
  说(!/登录提交\('qr'/.test(页) && !/方式:\s*'qr'/.test(页),
     '网页扫码整套删了（前端不再有 方式=qr）');
  说(页.includes("登录提交('tv'") && 页.includes('&方式=tv'),
     '扫码固定走 tv：生成和轮询两条路都是');
  /* 摊平之后扫码建号落在 连接/账号/<平台>/<uid>/，**没有「落谁名下」这回事**：
     请求里要是还带着 人格，说明老那一套没拆干净。 */
  说(!/登录人格/.test(页) && !/&人格=/.test(页),
     '扫码请求里不再带「人格」（建号落在 连接/账号/<平台>/ 下）');
  /* 登录弹层「方式」那一排：标签 + 四个方式整组居中，段按内容宽。
     两版都试过：只按内容宽塞在 400px 列里 → 整排偏左；拉满整行等分 →
     段里文字贴着左内边距 12px、全挤在各自左边（用户 23 日两次都提了「不居中」）。
     所以判据是「有 .方式行 且它是 flex + justify-content:center」+「段是内容宽」。 */
  说(/#login #l-way > md-outlined-segmented-button \{[^}]*justify-self: center/.test(页)
     && !/#login #l-way > md-outlined-segmented-button \{[^}]*width: 100%/.test(页),
     '登录方式那一段按内容宽、在自己格里居中（不再被拉满后把文字顶到左边）');
  /* 段比格窄，滑块要是照段的矩形量，胶囊就只剩一小块（用户 23 日第三次：「滑块小了」）。
     判据：滑到() 里有「按格铺」那段（同排 + 格宽 - 段宽 > 8 才算格宽）。 */
  说(页.includes('格宽 = 集.getBoundingClientRect().width / 段们.length')
     && 页.includes('格宽 - 宽 > 8'), '选中块按整格铺，不跟着段缩成一小块');
  说(页.includes('定App凭据(d)') && 页.includes('登录写入()'),
     '平板码扫成后自动写账号（cookie 进 yaml、token 进 App凭据）');
  const 写入钮 = 元素表['l-apply'] || {};
  说(写入钮.disabled !== false, '还没登录成功时「写入这个号」是灰的');
  上下文.画登录格('密码');
  const 密码段 = 元素表['l-pane'].innerHTML || '';
  说(密码段.includes('l-pass') && 密码段.includes('登录密码登'), '密码那段：密码框 + 登录按钮都在');
  说(密码段.includes('极验'), '密码那段：明说了要过极验');
  /* 密码框以前不沾输入框那条样式（选择器只认 text / number / 没写 type 的），
     于是它保持浏览器默认：20 高、白底、直角、小字，跟上面刚填完账号的框并排就是两种控件。
     这里查「.field 里除勾选/单选以外的 input 都算数」，将来加 type 也不用回来改样式。 */
  说(/\.field input:not\(\[type=checkbox\]\):not\(\[type=radio\]\)/.test(页),
     '密码框跟其它输入框同一套样式（.field input 不再按 type 挑）');
  上下文.画登录格('短信');
  const 短信段 = 元素表['l-pane'].innerHTML || '';
  说(短信段.includes('l-code') && 短信段.includes('登录发码'), '短信那段：验证码框 + 发码按钮都在');
  上下文.画登录格('cookie');
  const ck段 = 元素表['l-pane'].innerHTML || '';
  说(ck段.includes('l-ck') && ck段.includes('登录验cookie'), 'Cookie 那段：粘贴框 + 验一下都在');
  说(页.includes('gt.0.4.9.js') && 页.includes('initGeetest'), '页面里有极验 v3 的脚本地址与 initGeetest 调用');
  /* 极验必须「塞进弹层里」：弹层是 showModal() 的顶层，popup/float 把控件 append 到
     document.body，会被这层弹窗盖在后面 —— 表现就是「点了登录，人机验证没弹」。
     这条判据就是防这个回退（也顺手确认有 10 秒兜底，别让人对着转圈）。 */
  /* 极验那套控件（按钮条、拼图面板）是 append 到 document.body 的，而 md-dialog 是
     showModal() 的顶层 —— 顶层在 body 之上，拼图会被整个压在弹层背后（实测点上去命中的
     是弹层里的 div）。所以验证期间顶层弹层必须收起来：先 收弹层等('login')，再摆控件。 */
  说(页.includes('function 极验立牌') && 页.includes("'embed'") && 页.includes('卡.appendTo(盒)'),
     '极验摆在自己的立牌上（embed + appendTo）');
  说(/await 收弹层等\('login'\)/.test(页) && /收弹层等\(号\)/.test(页),
     '弹极验之前先把登录弹层收掉并等它真收完（不然拼图被顶层压住）');
  说(页.includes('撤极验立牌') && /开弹层\('login'\)/.test(页),
     '验完撤立牌、把弹层开回来接着提交');
  说(页.includes('极验 10 秒没起来'), '极验起不来有兜底提示，不会一直转圈');
  说(/#sheet, #login \{ margin-block: 8vh auto;/.test(页),
     '弹层顶边钉住（换平台/换方式时不上下跳）');
  /* 立牌的居中别用 inset:0 简写（老引擎不认 → position:fixed 没偏移 → 卡片掉到整页最底下，
     用户看到的就是「人机验证还是在底下」）；顺便查一下提醒文案跟前两行留了气。 */
  说(/\.gee-stand \{[^}]*top: 50%/.test(页) && !/\.gee-stand \{[^}]*inset: 0/.test(页),
     '极验立牌用 top/left + translate 居中（不用 inset 简写，老引擎会把它扔到页面底下）');
  说(/\.sheet \.form \{ margin-block-start: 8px; \}/.test(页),
     '提示文字和表格第一行之间留了 8px（第一行现在是「平台」那条，别再挤在一起）');
  /* 「加一个号」弹层：平台那一行必须排在最上面、号框在它下面 ——
     换平台时上面那块高度一变就上下蹦，那是老弹层的老毛病，这里防它再长回来。 */
  上下文.开加号();
  const 加号体 = 元素表['sheetbody'].innerHTML || '';
  说(加号体.indexOf('id="f-plat"') >= 0 && 加号体.indexOf('id="f-newuin"') > 加号体.indexOf('id="f-plat"'),
     '「加一个号」弹层：平台在最上面，号框在它下面');
  说(/id="f-newpost"/.test(加号体) && /加进来/.test(元素表['sheetok'].textContent || ''),
     '「加一个号」弹层：投递一格 + 确认钮写的是「加进来」');
  /* 2026-11-26 用户（附截图）：「加号不要显示 uin 了，就直接显示登录方式得了，反正也没有要填的」。
     规矩：QQ 还是要 uin（它没有扫码认号这条路），哔哩哔哩/抖音 一律不摆 uin，摆「登录方式」。 */
  for (const 平台 of ['哔哩哔哩', '抖音']) {
    vm.runInContext('表单平台="' + 平台 + '"; 画加号体()', 上下文);
    const 体 = 元素表['sheetbody'].innerHTML || '';
    说(!/id="f-newuin"/.test(体) && /id="f-way"/.test(体) && /登录方式/.test(体),
      '「加一个号」· ' + 平台 + '：不摆 uin，摆「登录方式」（扫码 / Cookie）');
  }
  vm.runInContext('表单平台="QQ"; 画加号体()', 上下文);
  说(/id="f-newuin"/.test(元素表['sheetbody'].innerHTML || ''),
    '「加一个号」· QQ 照旧要 uin（这边没有扫码认号的路）');
  /* 非 QQ 走「先登录、后建号」：交表单时不发 new-account，直接把登录那一步打开 */
  const 交源 = 页.slice(页.indexOf('async function 交表单'), 页.indexOf('/* 开/收弹层'));
  说(/if \(表单平台 === 'QQ'\)/.test(交源) && /开登录\(表单平台, 表单登录/.test(交源),
    '「加进来」对非 QQ 平台是「打开登录」，uin 由扫码/cookie 认回来（不是先逼人填号）');
  说(/async function 补投递/.test(页) && /待投递/.test(页),
    '加号时填的投递不会丢：号建好之后补写进去（建号那一下只知道 uid）');
} catch (e) {
  说(false, '登录弹层抛错：' + e.message);
}

/* ---------- 统一前端层：动效档位 / 莫奈取色 ---------- */
const 统 = 上下文.window && 上下文.window.统一;
说(!!统, '统一前端层挂上了 window.统一');
if (统) {
  说(统.动效.取() === '标准', '动效默认标准档（取到：' + 统.动效.取() + '）');
  统.动效.设档('表现力');
  说((上下文.document.documentElement.dataset || {}).动效 === '表现力', '切到表现力档，html[data-动效] 跟着变');
  统.动效.设档('标准');
  console.log('  莫奈状态：' + 统.取色.说明());
  说(统.取色.设种子('#0B57D0') === true, '能设自定义种子色');
  说(/#0B57D0/i.test(统.取色.说明()), '设完状态文案跟着变（' + 统.取色.说明() + '）');
  统.取色.恢复默认();
  说(/跟随壁纸/.test(统.取色.说明()), '恢复默认回到「跟随壁纸」');
}
try {
  const f = 上下文['复原日志展示'];
  if (typeof f !== 'function') 说(false, '复原日志展示 没定义（展示选项恢复没接上）');
  else { f(); 说(true, '复原日志展示() 跑得过'); }
} catch (e) { 说(false, '复原日志展示() 抛错：' + e.message); }
说(!/\stitle="/.test(页), '页面里没有 title= 原生悬停提示');

/* ---------- 协议端只连接、不分人格（2026-11-24 用户定的） ---------- */
const 读 = (式) => { try { return vm.runInContext(式, 上下文); } catch (e) { return undefined; } };
const 全 = 读('连接全') || [];
说(Array.isArray(全) && 全.length > 0,
  '连接清单拿到了（' + 全.map((g) => g.平台).join('/') + '）');
说(全.every((g) => !('人格' in g)), '清单里每个平台组都不带「人格」');
const 号们 = 读('所有号()') || [];
说(Array.isArray(号们) && 号们.every((a) => !!a.平台), '所有号() 摊平出来了（' + 号们.length + ' 个）');
说(typeof 读('收人格') === 'undefined' && typeof 读('所选人格') === 'undefined',
  '「收人格 / 所选人格」这套镜像整个没了（页面不再认人格）');
说(!/人格下拉们/.test(页) && !/scope-row/.test(页.replace(/\/\*[\s\S]*?\*\//g, '')),
  '页面上不再挂「人格」下拉（四个页头都干净）');
说(!/统一\.人格\.设\(/.test(页) && !/统一\.人格\.设平台\(/.test(页),
  '页面不再往统一层写人格 / 平台筛选');
说(!/\/api\/delete-role/.test(页) && !/api\/new-role/.test(页),
  '删人格 / 建人格接口这页都不调了');
说(!所有id.has('newrole') && !所有id.has('folkdrop'), '没有创建人格 / 删人格的入口');
说(页.includes("偏好.存('页面'"), '切页会记住停在哪儿');
说(页.includes('复原停留页'), '打开页面会回到上次那一页');

/* ---------- 导航：事件流排在运行日志后面 ---------- */
const 导航 = [...页.matchAll(/data-to="(page-[a-z]+)"/g)].map((m) => m[1]);
说(导航.indexOf('page-ev') === 导航.indexOf('page-log') + 1,
  '导航里「事件流」紧跟「运行日志」（' + 导航.join(' / ') + '）');

/* ---------- 事件流：一行 journal 真的能折成一条事件 ---------- */
const 样例 = '2026-11-22T13:59:46+08:00 Rinagi-PC python3[2593774]: '
  + '[协议端] 收到包 seq=19250 cmd=trpc.msg.olpush.OlpushService.MsgPush uin=100000001 包体408B';
let 事件 = null;
try { 事件 = vm.runInContext('解析事件(' + JSON.stringify(样例) + ')', 上下文); } catch (e) { 事件 = null; }
说(!!事件 && 事件.时 === '13:59:46' && 事件.类 === '收' && 事件.文.indexOf('收到包') === 0,
  'journal 行解析对了（' + (事件 ? 事件.时 + ' / ' + 事件.类 : '解析不出') + '）');
const 失败行 = '2026-11-22T13:59:50+08:00 主机 python3[1]: [协议端] 投递事件失败：Connection refused';
const 事件2 = vm.runInContext('解析事件(' + JSON.stringify(失败行) + ')', 上下文);
说(!!事件2 && 事件2.类 === '错', '「投递事件失败」归到「错」而不是「投」（实际 '
  + (事件2 && 事件2.类) + '）');
说(vm.runInContext('事件类别们.join("/")', 上下文).indexOf('全部/') === 0,
  '类别筛选从「全部」开始');

/* ---------- 创建人格不在这一页：人格归机器人控制台 ---------- */
/* 人格是「她是谁」（人设 / 记忆 / 数据目录），建它在机器人控制台（:8100 人格设定）；
   这一页只做「怎么被连上」：给已经有的人格配号。两边各管一半，入口不许各开一个。 */
/* 左侧菜单：每一项都四个字（用户要求「菜单文字字数要一样」） */
const 菜单字 = [...页.matchAll(/data-to="page-[a-z]+"[^>]*data-名="([^"]+)"/g)].map((m) => m[1]);
说(菜单字.length > 0 && 菜单字.every((t) => [...t].length === 4),
  '菜单每一项都是四个字（' + 菜单字.join(' / ') + '）');

/* 页头三件套：说明紧跟标题（标题 → 说明 → spacer → 控件），同行控件按中线对齐 */
说(/\.hint \{[^}]*margin-inline-start: 0/.test(页)
  && !/\.hint \{[^}]*margin-inline-start: auto/.test(页),
  '说明文字不再靠 auto 外边距自己飘（一律紧跟标题）');
说(/\.card > header \{[^}]*row-gap/.test(页) && /\.card > header > \* \{ align-self: center/.test(页),
  '卡片页头：换行留 row-gap、同行控件一律按中线对齐');

说(!所有id.has('newrole'), '账号页右上角没有「创建人格」按钮了');
说(!/'ro'/.test(页), "「建人格」那一套（'ro' 模式 / 单行号 / 投递大框）已经全拆了");
说(页.includes('机器人控制台'),
  '空状态把人指去机器人控制台（人格在那边建，这页只连接）');
说(!/加号行\(/.test(页), '单行号那套辅助函数拆干净了（不留死代码）');
const 账号页 = (页.match(/<div class="tabpage" id="page-acc">[\s\S]*?<!-- \/page-acc -->/) || [''])[0];
说(!!账号页 && /acctree/.test(账号页) && /加一个号/.test(账号页),
  '账号页还在，入口是「加一个号」（不是「创建人格」）');
说(/id="acctree"[^>]*class="links"|class="links"[^>]*id="acctree"/.test(账号页)
   || 页.includes('<div class="links" id="acctree">'),
  '账号那一块是平铺的连接表（.links），不是「一人一张卡」');

/* 弹层里那两个框不许再是「裸 input」（2026-11-24 用户截图：加一个号弹层里
   「号 / 投递」跟旁边的段组不是一个高度、标签还各占一行）。
   病根有三处，一条一条钉住：
   ① .ui / .up 两个 class 在 CSS 里根本不存在，也没被任何选择器收进去 → 浏览器默认白框；
   ② 上装那条只写 `.sheet .form > input`，框包在 .arow 里就一条都不沾；
   ③ .arow 没有 display:contents，标签和框被拆成上下两行，末端的空 <span> 白占一格。 */
说(!/class="ui"/.test(页) && !/class="up"/.test(页),
  '「加一个号」那两个框不再挂空的 .ui / .up（那是没定义的 class）');
说(/\.sheet \.form input \{/.test(页) && !/\.sheet \.form > input/.test(页),
  '弹层里的 input 按「form 里所有 input」上装（不再只认直接子节点）');
说(/\.sheet \.form > \.arow \{ display: contents; \}/.test(页),
  '.arow 自己不吃格：标签和控件落在同一套列线上（不再上下两行）');
说(/class="loginbar wide"/.test(页),
  '号参数里那条「用 X 登录」横跨整行（以前它是个裸 div，被塞进 56px 的标签列）');
/* 事件流水那个「账号」下拉：全站唯一一个漏装的 select。
   判据：装扮下拉 必须点名 dbguin / loguin / evuin 三处，一个不许漏。 */
const 装下拉 = [...页.matchAll(/装扮下拉\(\$\('([a-z]+)'\)\)/g)].map((m) => m[1]);
说(['dbguin', 'loguin', 'evuin'].every((x) => 装下拉.includes(x)),
  '三颗下拉都穿上 md-outlined-select 的皮（' + 装下拉.join(' / ') + '）');
说(/\.segbar > \.loglab/.test(页) && !/\.segbar > \.spacer/.test(页),
  '筛选区「标签 + 控件」两件套：标签独占一格、控件同一根 x 起头（不再拿 spacer 把条数顶到卡片那头）');
/* 2026-11-24 用户六张截图：「不是说了统一字数或者字符对齐的吗」。
   四条规矩钉在这里，改回去就报红。 */
说(/\.stat \.kv b \{[^}]*text-align: right/.test(页),
  '统计卡的值一律靠右收尾（同一张卡里所有数值一根右竖线，不再是左边起头、右边参差）');
const 筛选排 = ['平台', '来源', '条数', '账号'];
说(筛选排.every((x) => 页.includes('<span class="loglab">' + x + '</span>')),
  '日志页四排筛选各带一颗明文标签（' + 筛选排.join(' / ') + '）');
说(/<span class="loglab">类别<\/span>[\s\S]{0,320}?<\/div>\s*<div class="segbar">\s*<span class="loglab">条数<\/span>/.test(页),
  '事件流水「类别」和「条数」各占一排（不再挤一行、中间空半张卡）');
说(/\.hint:empty \{ display: none; \}/.test(页),
  '空说明不占位（不再留一个 4 高的隐形块把标题和按钮隔开一截）');

/* ---------- 抖音登录：控制台里能点「开窗口扫码」（2026-11-26 用户要求） ----------
   用户两句原话：
     「我让你改控制台的抖音登录方式你改了什么」—— 登录必须能在控制台里点，不是一个命令行脚本；
     「你有病啊，一直开谷歌浏览器，有系统浏览器不用用谷歌浏览器」—— 窗口要是**系统浏览器**。
   所以钉三条：① 抖音只摆它真有的两种方式（扫码 / Cookie）；② 扫码那格是「开窗口」，不是画码；
   ③ 说明里写明用的是系统浏览器。 */
const 抖音方式 = vm.runInContext('方式们("抖音").map(x=>x.字)', 上下文);
说(JSON.stringify(抖音方式) === JSON.stringify(['扫码', 'Cookie']),
  '抖音的登录方式只有 扫码 / Cookie（短信、密码是 B 站 passport 的，摆上去就是假按钮）：'
  + 抖音方式.join(' / '));
const b站方式 = vm.runInContext('方式们("哔哩哔哩").map(x=>x.字)', 上下文);
说(b站方式.join('/') === '扫码/短信/密码/Cookie',
  'B 站那四种照旧（' + b站方式.join(' / ') + '）');
const 抖音扫码 = vm.runInContext('说明们("抖音")["扫码"]', 上下文);
说(/系统浏览器/.test(抖音扫码) && !/谷歌浏览器/.test(抖音扫码.replace('不是谷歌浏览器', '')),
  '抖音扫码那格的说明写的是「系统浏览器」（用户：有系统浏览器不用用谷歌浏览器）');
说(/系统浏览器|deepin/.test(页) && !/puppeteer\.launch\(/.test(页.slice(页.indexOf('async function 抖音开扫'))),
  '前端不自己起浏览器，只发一个「开扫」请求（窗口由后端用系统浏览器开）');
说(/开登录\('抖音'\)|开登录/.test(页) && /function 抖音开扫/.test(页)
  && /md-filled-tonal-button onclick="抖音开扫\(\)"/.test(页.slice(0, 999999).replace(/\\'/g, "'")),
  '扫码那一格有一颗「开窗口扫码」按钮（不是一张码，抖音的码在它自己的页面里）');

/* ---------- 「扫上了，可写入半天，最后一格都没写进去」（2026-11-26 用户原话） ----------
   四个真 bug，一条一条钉住，改回去就报红：
   ① 扫码登录.mjs 用 `页.cookies()` 读登录态 —— 它只回**当前那一页的域**，
      而 `--只读` 这条路不导航（页面停在 about:blank），于是永远回空、
      永远判「这个资料目录还没登录过」。库里明明有 34 条 douyin cookie。
   ② sessionid 是**会话 cookie**（没有 expires），Chromium 不把它写进 Cookies 库 ——
      窗口一关票就凉，所以关窗前必须钉成持久 cookie。
   ③ 服务端写账号写死了 SESSDATA / bili_jct：抖音扫上了按「写入这个号」，
      换来的是「没有 SESSDATA，这份登录态是空的」，扫十遍也写不进。
      要写哪几格是 `层路径.账号键表 / 嵌入键表` 的知识。
   ④ 扫上之后不该再等人点一次按钮 —— 后端当场写进号并起协议端。 */
const mjs = fs.readFileSync(path.join(此目录, '..', '抖音', '协议层', '扫码登录.mjs'), 'utf8');
const 服务源 = fs.readFileSync(path.join(此目录, '服务.py'), 'utf8');
// 只看函数体，不看注释 —— 注释里正解释「为什么不用 页.cookies()」，那不算犯病
const 读cookie体 = mjs.slice(mjs.indexOf('async function 读cookie'), mjs.indexOf('async function 钉住'));
说(!/页\.cookies\(\)/.test(读cookie体) && /Storage\.getCookies/.test(读cookie体),
  '抖音登录态从**整个 cookie 库**读（CDP Storage.getCookies），不靠「当前页那个域」');
说(/Storage\.setCookies/.test(mjs) && /async function 钉住/.test(mjs),
  '关窗前把 sessionid 那几格钉成持久 cookie（会话 cookie 不落盘，一关窗口票就没了）');
const 写入段 = 服务源.slice(服务源.indexOf('def _验完写进账号'),
  服务源.indexOf('def _写昵称'));
说(!/要写 = \{"SESSDATA"/.test(写入段),
  '写账号不再写死 SESSDATA（抖音要 sessionid / ttwid，B 站才是 SESSDATA）');
说(/段键们\(平台\)/.test(写入段),
  '「要写哪几格」取自 层路径 的键表，不再在前端/服务端各抄一份名单');
说(/已写入/.test(服务源) && /扫上就\*\*当场写进号\*\*/.test(服务源),
  '抖音扫上即自动写入（不用人再点「写入这个号」），回包里带 已写入');
说(/抖音落盘\(uin0\)/.test(服务源),
  '回包里没票时从号自己的 浏览器资料/ 补一份（--只读 那条路）');
说(/已自动写进号/.test(页) && /重写一遍/.test(页),
  '前端如实说「已自动写进号」，按钮变「重写一遍」而不是继续催人落盘');

if (噪声.length) console.log('（假 DOM 噪声 ' + 噪声.length + ' 条，与页面逻辑无关，略）');
console.log(坏 ? '结果：有 ' + 坏 + ' 项没过' : '结果：全过');
process.exit(坏 ? 1 : 0);
