#!/usr/bin/env node
/**
 * 扫码就点.mjs —— 用**这个浏览器自己扫码登录**，然后**同一个会话里**立刻点一次赞。
 *
 * 为什么要这么绕（2026-11-26 查到的新线索）
 * ---------------------------------------------------------------------------
 * 抖音的 web 接口有 `ArgusSecurityPlugin` 在把关：纯 HTTP 打
 * `/aweme/v1/web/aweme/favorite/` 会直接 `403 Blocked by ArgusSecurityPlugin
 * Uifid Not Found`。也就是说 **uifid 是硬门槛**，而 uifid 与**登录态是绑在一起的**。
 *
 * 我们现在的做法暴露了一个隐患：`账号信息.yaml` 里那份 cookie 只有
 * `sessionid / sessionid_ss / sid_guard / ttwid / passport_csrf_token / odin_tt /
 * uid_tt / sid_tt` —— **没有 UIFID / UIFID_TEMP / msToken / webid**。
 * 把它注进一个「新 profile」之后，登录态和这台浏览器的 uifid 未必是同一套。
 * 读接口宽松（照样回 status_code=0），写接口（点赞/收藏/关注）就可能被静默丢弃 ——
 * 现象正好是「回执 is_digg=1、按钮变蓝、服务端不算数」。
 *
 * 所以要验的假设是：**让抖音自己在这个 profile 里完成一次扫码登录，
 * 把 sessionid 和当前 uifid 绑成一套，然后同一个会话里立刻点赞。**
 *
 * 步骤：起有头窗口 → 打开登录二维码 → 等人扫 → 轮询 profile/self →
 *       登上了就立刻点赞当前推荐流作品 → 查 favorite 列表与喜欢数 → 全写进日志。
 *
 * 输出：一行 JSON + 中途日志走 stderr。用法：
 *   node 扫码就点.mjs --profile <资料目录> [--等 300]
 */

import { createRequire } from 'node:module'
import { 启动选项 } from '../协议层/找浏览器.mjs'

const argv = process.argv.slice(2)
const 取 = (k, d = '') => {
  const i = argv.indexOf(k)
  return i >= 0 && i + 1 < argv.length ? argv[i + 1] : d
}
const 资料目录 = 取('--profile')
const 等秒 = Math.max(30, Number(取('--等', '300')) || 300)

const 排 = () => {
  for (const c of [process.env.DOUYIN_PUPPETEER, process.env.HOME + '/.local/share/布局自检/node_modules/puppeteer'].filter(Boolean)) {
    try { return createRequire(import.meta.url)(c) } catch { /* */ }
  }
}
const puppeteer = 排()
if (!puppeteer) { console.log(JSON.stringify({ ok: false, 说明: '找不到 puppeteer' })); process.exit(1) }
const 睡 = (ms) => new Promise((r) => setTimeout(r, ms))
const 说 = (o) => { console.log(JSON.stringify(o, null, 1)); process.exitCode = o.ok ? 0 : 1 }
const 日志 = (...a) => console.error('[扫码就点]', ...a)

const COMMON = 'device_platform=webapp&aid=6383&channel=channel_pc_web&pc_client_type=1'
  + '&version_code=190500&version_name=19.5.0&cookie_enabled=true&screen_width=1920'
  + '&screen_height=1080&browser_language=zh-CN&browser_platform=Win32&browser_name=Chrome'
  + '&browser_version=130.0.0.0&engine_name=Blink&engine_version=130.0.0.0&os_name=Windows'
  + '&os_version=10&platform=PC'
const 推荐页 = 'https://www.douyin.com/?recommend=1&from_nav=1'

const { 参, 挑了 } = 启动选项({ headless: false, 资料目录 })
const 浏览器 = await puppeteer.launch(参)
const 页 = (await 浏览器.pages())[0] || await 浏览器.newPage()
await 页.setUserAgent?.('Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 ' +
  '(KHTML, like Gecko) Chrome/147.0.0.0 Safari/537.36')

const 结果 = { ok: false, 浏览器: 挑了.说明, 登录: null, uifid: null,
  请求体: '', 回执: null, 喜欢数: null, 列表条数: null, 含目标: false, 说明: '' }

/** 当前登录身份（带 COMMON；不带会一律回 status_code=8） */
const 查我 = () => 页.evaluate(async (q) => {
  try {
    const r = await fetch('/aweme/v1/web/user/profile/self/?' + q, { credentials: 'include' })
    const j = await r.json()
    const u = (j && j.user) || {}
    return { status_code: j && j.status_code, uid: String(u.uid || ''), 昵称: String(u.nickname || ''),
      sec_uid: String(u.sec_uid || ''), 喜欢数: u.favoriting_count }
  } catch (e) { return { 错: String(e).slice(0, 100) } }
}, COMMON)

/** 打开登录二维码：按文字找那颗「登录」，点不到就靠人自己点 */
const 点登录 = async () => {
  for (let i = 0; i < 6; i++) {
    const 位 = await 页.evaluate(() => {
      const 们 = [...document.querySelectorAll('button,div,span,a')]
        .filter((e) => {
          const t = String(e.innerText || '').replace(/\s+/g, '')
          if (t !== '登录' && t !== '立即登录' && t !== '登录/注册') return false
          const r = e.getBoundingClientRect()
          return r.width > 0 && r.height > 0 && r.width < 200
        })
      const 见 = 们[0]
      if (!见) return null
      const r = 见.getBoundingClientRect()
      return { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2), 文: String(见.innerText).slice(0, 8) }
    })
    if (位) {
      await 页.mouse.click(位.x, 位.y)
      await 睡(2000)
      const 开 = await 页.evaluate(() => (String(document.body && document.body.innerText || '')).includes('扫码登录'))
      if (开) return true
    }
    await 睡(1500)
  }
  return false
}

