#!/usr/bin/env node
/* 自测统一.mjs —— 把 `统一.js` 单独拎出来，在假浏览器里跑一遍它自己的规矩。
 *
 * 为什么要单独测这一层：`自测页面.mjs` 跑的是整页（页面脚本 + 组件 + 真接口），
 * 它只能证明「页面没炸」。可统一层卖的是**规矩**：
 *   · 换人格要通知同端口所有标签页，并且**推给另一个控制台**
 *   · 从别处来的人格变更要跟着走，但**不许再推回去**（推了就是两端乒乓，人格自己跳）
 *   · 另一端选的人本端没有时，界面本地降级，**共享那一份不许被改回去**
 *   · 跨端只认「比手上新」的包，自己写进去的那一版要忽略
 * 这些都不可能靠肉眼看页面验证，只能在这儿一条条钉住。
 *
 * 用法：node 连接/共享/自测统一.mjs
 * 退出码：0 全过；1 有错（打在第几条、差在哪）。不发真请求（fetch 是假的）。
 */
import fs from 'fs';
import path from 'path';
import vm from 'vm';
import { fileURLToPath } from 'url';

const 此目录 = path.dirname(fileURLToPath(import.meta.url));
const 源 = fs.readFileSync(path.join(此目录, '统一.js'), 'utf8');

/* ---------------- 假浏览器 ---------------- */
const 存的 = new Map();
const 变量 = new Map();          // 根节点 style 上的 CSS 变量
const 请求 = [];                 // 记下所有 fetch：谁发了什么，一条不许漏

function 假根() {
  const 样 = {
    setProperty: (k, v) => 变量.set(k, v),
    removeProperty: (k) => 变量.delete(k),
  };
  return { style: 样, dataset: {} };
}

const 画布 = {
  getContext: () => ({
    font: '',
    measureText: (文) => ({ width: String(文 || '').length * 8 }),
    fillText() {}, fillRect() {}, clearRect() {}, save() {}, restore() {},
  }),
};

function 假件(名) {
  const 件 = {
    localName: 名, tagName: String(名 || '').toUpperCase(),
    textContent: '', innerHTML: '', className: '', attrs: {},
    style: { setProperty(k, v) { 件.style[k] = v; }, removeProperty(k) { delete 件.style[k]; } },
    dataset: {},
    classList: { add() {}, remove() {}, toggle() {}, contains: () => false },
    setAttribute: (k, v) => { 件.attrs[k] = String(v); },
    getAttribute: (k) => (k in 件.attrs ? 件.attrs[k] : null),
    removeAttribute: (k) => { delete 件.attrs[k]; },
    appendChild() {}, removeChild() {}, append() {}, addEventListener() {},
  };
  return 件;
}

const 浏览器 = {
  location: { port: '8100', pathname: '/', origin: 'http://127.0.0.1:8100' },
  localStorage: {
    getItem: (k) => (存的.has(k) ? 存的.get(k) : null),
    setItem: (k, v) => 存的.set(k, String(v)),
    removeItem: (k) => 存的.delete(k),
  },
  matchMedia: () => ({ matches: false, addEventListener() {} }),
  // 自适高要量边框：真浏览器里这个一定在，假环境里得给一个「没有边框」的答案
  getComputedStyle: () => ({
    borderTopWidth: '1px', borderBottomWidth: '1px',
    paddingLeft: '0px', paddingRight: '0px',
    fontStyle: 'normal', fontWeight: '400', fontSize: '14px',
    fontFamily: 'sans-serif',
  }),
  requestAnimationFrame: (f) => setTimeout(f, 0),
  setTimeout, clearTimeout, clearInterval, setInterval,
  console: { warn: () => {}, log: () => {}, error: () => {} },
  document: {
    documentElement: 假根(),
    createElement: (名) => (名 === 'canvas' ? 画布 : 假件(名)),
    addEventListener() {},
    querySelector: () => null,
    body: { appendChild() {} },
  },
  fetch: (址, 参) => {
    请求.push({ 址: String(址), 参: 参 || null });
    const 包 = { 版本: (浏览器.远端版本 = (浏览器.远端版本 || 0) + 1), ok: true };
    return Promise.resolve({ ok: true, json: () => Promise.resolve(包) });
  },
  addEventListener() {}, removeEventListener() {}, dispatchEvent() {},
};
浏览器.window = 浏览器;
浏览器.globalThis = 浏览器;
// BroadcastChannel 故意不给：让它走 storage 兜底（那条路更容易写错）
const 上下文 = vm.createContext(浏览器);
vm.runInContext(源, 上下文, { filename: '统一.js' });

