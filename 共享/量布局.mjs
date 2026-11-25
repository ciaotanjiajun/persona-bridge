/* 量布局 | 用无头浏览器把两个控制台真渲染一遍，量「有没有错位」。
 *
 * 为什么有这个东西：2026-11-24 用户连着两张截图说「组件和文字错位」，我这边只能读 CSS 猜，
 * 猜了三轮都没猜准（`#evuin` 根本没穿上下拉的皮、弹层那两个框压根没有样式、
 * 人格下拉被脚本插在卡头底下单独一行 —— 全是读代码读不出来的）。所以装了无头浏览器。
 *
 * 它查三类硬伤（只查「一行里摆着几个控件」的容器，不查像素级细节）：
 *   ① 重叠：同一行的兄弟节点矩形真的压在一起（>1.5px）
 *   ② 中线不齐：同一行里两个控件的垂直中线差 >2px（以前「看着差半行」就是这种）
 *   ③ 裸控件：出现没穿上 md 皮的 input / select / textarea
 *   ④ 高度翻倍：同行控件高度差 >8px（一般是标签折行把整条 header 撑高了）
 *   ⑤ 数值没成列：同一块里该落在同一根右竖线上的数值，右边缘差 >1.5px
 *      （分组行的「N 项」跟着组名长短跑、芯片里的数字贴着标签跑、kv 的值右边参差）
 *
 * 跑法（要先有 puppeteer + chromium，装在 ~/.local/share/布局自检/）：
 *     node 连接/共享/量布局.mjs [截图目录]
 *     KUAN=1440,800 node 连接/共享/量布局.mjs        # 指定窗口宽度
 * 退出码：0 = 全过；1 = 有硬伤。
 */
import fs from 'node:fs';
import 档 from 'node:module';
const 要 = 档.createRequire(import.meta.url);
const 装处 = process.env.布局自检目录
  || (process.env.HOME + '/.local/share/布局自检/node_modules/puppeteer');
const puppeteer = 要(装处);

const 截图目录 = process.argv[2] || '/tmp/布局';
fs.mkdirSync(截图目录, { recursive: true });
const 宽度们 = (process.env.KUAN || '1440,1140,800').split(',').map(Number);

