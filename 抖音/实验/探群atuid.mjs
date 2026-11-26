#!/usr/bin/env node
/** 探群atuid —— 群里 @ 出来的那个成员面板，每一行背后有没有 **uid**？
 *
 * 为什么要问：协议端收到的群消息只有发送者的数字 uid，没有群昵称；
 * 要在群里 @ 回他，就得有 uid → 群昵称 的对照。会话列表只给私信对端，
 * 群成员名册只有这个 @ 面板上有 —— 所以去扒它的 React props。
 *
 * 只读：敲 @、扒 props、不点、不发、按 Esc。
 */
import { createRequire } from 'node:module'
import { readFileSync } from 'node:fs'
import { 启动选项 } from '../协议层/找浏览器.mjs'

const argv = process.argv.slice(2)
const 取 = (k, d = '') => { const i = argv.indexOf(k); return i >= 0 && i + 1 < argv.length ? argv[i + 1] : d }
const 资料目录 = 取('--profile'); const cookie文件 = 取('--cookie'); const 群目标 = 取('--群')
const 筛 = 取('--筛')
const 排 = () => {
  for (const c of [process.env.DOUYIN_PUPPETEER,
    process.env.HOME + '/.local/share/布局自检/node_modules/puppeteer'].filter(Boolean)) {
    try { return createRequire(import.meta.url)(c) } catch { /* */ }
  }
  return null
}
const puppeteer = 排(); const 睡 = (ms) => new Promise((r) => setTimeout(r, ms))
const 说 = (o) => { console.log(JSON.stringify(o, null, 1)); process.exitCode = o.ok ? 0 : 1 }
const { 参 } = 启动选项({ headless: true, 资料目录 })
const 浏览器 = await puppeteer.launch(参)
const 页 = (await 浏览器.pages())[0] || await 浏览器.newPage()
const 结果 = { ok: false }
try {
  if (cookie文件) {
    let 原 = {}
    try { 原 = JSON.parse(readFileSync(cookie文件, 'utf8')) } catch { 原 = {} }
    const 要 = Object.entries(原).filter(([, v]) => v)
    if (要.length) {
      await 页.goto('https://www.douyin.com/', { waitUntil: 'domcontentloaded', timeout: 60000 })
      const 到点 = Math.floor(Date.now() / 1000) + 30 * 86400
      for (const [名, 值] of 要) for (const 域 of ['.douyin.com', 'www.douyin.com']) {
        try {
          await 浏览器.setCookie({ name: 名, value: String(值), domain: 域, path: '/',
            secure: true, httpOnly: true, sameSite: 'Lax', expires: 到点 })
        } catch { /* */ }
      }
    }
  }
  await 页.goto('https://www.douyin.com/chat', { waitUntil: 'domcontentloaded', timeout: 60000 })
  for (let i = 0; i < 25; i++) {
    const n = await 页.evaluate(() => document.querySelectorAll('[data-e2e="conversation-item"]').length)
    if (n) break
    await 睡(1000)
  }
  const 点 = await 页.evaluate((名) => {
    const 净 = (s) => String(s || '').replace(/\s+/g, '')
    const 行们 = Array.prototype.slice.call(document.querySelectorAll('[data-e2e="conversation-item"]'))
    const 行 = (名 ? 行们.filter((n) => 净(n.innerText).includes(净(名))) : 行们)[0]
    if (!行) return null
    const r = 行.getBoundingClientRect()
    return { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) }
  }, 群目标)
  if (!点) throw new Error('找不到会话行')
  await 页.mouse.click(点.x, 点.y)
  await 睡(2500)
  const 框 = await 页.evaluate(() => {
    const 框们 = Array.prototype.slice.call(document.querySelectorAll('[contenteditable="true"], textarea'))
      .filter((e) => { const r = e.getBoundingClientRect(); return r.width > 80 && r.height > 10 })
    const 选 = 框们.sort((a, b) => {
      const ra = a.getBoundingClientRect(), rb = b.getBoundingClientRect()
      return (rb.bottom - ra.bottom) || (rb.width - ra.width)
    })[0]
    if (!选) return null
    选.setAttribute('data-探框', '1')
    const r = 选.getBoundingClientRect()
    return { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) }
  })
  if (!框) throw new Error('找不到输入框')
  await 页.mouse.click(框.x, 框.y)
  await 睡(600)
  await 页.keyboard.type('@', { delay: 150 })
  await 睡(2000)
  if (筛) { await 页.keyboard.type(筛, { delay: 120 }); await 睡(1500) }

  结果.面板 = await 页.evaluate(() => {
    const 净 = (s) => String(s || '').replace(/\s+/g, '').trim()
    const 框 = Array.prototype.slice
      .call(document.querySelectorAll('[class*="mentionContainer" i], [class*="Mention"]'))
      .filter((e) => { const r = e.getBoundingClientRect(); return r.width > 120 && r.height > 40 }).pop()
    if (!框) return { 没面板: true }
    const 键 = Object.keys(框).find((k) => k.indexOf('__reactFiber$') === 0)
    const 起 = 键 ? 框[键] : null
    if (!起) return { 没有fiber: true }
    // 往下走这棵子树：谁手里握着「一串带 nickname 的对象」，那串就是群成员名册
    const 线索 = []
    const 像名册 = (v) => Array.isArray(v) && v.length && v[0] && typeof v[0] === 'object'
      && Object.keys(v[0]).some((k) => /^(nickname|nickName|nick|displayName|userName)$/i.test(k))
    let 数 = 0
    const 走 = (f, 深) => {
      if (!f || 深 > 12 || 数 > 4000 || 线索.length > 6) return
      数++
      const p = f.memoizedProps
      if (p && typeof p === 'object') {
        for (const k of Object.keys(p).slice(0, 30)) {
          const v = p[k]
          if (像名册(v)) {
            线索.push({ 键: k, 条数: v.length, 样本: v.slice(0, 3).map((o) => {
              const 出 = {}
              for (const kk of Object.keys(o).slice(0, 30)) {
                if (/uid|nick|name|Name|avatar/i.test(kk)) 出[kk] = String(o[kk]).slice(0, 40)
              }
              return 出
            }) })
          }
        }
      }
      走(f.child, 深 + 1)
      走(f.sibling, 深)
    }
    走(起.child, 0)
    if (!线索.length) {
      // 兜底：面板里每个名字叶子自己的 __reactProps$ 看看
      const 叶 = Array.prototype.slice.call(框.querySelectorAll('div,span,li'))
        .filter((e) => e.children.length === 0 && 净(e.innerText) && 净(e.innerText) !== '群主')[0]
      let 上 = 叶, 深 = 0
      const 兜 = []
      while (上 && 深 < 8) {
        const k2 = Object.keys(上).find((k) => k.indexOf('__reactProps$') === 0)
        if (k2) 兜.push({ 深, 标: 上.tagName, 键们: Object.keys(上[k2]).slice(0, 20) })
        上 = 上.parentElement; 深++
      }
      return { 框类: String(框.className || '').slice(0, 60), 没名册: true, 兜 }
    }
    return { 框类: String(框.className || '').slice(0, 60), 线索: 线索.slice(0, 6) }
  })
  await 页.keyboard.press('Escape')
  结果.ok = true
} catch (e) { 结果.说明 = String((e && e.message) || e).slice(0, 300) }
finally { try { await 浏览器.close() } catch { /* */ } }
说(结果)
