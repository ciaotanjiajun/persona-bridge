#!/usr/bin/env node
/**
 * 探分享.mjs —— 只读探针：抖音网页版的「把这条作品发给某个私信会话」到底有没有入口。
 *
 * 参考 LockyBee/dsh-douyin-agent 的「自主分享」：它走的是**官方分享面板**发作品卡片
 * （README：「通过官方面板发送当前实际观察作品的卡片，按平台稳定身份绑定收件人」）。
 * 我们这边现在只能发纯文本私信，发不了卡片，所以先把入口摸清楚：
 *
 *   ① 视频右侧有没有「分享」按钮（data-e2e 是什么）
 *   ② 点开之后面板里都有什么（复制链接/微信/QQ/私信…）
 *   ③ 里面那一条能不能选中会话、会话列表长什么样
 *
 * 全程**不发任何东西**：只点开面板、读文字、关掉。
 *
 * 用法：node 探分享.mjs --profile <资料> --作品 <id> [--有头] [--截图 /tmp/x.png]
 */

import { createRequire } from 'node:module'
import { 启动选项 } from '../协议层/找浏览器.mjs'

const argv = process.argv.slice(2)
const 取 = (k, d = '') => {
  const i = argv.indexOf(k)
  return i >= 0 && i + 1 < argv.length ? argv[i + 1] : d
}
const 资料目录 = 取('--profile')
const 作品指定 = 取('--作品')
const 截图 = 取('--截图', '/tmp/探分享.png')
const 有头 = argv.includes('--有头')

const 排 = () => {
  for (const c of [process.env.DOUYIN_PUPPETEER, process.env.HOME + '/.local/share/布局自检/node_modules/puppeteer'].filter(Boolean)) {
    try { return createRequire(import.meta.url)(c) } catch { /* */ }
  }
}
const puppeteer = 排()
const 睡 = (ms) => new Promise((r) => setTimeout(r, ms))
const 说 = (o) => { console.log(JSON.stringify(o, null, 1)); process.exitCode = o.ok ? 0 : 1 }

const { 参, 挑了 } = 启动选项({ headless: !有头, 资料目录 })
const 浏览器 = await puppeteer.launch(参)
const 页 = (await 浏览器.pages())[0] || await 浏览器.newPage()

const 结果 = { ok: false, 浏览器: 挑了.说明, 说明: '' }
try {
  if (!/^\d{10,30}$/.test(作品指定)) throw new Error('缺 --作品')
  await 页.goto('https://www.douyin.com/?modal_id=' + 作品指定, { waitUntil: 'domcontentloaded', timeout: 60000 })
  await 睡(8000)

  // ① 页面上所有 data-e2e 里带 share/forward 的
  结果.e2e项 = await 页.evaluate(() => {
    const 出 = []
    for (const e of document.querySelectorAll('[data-e2e]')) {
      const k = e.getAttribute('data-e2e') || ''
      if (!/share|forward|collect|digg|comment/i.test(k)) continue
      const r = e.getBoundingClientRect()
      出.push({ e2e: k, 宽: Math.round(r.width), 高: Math.round(r.height),
        文: String(e.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 20) })
    }
    return 出
  })

  // ② 优先用 data-e2e="video-player-share"（按钮上的文字是分享**数**，按文字找找不到）
  let 位 = await 页.evaluate(() => {
    const 见 = [...document.querySelectorAll('[data-e2e="video-player-share"]')]
      .find((e) => { const r = e.getBoundingClientRect(); return r.width > 4 && r.height > 4 })
    if (!见) return null
    const r = 见.getBoundingClientRect()
    return { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2), 靠: 'data-e2e' }
  })
  const 按文字 = await 页.evaluate(() => {
    const 们 = [...document.querySelectorAll('div,span,button,a')].filter((e) => {
      const t = String(e.innerText || '').replace(/\s+/g, '')
      if (!/^(分享|分享\d*)$/.test(t)) return false
      const r = e.getBoundingClientRect()
      return r.width > 0 && r.height > 0 && r.width < 120 && r.height < 120
    })
    const 见 = 们[0]
    if (!见) return null
    const r = 见.getBoundingClientRect()
    return { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2), 文: String(见.innerText).slice(0, 12),
      类: 见.className && String(见.className).slice(0, 60) }
  })
  if (!位) 位 = 按文字
  结果.分享按钮 = 位
  if (!位) throw new Error('右侧没找到「分享」按钮（可能这一版没有，或叫别的名字）')

  await 页.mouse.move(位.x, 位.y, { steps: 6 })
  await 睡(300)
  await 页.mouse.click(位.x, 位.y)
  await 睡(3500)
  await 页.screenshot({ path: 截图 })

  // ③ 面板里有什么
  结果.面板 = await 页.evaluate(() => {
    const 文 = String(document.body.innerText || '')
    const 行们 = 文.split('\n').map((s) => s.trim()).filter(Boolean)
    // 面板通常在弹层里：找 role=dialog / 含「复制链接」的那块
    const 框 = [...document.querySelectorAll('[role="dialog"],[class*="share"],[class*="Share"]')]
      .map((e) => ({ 类: String(e.className || '').slice(0, 80),
        文: String(e.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 400) }))
      .filter((x) => x.文)
    return {
      含复制链接: 文.includes('复制链接'),
      关键词: ['复制链接', '微信', '朋友圈', 'QQ', '私信', '发给朋友', '分享给朋友', '发送给朋友', '举报', '不感兴趣']
        .filter((k) => 文.includes(k)),
      弹层们: 框.slice(0, 4),
      全页尾巴: 行们.slice(-40),
    }
  })

  // 关掉面板（Esc），别留下任何状态
  await 页.keyboard.press('Escape')
  await 睡(800)
  结果.ok = true
  结果.说明 = '探完了（没发任何东西）'
} catch (e) {
  结果.说明 = String(e && e.message || e).slice(0, 200)
} finally {
  try { await 浏览器.close() } catch { /* */ }
}
说(结果)