/* ---------------- 页面里跑的检查器 ---------------- */
const 检查器 = () => {
  const 行容器 = ['header', '.segbar', '.logrow', '.logbar', '.form', '.arow', '.afg',
    '.sechd', '.pform', '.nfrow', '.lookrow', '.lookslot', '.param-row', '.eprow',
    '.platsec', '.platacts', '.top', '.head', '.acts', '.kv', '.links', '.ck', '.loginbar',
    /* 2026-11-24 补：字段表里「标签 + 控件」那一行（.pitem）、列表控件里的对象行
       （.param-object）、一行小字配时间的（.mono）、清单一行两格（.list2 > div）。
       这几类是「控件和文字错位」最容易复发的地方，以前没量过。 */
    '.pitem', '.param-object', '.mono', '.memline', '.pfoot'];
  const 圆 = (r) => ({ x: +r.x.toFixed(1), y: +r.y.toFixed(1), w: +r.width.toFixed(1), h: +r.height.toFixed(1) });
  const 名 = (el) => {
    let s = el.tagName.toLowerCase();
    if (el.id) s += '#' + el.id;
    if (el.className && typeof el.className === 'string') {
      const c = el.className.trim().split(/\s+/).filter(Boolean).slice(0, 3).join('.');
      if (c) s += '.' + c;
    }
    return s;
  };
  const 可见 = (el) => {
    const r = el.getBoundingClientRect();
    if (r.width < 0.5 || r.height < 0.5) return false;
    const cs = getComputedStyle(el);
    return cs.visibility !== 'hidden' && cs.display !== 'none' && +cs.opacity > 0.05;
  };
  const 有字 = (el) => (el.textContent || '').trim().length > 0
    || el.matches('input,select,textarea,md-outlined-select,md-outlined-text-field,md-switch,button');
  const 结果 = { 页: document.querySelector('.tabpage.on')?.id || '(无)', 行: [], 裸: [], 高: [], 列: [] };

  const 见过 = new Set();
  for (const 选 of 行容器) {
    for (const 容 of document.querySelectorAll(选)) {
      if (见过.has(容) || !可见(容)) continue;
      见过.add(容);
      const 子 = Array.from(容.children).filter((c) => 可见(c) && 有字(c));
      if (子.length < 2) continue;
      const 项 = 子.map((c) => ({ 谁: 名(c), r: 圆(c.getBoundingClientRect()) }));
      const 叠 = [];
      const 中线差 = [];
      for (let i = 0; i < 项.length; i++) {
        for (let j = i + 1; j < 项.length; j++) {
          const a = 项[i].r, b = 项[j].r;
          const ox = Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x);
          const oy = Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y);
          if (ox > 1.5 && oy > 1.5) 叠.push(项[i].谁 + ' × ' + 项[j].谁 + ' 叠 ' + ox.toFixed(0) + '×' + oy.toFixed(0));
          if (ox <= 1.5 && oy > 1.5) {
            const 差 = Math.abs((a.y + a.h / 2) - (b.y + b.h / 2));
            if (差 > 2) 中线差.push(项[i].谁 + ' | ' + 项[j].谁 + ' 中线差 ' + 差.toFixed(1) + 'px');
          }
        }
      }
      if (叠.length || 中线差.length) {
        结果.行.push({ 容: 名(容), 子: 项.map((x) => x.谁 + ' ' + JSON.stringify(x.r)), 叠, 中线差 });
      }
    }
  }

  for (const el of document.querySelectorAll('input,select,textarea')) {
    if (!可见(el)) continue;
    const 皮 = el.closest('.sel, .field, .logsel, .sheet, .pform, .param-row, .eprow');
    const 有类 = /(^|\s)(pin|pnum|ptext|dbgin|dbgbody|ro)(\s|$)/.test(el.className || '');
    if (!皮 && !有类) 结果.裸.push(名(el) + ' ' + JSON.stringify(圆(el.getBoundingClientRect())));
  }

  const 是控件 = (el) => /^MD-/.test(el.tagName)
    || el.matches('input,select,textarea,button,label.switch,span.滑组,.sel,.selbox');
  for (const 容 of document.querySelectorAll('.segbar, .logrow, .arow, .ck, header, .loginbar')) {
    if (!可见(容)) continue;
    const 子 = Array.from(容.children).filter((c) => 可见(c) && 是控件(c));
    if (子.length < 2) continue;
    const 高们 = 子.map((c) => ({ 谁: 名(c), h: +c.getBoundingClientRect().height.toFixed(1) }));
    const 最大 = Math.max(...高们.map((x) => x.h)), 最小 = Math.min(...高们.map((x) => x.h));
    if (最大 - 最小 > 8) 结果.高.push(名(容) + '：' + 高们.map((x) => x.谁 + '=' + x.h).join(' , '));
  }
  /* ⑤ 数值没成一列：同一块里该挤在同一根右竖线上的东西，右边缘却差着。
     2026-11-24 用户六张截图说的「不是说了统一字数或者字符对齐的吗」就是这一类：
     分组行的「N 项」跟着组名长短跑、芯片里的数字贴着标签跑、kv 的值左边起头右边参差。
     规矩定成「数值靠右收尾」，所以拿右边缘比 —— 差超过 1.5px 就算没对齐。 */
  const 齐 = (谁, 们) => {
    if (们.length < 2) return;
    const 边 = 们.map((x) => +(x.getBoundingClientRect().x + x.getBoundingClientRect().width).toFixed(1));
    const 差 = Math.max(...边) - Math.min(...边);
    if (差 > 1.5) 结果.列.push(谁 + '：右边缘 ' + 边.join(' / ') + '（差 ' + 差.toFixed(1) + 'px）');
  };
  for (const 块 of document.querySelectorAll('.stat .kv')) {
    // 四列网格里的值按列分组（奇数列 = 第一对的值，偶数列 = 第二对的值）
    const 值们 = [...块.querySelectorAll('b')];
    齐('统计卡值列(①)', 值们.filter((_, i) => i % 2 === 0));
    齐('统计卡值列(②)', 值们.filter((_, i) => i % 2 === 1));
  }
  for (const 块 of document.querySelectorAll('.list2')) {
    /* 两列版（.list2.两列）本来就有两根右竖线，各列各比各的 —— 按网格列号分组，
       不能把两列混成一组比（那样永远差着半个卡片宽）。 */
    const 列数 = (getComputedStyle(块).gridTemplateColumns || '').split(/\s+/).filter(Boolean).length || 1;
    const 值们 = [...块.querySelectorAll(':scope > div > i')];
    for (let c = 0; c < 列数; c++) {
      齐('清单数值列 ' + 名(块) + (列数 > 1 ? ' 第' + (c + 1) + '列' : ''),
        值们.filter((_, i) => i % 列数 === c));
    }
  }
  for (const 块 of document.querySelectorAll('.pform, #ext_list')) {
    齐('分组行计数列 ' + 名(块), [...块.querySelectorAll('.pgrp > summary > .cnt')]);
  }
  return 结果;
};

const 页清单 = [
  { 址: 'http://127.0.0.1:8000/', 名: '连接', 标: 'L',
    页: ['page-ov', 'page-acc', 'page-dbg', 'page-log', 'page-ev', 'page-out', 'page-cfg'] },
  { 址: 'http://127.0.0.1:8100/', 名: '机器人', 标: 'B',
    页: ['page-ov', 'page-plat', 'page-chat', 'page-log', 'page-folk', 'page-ext',
      'page-mem', 'page-mood', 'page-model', 'page-cfg'] },
];

