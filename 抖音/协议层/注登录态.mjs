#!/usr/bin/env node
/**
 * 注登录态.mjs —— 把 `账号信息.yaml` 里那份**已验证有效**的 cookie 注进浏览器资料。
 *
 * 为什么要这一步（2026-11-26 查出来的真事）：
 *   点「赞」的接口回 `is_digg=1`，可「喜欢」列表里没有 —— 之前记成「静默风控」。
 *   实测真正的原因是：**浏览器资料目录压根没登录**。
 *   profile 的 Cookies 库里 34 条抖音 cookie，没有一条 sessionid ——
 *   点赞、收藏、关注全是**游客**在点：前端乐观变蓝，服务端照收照样丢。
 *
 * 协议端用的是 yaml 里那份 cookie（走 HTTP，验过有效，昵称 喵呜），
 * 浏览器那条路（点赞/收藏/关注/评论/弹幕）走的是 profile —— 两边登录态没对上。
 *
 * 用过一次 CDP `Storage.setCookies`：**静默不落地**（构造 9 条、写进去 0 条）。
 * 改成 puppeteer 25 的 `browser.setCookie`，逐条写、逐条读回验。
 *
 * 用法（一般由 `浏览器登录态.py` 调，不手敲）：
 *   node 注登录态.mjs --profile <资料目录> --cookie <一段 json 文件> [--有头]
 */

import { readFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { 启动选项 } from './找浏览器.mjs'

const argv = process.argv.slice(2)
const 取 = (k, d = '') => {
  const i = argv.indexOf(k)
  return i >= 0 && i + 1 < argv.length ? argv[i + 1] : d
}
const 资料目录 = 取('--profile')
const cookie路 = 取('--cookie')
const 有头 = argv.includes('--有头')

const 排puppeteer = () => {
  const 候选 = [process.env.DOUYIN_PUPPETEER, process.env.HOME + '/.local/share/布局自检/node_modules/puppeteer'].filter(Boolean)
  for (const c of 候选) { try { return createRequire(import.meta.url)(c) } catch { /* */ } }
  return null
}
const puppeteer = 排puppeteer()
const 说 = (o) => { console.log(JSON.stringify(o, null, 1)); process.exitCode = o.ok ? 0 : 1 }
if (!puppeteer) { 说({ ok: false, 说明: '找不到 puppeteer' }); process.exit() }
if (!资料目录 || !cookie路) { 说({ ok: false, 说明: '缺 --profile 或 --cookie' }); process.exit() }

const 睡 = (ms) => new Promise((r) => setTimeout(r, ms))
const 原始 = JSON.parse(readFileSync(cookie路, 'utf8'))
const 到 = Math.floor(Date.now() / 1000) + 30 * 86400

const { 参, 挑了 } = 启动选项({ headless: !有头, 资料目录 })
const 浏览器 = await puppeteer.launch(参)
const 页 = (await 浏览器.pages())[0] || await 浏览器.newPage()
await 页.setUserAgent?.('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 ' +
  '(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36')

const 结果 = { ok: false, 浏览器: 挑了.说明, 写入: [], 登录: null, 说明: '' }
try {
  await 页.goto('https://www.douyin.com/', { waitUntil: 'domcontentloaded', timeout: 60000 })
  await 睡(2500)

  for (const [名, 值] of Object.entries(原始)) {
    if (!值) continue
    for (const 域 of ['.douyin.com', 'www.douyin.com']) {
      try {
        await 浏览器.setCookie({
          name: 名, value: String(值), domain: 域, path: '/',
          secure: true, httpOnly: true, sameSite: 'Lax', expires: 到,
        })
        结果.写入.push(名 + '@' + 域)
      } catch (e) {
        结果.写入.push(名 + '@' + 域 + ' ✗ ' + String(e && e.message || e).slice(0, 60))
      }
    }
  }

  // 读回：库/会话里到底有没有 sessionid
  const 现有 = await 浏览器.cookies('https://www.douyin.com/')
  结果.读回 = 现有.filter((c) => ['sessionid', 'sessionid_ss', 'sid_tt', 'uid_tt', 'odin_tt'].includes(c.name))
    .map((c) => c.name + '@' + c.domain)

  await 页.goto('https://www.douyin.com/', { waitUntil: 'domcontentloaded', timeout: 60000 })
  await 睡(4000)
  结果.登录 = await 页.evaluate(async () => {
    try {
      const r = await fetch('/aweme/v1/web/user/profile/self/', { credentials: 'include' })
      const j = await r.json()
      return { status_code: j.status_code, 昵称: j.user && j.user.nickname, uid: j.user && j.user.uid }
    } catch (e) { return { 错: String(e).slice(0, 120) } }
  })
  结果.ok = Number(结果.登录.status_code) === 0 && !!结果.登录.uid
  结果.说明 = 结果.ok ? '已登录：' + 结果.登录.昵称 : '注了 cookie 还是未登录（status_code=' + 结果.登录.status_code + '）'
} catch (e) {
  结果.说明 = String(e && e.message || e).slice(0, 200)
} finally {
  try { await 浏览器.close() } catch { /* */ }
}
说(结果)