try {
  // 清掉可能残留的旧登录态（这次要的是「浏览器自己登」）
  await 页.goto('https://www.douyin.com/', { waitUntil: 'domcontentloaded', timeout: 60000 })
  await 睡(4000)
  let 我 = await 查我()
  结果.登录 = 我
  if (!我.uid) {
    日志('还没登录，打开二维码…')
    const 开了 = await 点登录()
    日志(开了 ? '二维码应该出来了，等人扫' : '没自动点到「登录」——请自己在窗口里点一下登录按钮')
    const 截止 = Date.now() + 等秒 * 1000
    while (Date.now() < 截止 && !我.uid) {
      await 睡(2500)
      我 = await 查我()
    }
    结果.登录 = 我
  }
  if (!我.uid) throw new Error('等 ' + 等秒 + ' 秒没扫上（或卡在验证）')

  日志('登上了：' + 我.昵称 + ' / ' + 我.uid)
  // uifid 是哪套（这次是浏览器自己写的，应该和登录态同源）
  结果.uifid = await 页.evaluate(() => {
    const 取 = (n) => { const m = document.cookie.match(new RegExp('(?:^|; )' + n + '=([^;]*)')); return m ? m[1] : '' }
    return { UIFID: 取('UIFID'), UIFID_TEMP: 取('UIFID_TEMP'), ttwid: 取('ttwid').slice(0, 28) }
  })

  // ---------------------------------------------------------------- 立刻点赞
  await 页.goto(推荐页, { waitUntil: 'domcontentloaded', timeout: 60000 })
  await 睡(9000)
  await 页.evaluate(() => {
    const v = [...document.querySelectorAll('video')].find((x) => x.getBoundingClientRect().width > 200)
    if (v) { try { v.muted = true; v.play() } catch { /* */ } }
  })
  await 睡(3000)

  const 作品id = await 页.evaluate(() => {
    const c = document.querySelector('[data-e2e="feed-active-video"]')
    return c ? String(c.getAttribute('data-e2e-vid') || '') : ''
  })
  结果.作品id = 作品id

  let 回执 = null
  let 请求体 = ''
  const 听求 = (req) => { if (req.url().includes('/commit/item/digg/')) { 请求体 = req.postData() || ''; 回执 = null } }
  const 听回 = async (res) => {
    if (res.url().includes('/commit/item/digg/')) { try { 回执 = await res.json() } catch { /* */ } }
  }
  页.on('request', 听求)
  页.on('response', 听回)
  const 位 = await 页.evaluate(() => {
    const 见 = [...document.querySelectorAll('[data-e2e="video-player-digg"]')]
      .find((e) => { const r = e.getBoundingClientRect(); return r.width > 4 && r.height > 4 })
    if (!见) return null
    const r = 见.getBoundingClientRect()
    return { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2),
      态: 见.getAttribute('data-e2e-state') }
  })
  结果.按钮 = 位
  if (位) {
    for (let 次 = 1; 次 <= 3 && !回执; 次++) {
      await 页.mouse.click(位.x, 位.y)
      for (let i = 0; i < 12 && !回执; i++) await 睡(600)
    }
  }
  页.off('request', 听求)
  页.off('response', 听回)
  结果.请求体 = 请求体
  结果.回执 = 回执
  结果.点完后 = await 页.evaluate(() => {
    const 见 = [...document.querySelectorAll('[data-e2e="video-player-digg"]')]
      .find((e) => { const r = e.getBoundingClientRect(); return r.width > 4 && r.height > 4 })
    return 见 ? 见.getAttribute('data-e2e-state') : null
  })

  // ---------------------------------------------------------------- 落地校验
  for (let 次 = 0; 次 < 4; 次++) {
    await 睡(4000)
    const 我2 = await 查我()
    结果.喜欢数 = 我2.喜欢数
    const 列 = await 页.evaluate(async ({ q, sec }) => {
      const r = await fetch('/aweme/v1/web/aweme/favorite/?' + q + '&count=20&max_cursor=0'
        + '&sec_user_id=' + encodeURIComponent(sec), { credentials: 'include' })
      const j = await r.json()
      const a = Array.isArray(j.aweme_list) ? j.aweme_list : []
      return { status_code: j.status_code, ids: a.map((x) => String(x.aweme_id || '')), 条数: a.length }
    }, { q: COMMON, sec: 我.sec_uid })
    结果.列表条数 = 列.条数
    结果.列表 = 列
    if (作品id && (列.ids || []).includes(作品id)) { 结果.含目标 = true; break }
  }

  结果.ok = true
  结果.说明 = 结果.含目标
    ? '✅ 点赞落地了（浏览器自己扫码登录之后，喜欢列表里看得见）'
    : '❌ 自己扫码登录之后还是不落地（喜欢数 ' + 结果.喜欢数 + '，列表 ' + 结果.列表条数 + ' 条）'
} catch (e) {
  结果.说明 = String(e && e.message || e).slice(0, 200)
} finally {
  try { await 页.screenshot({ path: '/tmp/扫码就点.png' }) } catch { /* */ }
  try { await 浏览器.close() } catch { /* */ }
}
说(结果)