const 浏览器 = await puppeteer.launch({ headless: true, args: ['--no-sandbox'] });
let 硬伤 = 0, 软 = 0;
for (const 宽 of 宽度们) {
  for (const { 址, 名, 标, 页 } of 页清单) {
    const 标签 = await 浏览器.newPage();
    await 标签.setViewport({ width: 宽, height: 950 });
    await 标签.goto(址, { waitUntil: 'networkidle2', timeout: 30000 });
    await new Promise((r) => setTimeout(r, 1200));
    console.log('\n======== ' + 名 + '控制台 | 窗口 ' + 宽 + ' ========');
    for (const id of 页) {
      await 标签.evaluate((i) => {
        const 项 = document.querySelector('#tabs md-item[data-to="' + i + '"]');
        if (项) 项.click();
      }, id);
      await new Promise((r) => setTimeout(r, 900));
      /* 字段表是 <details>，默认收起 —— 收着的时候里面一行都不渲染，
         量了也是白量。所以先全摊开再量：用户真看的那一屏就是摊开的样子。 */
      await 标签.evaluate(() => document.querySelectorAll('details.pgrp').forEach((d) => { d.open = true; }));
      await new Promise((r) => setTimeout(r, 400));
      const 果 = await 标签.evaluate(检查器);
      const 坏 = 果.行.length + 果.裸.length;
      const 数 = 坏 + 果.高.length + 果.列.length;
      硬伤 += 坏 + 果.列.length; 软 += 果.高.length;
      console.log('--- ' + id + (数 ? '  ⚠ ' + 数 + ' 处' : '  ✓'));
      for (const x of 果.行) {
        console.log('   [行] ' + x.容 + '\n        子：' + x.子.join(' | '));
        for (const s of x.叠) console.log('        ✗ 重叠：' + s);
        for (const s of x.中线差) console.log('        ✗ 中线：' + s);
      }
      for (const s of 果.裸) console.log('   [裸控件] ' + s);
      for (const s of 果.高) console.log('   [高度不一致] ' + s);
      for (const s of 果.列) console.log('   [数值没成列] ' + s);
      await 标签.screenshot({ path: 截图目录 + '/' + 标 + '-' + 宽 + '-' + id + '.png' });
    }
    /* 插件扩展的「细则」段单独量一次：它藏在段控后面，逐页截图那一轮看不到。
       （2026-11-24 起 人格页不再摊 行为规则，那 141 个数值搬到了这一段的字段表里） */
    if (名 === '机器人') {
      await 标签.evaluate(() => {
        const 页项 = document.querySelector('#tabs md-item[data-to="page-ext"]');
        if (页项) 页项.click();
        const 段 = document.querySelectorAll('#ext_seg md-outlined-segmented-button');
        if (段[1]) 段[1].click();
      });
      await new Promise((r) => setTimeout(r, 900));
      await 标签.evaluate(() => document.querySelectorAll('details.pgrp').forEach((d) => { d.open = true; }));
      await new Promise((r) => setTimeout(r, 400));
      const 果 = await 标签.evaluate(检查器);
      const 数 = 果.行.length + 果.裸.length + 果.高.length + 果.列.length;
      硬伤 += 果.行.length + 果.裸.length + 果.列.length; 软 += 果.高.length;
      console.log('--- page-ext · 细则段' + (数 ? '  ⚠ ' + 数 + ' 处' : '  ✓'));
      for (const s of 果.裸) console.log('   [裸控件] ' + s);
      for (const s of 果.高) console.log('   [高度不一致] ' + s);
      for (const s of 果.列) console.log('   [数值没成列] ' + s);
      for (const x of 果.行) console.log('   [行] ' + x.容);
      await 标签.screenshot({ path: 截图目录 + '/' + 标 + '-' + 宽 + '-page-ext-细则.png' });
    }

    if (名 === '连接') {      // 弹层单独摆一次：它不在 tabpage 里
      await 标签.evaluate(() => document.querySelector('#tabs md-item[data-to="page-acc"]').click());
      await new Promise((r) => setTimeout(r, 700));
      await 标签.evaluate(() => { const b = document.getElementById('accadd'); if (b) b.click(); });
      await new Promise((r) => setTimeout(r, 700));
      const 果 = await 标签.evaluate(检查器);
      const 数 = 果.行.length + 果.裸.length + 果.高.length + 果.列.length;
      硬伤 += 果.行.length + 果.裸.length + 果.列.length; 软 += 果.高.length;
      console.log('--- 弹层「加一个号」' + (数 ? '  ⚠ ' + 数 + ' 处' : '  ✓'));
      for (const x of 果.行) {
        console.log('   [行] ' + x.容 + '\n        子：' + x.子.join(' | '));
        for (const s of x.叠) console.log('        ✗ 重叠：' + s);
        for (const s of x.中线差) console.log('        ✗ 中线：' + s);
      }
      for (const s of 果.裸) console.log('   [裸控件] ' + s);
      for (const s of 果.高) console.log('   [高度不一致] ' + s);
      for (const s of 果.列) console.log('   [数值没成列] ' + s);
      await 标签.screenshot({ path: 截图目录 + '/' + 标 + '-' + 宽 + '-加一个号.png' });
    }
    await 标签.close();
  }
}
await 浏览器.close();
console.log('\n硬伤（重叠 / 中线 / 裸控件 / 数值没成列）：' + 硬伤 + ' 处；参考（同行控件高度差）：' + 软 + ' 处');
console.log('截图在 ' + 截图目录);
process.exit(硬伤 ? 1 : 0);
