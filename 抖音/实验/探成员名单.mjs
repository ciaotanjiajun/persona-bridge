#!/usr/bin/env node
/** 探成员名单 —— @ 面板上那 152 个昵称是**哪个接口**给的？
 *
 * 探成员接口 那次只抓到了情绪包/心跳（Network.enable 开在点开群之后，早期的请求漏了）。
 * 这次从页面刚开就抓，并且**把响应体也读出来**，在里面搜 nickname/群成员的味道。
 *
 * 只读：不点、不发、只抓包。
 */
import { createRequire } from 'node:module'
import { readFileSync } from 'node:fs'
import { 启动选项 } from '../协议层/找浏览器.mjs'

const argv = process.argv.slice(2)
const 取 = (k, d = '') => { const i = argv.indexOf(k); return i >= 0 && i + 1 < argv.length ? argv[i + 1] : d }
const 资料目录 = 取('--profile'); const cookie文件 = 取('--cookie'); const 群目标 = 取('--群')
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
const 结果 = { ok: false, 看头: [], 有名字的: [] }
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
  const 会话 = await 页.createCDPSession()
  await 会话.send('Network.enable')
  const 抓 = new Map()
  会话.on('Network.responseReceived', (e) => {
    const u = (e.response && e.response.url) || ''
    if (!/douyin\.com/.test(u)) return
    if (/\.(png|jpg|jpeg|webp|js|css|woff2?|svg|gif|ico)$/.test(u)) return
    抓.set(e.requestId, { 地址: u, 类型: e.response && e.response.mimeType, 状态: e.response && e.response.status })
  })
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
  await 睡(6000)                       // 让群会话把该拉的都拉完
  // 把每条响应体读出来，搜 nickname
  for (const [号, 头] of 抓) {
    结果.看头.push({ 状态: 头.状态, 类型: 头.类型, 地址: 头.地址.slice(0, 130) })
    if (!/json/.test(String(头.类型))) continue
    let 体 = ''
    try {
      const r = await 会话.send('Network.getResponseBody', { requestId: 号 })
      体 = r.body || ''
      if (r.base64Encoded) 体 = Buffer.from(体, 'base64').toString('utf8')
    } catch { continue }
    if (!/nickname/i.test(体)) continue
    const 名们 = (体.match(/"nickname"\s*:\s*"[^"]{1,30}"/g) || []).slice(0, 6)
    结果.有名字的.push({ 地址: 头.地址.slice(-260), 全url长: 头.地址.length, 大小: 体.length, 名们 })
  }
  结果.ok = true
} catch (e) { 结果.说明 = String((e && e.message) || e).slice(0, 300) }
finally { try { await 浏览器.close() } catch { /* */ } }
说(结果)
