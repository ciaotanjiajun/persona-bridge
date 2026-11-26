#!/usr/bin/env node
/**
 * 点赞对照.mjs —— 同一条作品，两种入口各点一次，看**请求长得一样不一样、落地不落地**。
 *
 *   --页 detail   走 /video/<id>（作品详情页，评论/弹幕也在那，最像真人）
 *   --页 flow     走推荐流内联按钮
 *
 * 每次记：
 *   · 请求**完整 URL**（重点看有没有 a_bogus —— 没有签名，服务端很可能静默丢弃）
 *   · 请求体
 *   · 回执
 *   · 点击后按钮状态
 *   · 「喜欢」列表接口（/aweme/v1/web/aweme/favorite/）里的条数与 id
 *
 * 用法：node 点赞对照.mjs --profile <资料> [--作品 <id>] [--页 detail|flow] [--等 20]
 */

import { createRequire } from 'node:module'
import { 启动选项 } from '../协议层/找浏览器.mjs'

const argv = process.argv.slice(2)
const 取 = (k, d = '') => {
  const i = argv.indexOf(k)
  return i >= 0 && i + 1 < argv.length ? argv[i + 1] : d
}
const 有 = (k) => argv.includes(k)
const 资料目录 = 取('--profile')
const 作品指定 = 取('--作品')
const 页种 = 取('--页', 'detail')
const 等秒 = Math.max(0, Number(取('--等', '20')) || 20)
const 有头 = 有('--有头')
// --原UA：不覆盖 User-Agent（用系统浏览器原生那份）。
// 为什么要这个开关：我们一直把 UA 改成 Windows，可 URL 里的
// `browser_platform=Linux x86_64 / pc_libra_divert=Linux` 是浏览器自己报的 ——
// 两处对不上就是「自动化」的招牌。点赞这种高风险接口很可能是照这个吞的。
const 原UA = 有('--原UA')

const 排 = () => {
  for (const c of [process.env.DOUYIN_PUPPETEER, process.env.HOME + '/.local/share/布局自检/node_modules/puppeteer'].filter(Boolean)) {
    try { return createRequire(import.meta.url)(c) } catch { /* */ }
  }
}
const puppeteer = 排()
const 睡 = (ms) => new Promise((r) => setTimeout(r, ms))
const COMMON = 'device_platform=webapp&aid=6383&channel=channel_pc_web&pc_client_type=1'
  + '&version_code=190500&version_name=19.5.0&cookie_enabled=true&screen_width=1920'
  + '&screen_height=1080&browser_language=zh-CN&browser_platform=Win32&browser_name=Chrome'
  + '&browser_version=130.0.0.0&engine_name=Blink&engine_version=130.0.0.0&os_name=Windows'
  + '&os_version=10&platform=PC'

const 直连 = 有('--直连')
const { 参, 挑了 } = 启动选项({ headless: !有头, 资料目录 })
// --直连：绕过系统代理。这台机器 `org.gnome.system.proxy mode=manual`，
// 浏览器会跟着走 127.0.0.1:12334 —— 出口是**东京机房 IP**（实测 ipinfo）。
// 抖音对境外/机房 IP 的互动接口（点赞/收藏/关注）很可能静默丢弃。
if (直连) 参.args.push('--no-proxy-server', '--proxy-bypass-list=*')
const 浏览器 = await puppeteer.launch(参)
const 页 = (await 浏览器.pages())[0] || await 浏览器.newPage()
if (!原UA) {
  await 页.setUserAgent?.('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 ' +
    '(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36')
}