const 统一 = 浏览器.统一;
if (!统一) { console.error('× 统一层没挂到 window.统一 上'); process.exit(1); }

/* ---------------- 断言 ---------------- */
let 过 = 0;
const 坏 = [];
function 要(说法, 条件, 详情) {
  if (条件) { 过 += 1; return; }
  坏.push(说法 + (详情 ? ' —— ' + 详情 : ''));
}
const 等 = (毫秒) => new Promise((r) => setTimeout(r, 毫秒));

async function 主() {
  /* 1 | 基础：偏好按端口分命名空间 */
  统一.偏好.存('试', 1);
  要('偏好按端口分命名空间', 存的.has('统一:8100-:试'), [...存的.keys()].join(','));

  /* 2 | 动效两档 */
  要('动效默认标准档', 统一.动效.取() === '标准', 统一.动效.取());
  统一.动效.设档('表现力');
  要('切到表现力档', 统一.动效.取() === '表现力');
  要('html[data-动效] 跟着变', 浏览器.document.documentElement.dataset.动效 === '表现力',
     String(浏览器.document.documentElement.dataset.动效));
  要('表现力档位移更大', 变量.get('--距') === '16px', String(变量.get('--距')));
  统一.动效.设档('标准');
  要('能切回标准档', 变量.get('--距') === '8px', String(变量.get('--距')));
  统一.动效.设档('不存在的档');
  要('乱传档位退回标准', 统一.动效.取() === '标准');

  /* 3 | 取色：自定义色要校验，恢复默认回到跟随壁纸 */
  要('坏颜色被拒', 统一.取色.设种子('不是颜色') === false);
  要('好颜色被收下', 统一.取色.设种子('#0b57d0') === true);
  要('自定义色记下来了', 统一.取色.说明().indexOf('自定义') === 0, 统一.取色.说明());
  统一.取色.恢复默认();
  要('恢复默认后跟随壁纸', 统一.取色.说明().indexOf('跟随壁纸') === 0, 统一.取色.说明());

  /* 4 | 人格：还没人选过时按本端默认来，但**不写共享** */
  const 请求0 = 请求.length;
  const 起 = 统一.人格.对齐(['伊蕾娜', '小明'], '伊蕾娜');
  要('空白时用本端默认', 起.值 === '伊蕾娜', JSON.stringify(起));
  要('空白时不推跨端', 请求.length === 请求0, JSON.stringify(请求.slice(请求0)));
  要('空白时真值仍为空（不擅自认领）', 统一.人格.当前 === '', 统一.人格.当前);

  /* 5 | 本地切人格：真值变、平台复位、推给另一个控制台 */
  统一.人格.设平台('QQ');
  要('二级筛选先设成 QQ', 统一.人格.平台 === 'QQ');
  const 请求1 = 请求.length;
  统一.人格.设('小明', '机器人控制台');
  要('本地切换生效', 统一.人格.当前 === '小明', 统一.人格.当前);
  要('换人格把平台筛选复位', 统一.人格.平台 === '全部', 统一.人格.平台);
  const 推的 = 请求.slice(请求1).filter((r) => r.址.indexOf('/api/同步') === 0 && r.参 && r.参.method === 'POST');
  要('本地切换推一次跨端', 推的.length === 1, JSON.stringify(请求.slice(请求1)));
  要('推的内容是那个人格', 推的.length === 1 && JSON.parse(推的[0].参.body).当前人格 === '小明',
     JSON.stringify(推的.map((r) => r.参 && r.参.body)));

  /* 6 | 别处来的变更：跟着走，但**不推回去** */
  const 请求2 = 请求.length;
  统一.人格.接受({ 人格: '伊蕾娜', 平台: '全部' }, '另一端');
  要('接受别处的变更', 统一.人格.当前 === '伊蕾娜', 统一.人格.当前);
  要('接受别处的变更不再推回', 请求.length === 请求2, JSON.stringify(请求.slice(请求2)));

  /* 7 | 本端没有这个人格：降级显示，共享那份不许改回去 */
  const 降 = 统一.人格.对齐(['小明'], '小明');
  要('另一端选的人本端没有就降级', 降.值 === '小明' && 降.降级 === '伊蕾娜', JSON.stringify(降));
  要('降级不改共享真值', 统一.人格.当前 === '伊蕾娜', 统一.人格.当前);
  要('降级不推跨端', 请求.length === 请求2, JSON.stringify(请求.slice(请求2)));
  要('本端认得的人有一份清单', 统一.人格.可选.join() === '小明', 统一.人格.可选.join());
  要('清单里有这个人就恢复正常', (function () {
    const 好 = 统一.人格.对齐(['伊蕾娜', '小明'], '伊蕾娜');
    return 好.值 === '伊蕾娜' && 好.降级 === '';
  })());

  /* 8 | 订阅：页面只订阅不自己存 */
  const 收到 = [];
  const 撤 = 统一.人格.订阅回调((数据, 信息) => 收到.push([信息.事件, 数据 && 数据.人格]));
  统一.人格.设('小明', '机器人控制台');
  统一.人格.设平台('QQ');
  撤();
  统一.人格.设('伊蕾娜', '机器人控制台');
  要('订阅收到人格与平台两个事件', 收到.length === 2, JSON.stringify(收到));
  要('订阅收到了人格名', 收到[0][1] === '小明', JSON.stringify(收到));
  要('退订之后不再收到', 收到.length === 2, JSON.stringify(收到));

  /* 9 | 跨端：启动探测 → 只认更新的包 → 自己写的回声要忽略 */
  统一.跨端.起('机器人控制台');
  await 等(30);
  要('跨端探测到了 /api/同步', 统一.跨端.开 === true);
  要('跨端记了本端自称', 统一.跨端.端 === '机器人控制台', 统一.跨端.端);

  const 当前版 = 统一.跨端.版;
  统一.跨端.收({ 版本: 当前版, 变: true, 当前人格: '不该生效', 来源: '连接控制台' });
  要('同一版不重复应用', 统一.人格.当前 === '伊蕾娜', 统一.人格.当前);
  统一.跨端.收({ 版本: 当前版 - 5, 变: true, 当前人格: '过期包', 来源: '连接控制台' });
  要('过期包丢掉', 统一.人格.当前 === '伊蕾娜', 统一.人格.当前);
  统一.跨端.收({ 版本: 当前版 + 10, 变: true, 当前人格: '小明', 来源: '机器人控制台' });
  要('自己写进去的那一版不回声', 统一.人格.当前 === '伊蕾娜', 统一.人格.当前);
  统一.跨端.收({ 版本: 当前版 + 20, 变: true, 当前人格: '小明', 来源: '连接控制台' });
  要('另一端的新版跟着走', 统一.人格.当前 === '小明', 统一.人格.当前);
  统一.跨端.收({ 版本: 当前版 + 30, 变: false, 当前人格: '别人' });
  要('服务端说没变就不动界面', 统一.人格.当前 === '小明', 统一.人格.当前);

  /* 10 | 提示/确认兜底：页面有自己的就用自己的，没有也绝不弹原生框 */
  let 原生弹过 = false;
  浏览器.alert = () => { 原生弹过 = true; };
  浏览器.confirm = () => { 原生弹过 = true; return true; };
  浏览器.prompt = () => { 原生弹过 = true; return ''; };
  统一.提示('一句话');
  要('没有页面提示条也不弹原生 alert', 原生弹过 === false);
  const 答 = await 统一.确认('标题', '正文');
  要('没有确认弹层时返回「不执行」', 答 === false, String(答));
  要('确认也没弹原生 confirm', 原生弹过 === false);

  /* 11 | 多行框自适应高度：有上下限，封顶后内部滚动 */
  const 框 = {
    localName: 'textarea', value: '', style: {}, dataset: {},
    scrollHeight: 900, clientHeight: 44, rows: 2,
    offsetParent: {},      // 收起来（量不到）的框会被跳过，所以这里要「看得见」
    getBoundingClientRect: () => ({ width: 400, height: 44 }),
    clientWidth: 400,
  };
  框.style.setProperty = (k, v) => { 框.style[k] = v; };
  统一.自适高(框);
  要('超高内容封顶到 260px', 框.style.height === '260px', String(框.style.height));
  框.scrollHeight = 20;
  统一.自适高(框);
  要('内容很少也留 44px', 框.style.height === '44px', String(框.style.height));

  /* ---------------- 结果 ---------------- */
  if (坏.length) {
    console.error('× 统一层自测没过（' + 坏.length + ' 条）：');
    坏.forEach((b) => console.error('   · ' + b));
    console.error('过了 ' + 过 + ' 条。');
    process.exit(1);
  }
  console.log('√ 统一层自测全过（' + 过 + ' 条）');
}

主().catch((e) => { console.error('× 自测自己崩了：', e); process.exit(1); });