const 结果 = { ok: false, 浏览器: 挑了.说明, 页种, 说明: '' }
try {
  if (页种 === 'modal' && /^\d{10,30}$/.test(作品指定)) {
    // /video/<id> 那一页右侧的赞/藏是 0 宽（点不到），互动要用 modal 版式
    await 页.goto('https://www.douyin.com/?modal_id=' + 作品指定, { waitUntil: 'domcontentloaded', timeout: 60000 })
  } else if (页种 === 'detail' && /^\d{10,30}$/.test(作品指定)) {
    await 页.goto('https://www.douyin.com/video/' + 作品指定, { waitUntil: 'domcontentloaded', timeout: 60000 })
  } else {
    await 页.goto('https://www.douyin.com/?recommend=1&from_nav=1', { waitUntil: 'domcontentloaded', timeout: 60000 })
  }
  await 睡(9000)
  // 让视频真的放一会儿（风控常要求「看过」）
  await 页.evaluate(() => {
    const v = [...document.querySelectorAll('video')].find((x) => x.getBoundingClientRect().width > 200)
    if (v) { try { v.muted = true; v.play() } catch { /* */ } }
  })
  await 睡(5000)

  const 我 = await 页.evaluate(async (q) => {
    const r = await fetch('/aweme/v1/web/user/profile/self/?' + q, { credentials: 'include' })
    const j = await r.json()
    const u = j.user || {}
    return { status_code: j.status_code, uid: u.uid, 昵称: u.nickname, sec_uid: u.sec_uid,
      喜欢数: u.favoriting_count }
  }, COMMON)
  结果.我 = 我
  if (!我.uid) throw new Error('没登录')

  const 拉 = (标签) => 页.evaluate(async ({ q, sec, 标签 }) => {
    const 址 = '/aweme/v1/web/aweme/favorite/?' + q + '&count=20&max_cursor=0'
      + '&sec_user_id=' + encodeURIComponent(sec)
    const r = await fetch(址, { credentials: 'include' })
    const j = await r.json()
    const 列 = Array.isArray(j.aweme_list) ? j.aweme_list : []
    return { 标签, status_code: j.status_code, 条数: 列.length, ids: 列.map((x) => x.aweme_id) }
  }, { q: COMMON, sec: 我.sec_uid, 标签 })

  结果.点赞前 = await 拉('点赞前')

  const 作品id = 作品指定 || await 页.evaluate(() => {
    const c = document.querySelector('[data-e2e="feed-active-video"]')
    return c ? String(c.getAttribute('data-e2e-vid') || '') : ''
  })
  结果.作品id = 作品id

  let 请求址 = ''
  let 请求体 = ''
  let 回执 = null
  const 看请求 = (req) => {
    if (req.url().includes('/commit/item/digg/')) { 请求址 = req.url(); 请求体 = req.postData() || ''; 回执 = null }
  }
  const 看回执 = async (res) => {
    if (res.url().includes('/commit/item/digg/')) { try { 回执 = await res.json() } catch { 回执 = { 解析失败: true } } }
  }
  页.on('request', 看请求)
  页.on('response', 看回执)

  const 位 = await 页.evaluate(() => {
    const 们 = [...document.querySelectorAll('[data-e2e="video-player-digg"]')]
      .map((e) => { const r = e.getBoundingClientRect(); return { e, r } })
      .filter((x) => x.r.width > 4 && x.r.height > 4)
    if (!们.length) return null
    const { e, r } = 们[0]
    return { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2),
      态: e.getAttribute('data-e2e-state') }
  })
  结果.按钮 = 位
  if (位) {
    for (let 次 = 1; 次 <= 3 && !回执; 次++) {
      await 页.mouse.click(位.x, 位.y)
      for (let i = 0; i < 12 && !回执; i++) await 睡(600)
      if (!回执) await 睡(700)
    }
  }
  页.off('request', 看请求)
  页.off('response', 看回执)
  结果.请求址 = 请求址
  结果.有a_bogus = /[?&]a_bogus=/.test(请求址)
  结果.请求体 = 请求体
  结果.指纹 = await 页.evaluate(() => ({ ua: navigator.userAgent, webdriver: navigator.webdriver,
    宽: screen.width, 高: screen.height, 平台: navigator.platform }))
  结果.回执 = 回执
  结果.点完后 = await 页.evaluate(() => {
    const 见 = [...document.querySelectorAll('[data-e2e="video-player-digg"]')]
      .find((e) => { const r = e.getBoundingClientRect(); return r.width > 4 && r.height > 4 })
    return 见 ? 见.getAttribute('data-e2e-state') : null
  })

  await 睡(等秒 * 1000)
  结果.点赞后 = await 拉('点赞后')
  结果.含目标 = (结果.点赞后.ids || []).includes(作品id)
  结果.ok = true
  结果.说明 = 结果.含目标 ? '落地了' : '没落地'
} catch (e) {
  结果.说明 = String(e && e.message || e).slice(0, 200)
} finally {
  try { await 页.screenshot({ path: '/tmp/点赞对照.png' }) } catch { /* */ }
  try { await 浏览器.close() } catch { /* */ }
}
console.log(JSON.stringify(结果, null, 1))
