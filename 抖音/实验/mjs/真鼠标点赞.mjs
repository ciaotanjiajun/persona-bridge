#!/usr/bin/env node
/**
 * 真鼠标点赞.mjs —— 用 **xdotool 在操作系统层面**点一次赞，绕开 CDP 合成输入。
 *
 * 为什么还要试这一手
 * ---------------------------------------------------------------------------
 * 已经排除的：登录态（真登录）、签名（a_bogus/msToken 齐全）、指纹（原生 Linux UA、
 * webdriver=false、有头窗口）、出口 IP（直连国内）、点击节奏（拟人化：带轨迹、
 * 按下按住再抬）。结果都一样：回执 is_digg=1、按钮变蓝，`favoriting_count` 不动。
 *
 * 而**手机端点赞是真能落地的**（实测喜欢数 2 条，接口和页面都看得见）——
 * 所以不是号被限，是「这台浏览器发的点赞」被区别对待。
 *
 * 剩下的最大嫌疑：puppeteer 的鼠标是 CDP 注入的（`Input.dispatchMouseEvent`），
 * 时间戳/轨迹再像人也不是真输入。xdotool 走的是 X11 的真实指针事件，
 * 浏览器那边看起来和真人用鼠标完全一样。这一发能一锤定音：
 *   · 真鼠标能落地 ⇒ 以后点赞/收藏/关注都走 xdotool（代价是要开窗口、要挪用户鼠标）
 *   · 真鼠标也不落地 ⇒ 这条路对自动化彻底关着，只能如实回「网页端做不了」
 *
 * 坐标怎么算准（不猜）：X11 坐标 ↔ 页面坐标的偏移是**现场量**的 ——
 * 先用 xdotool 把指针丢到一个已知点，页面里监听 mousemove 读回 clientX/clientY，
 * 差值就是偏移；再把目标页面坐标加回去，移过去再读一次确认（误差 < 8px 才算数）。
 *
 * 用法：node 真鼠标点赞.mjs --profile <资料> [--作品 <id>] [--等 12]
 */

import { execFileSync } from 'node:child_process'
import { createRequire } from 'node:module'
import { 启动选项 } from '../协议层/找浏览器.mjs'

const argv = process.argv.slice(2)
const 取 = (k, d = '') => {
  const i = argv.indexOf(k)
  return i >= 0 && i + 1 < argv.length ? argv[i + 1] : d
}
const 资料目录 = 取('--profile')
const 作品指定 = 取('--作品')
const 等秒 = Math.max(4, Number(取('--等', '12')) || 12)

const 排 = () => {
  for (const c of [process.env.DOUYIN_PUPPETEER, process.env.HOME + '/.local/share/布局自检/node_modules/puppeteer'].filter(Boolean)) {
    try { return createRequire(import.meta.url)(c) } catch { /* */ }
  }
}
const puppeteer = 排()
const 睡 = (ms) => new Promise((r) => setTimeout(r, ms))
const 说 = (o) => { console.log(JSON.stringify(o, null, 1)); process.exitCode = o.ok ? 0 : 1 }
const COMMON = 'device_platform=webapp&aid=6383&channel=channel_pc_web&pc_client_type=1'
  + '&version_code=190500&version_name=19.5.0&cookie_enabled=true&screen_width=1920'
  + '&screen_height=1080&browser_language=zh-CN&browser_platform=Win32&browser_name=Chrome'
  + '&browser_version=130.0.0.0&engine_name=Blink&engine_version=130.0.0.0&os_name=Windows'
  + '&os_version=10&platform=PC'

const 环境 = { ...process.env, DISPLAY: process.env.DISPLAY || ':0' }
const xd = (...a) => execFileSync('xdotool', a.map(String), { env: 环境, encoding: 'utf8' }).trim()

const { 参, 挑了 } = 启动选项({ headless: false, 资料目录 })
// 窗口放在固定位置，方便把「页面坐标」换成「屏幕坐标」
参.args.push('--window-position=40,40', '--window-size=1440,900')
const 浏览器 = await puppeteer.launch(参)
const 页 = (await 浏览器.pages())[0] || await 浏览器.newPage()
await 页.setUserAgent?.('Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 ' +
  '(KHTML, like Gecko) Chrome/147.0.0.0 Safari/537.36')

const 结果 = { ok: false, 浏览器: 挑了.说明, 说明: '' }
try {
  const 址 = /^\d{10,30}$/.test(作品指定)
    ? 'https://www.douyin.com/?modal_id=' + 作品指定
    : 'https://www.douyin.com/?recommend=1&from_nav=1'
  await 页.goto(址, { waitUntil: 'domcontentloaded', timeout: 60000 })
  await 睡(9000)
  await 页.bringToFront?.()
  await 睡(1500)

  const 我 = await 页.evaluate(async (q) => {
    const r = await fetch('/aweme/v1/web/user/profile/self/?' + q, { credentials: 'include' })
    const j = await r.json()
    const u = (j && j.user) || {}
    return { status_code: j && j.status_code, uid: String(u.uid || ''), 昵称: String(u.nickname || ''),
      sec_uid: String(u.sec_uid || ''), 喜欢数: u.favoriting_count }
  }, COMMON)
  结果.登录 = 我
  if (!我.uid) throw new Error('没登录')

  const 作品id = 作品指定 || await 页.evaluate(() => {
    const c = document.querySelector('[data-e2e="feed-active-video"]')
    return c ? String(c.getAttribute('data-e2e-vid') || '') : ''
  })
  结果.作品id = 作品id

  // 目标按钮在**页面坐标**里的位置
  const 钮 = await 页.evaluate(() => {
    const 见 = [...document.querySelectorAll('[data-e2e="video-player-digg"]')]
      .find((e) => { const r = e.getBoundingClientRect(); return r.width > 4 && r.height > 4 })
    if (!见) return null
    const r = 见.getBoundingClientRect()
    return { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2),
      态: 见.getAttribute('data-e2e-state'), 宽: Math.round(r.width) }
  })
  结果.按钮 = 钮
  if (!钮) throw new Error('页面上没有可点的点赞按钮')

  // ---------------------------------------------------------------- 现场量偏移
  await 页.evaluate(() => {
    window.__pm = null
    if (!window.__pm挂) {
      window.__pm挂 = true
      document.addEventListener('mousemove', (e) => { window.__pm = { x: e.clientX, y: e.clientY } }, true)
    }
  })
  // 两次探测，同时解出**缩放比**和**原点** —— 这台机器浏览器是 125% 缩放，
  // 1 CSS px = 1.25 设备 px，只用一次探测算偏移会差一百多像素（第一版就是这么偏的）。
  const 探1 = { x: 700, y: 420 }
  const 探2 = { x: 1100, y: 620 }
  xd('mousemove', 探1.x, 探1.y)
  await 睡(450)
  const 还1 = await 页.evaluate(() => window.__pm)
  xd('mousemove', 探2.x, 探2.y)
  await 睡(450)
  const 还2 = await 页.evaluate(() => window.__pm)
  if (!还1 || !还2) throw new Error('页面没收到指针事件（xdotool 动的是别的地方？）')
  const 比X = (探2.x - 探1.x) / ((还2.x - 还1.x) || 1)
  const 比Y = (探2.y - 探1.y) / ((还2.y - 还1.y) || 1)
  const 比 = Math.round(((比X + 比Y) / 2) * 1000) / 1000
  const 原 = { x: 探1.x - 还1.x * 比, y: 探1.y - 还1.y * 比 }
  结果.标定 = { 探: [探1, 探2], 页面读到: [还1, 还2], 缩放: 比, 原点: [Math.round(原.x), Math.round(原.y)] }
  const 换算 = (p) => ({ x: Math.round(原.x + p.x * 比), y: Math.round(原.y + p.y * 比) })

  const 目 = 换算(钮)
  xd('mousemove', 目.x, 目.y)
  await 睡(500)
  const 准 = await 页.evaluate(() => window.__pm)
  结果.落点 = { 屏幕: [目.x, 目.y], 页面: 准 }
  const 差 = Math.hypot((准.x - 钮.x), (准.y - 钮.y))
  结果.误差 = Math.round(差 * 10) / 10
  if (差 > 8) throw new Error('指针落点跟按钮差了 ' + Math.round(差) + 'px，不敢点')

  // ---------------------------------------------------------------- 真点
  let 回执 = null
  let 请求体 = ''
  const 听求 = (req) => { if (req.url().includes('/commit/item/digg/')) { 请求体 = req.postData() || ''; 回执 = null } }
  const 听回 = async (res) => {
    if (res.url().includes('/commit/item/digg/')) { try { 回执 = await res.json() } catch { /* */ } }
  }
  页.on('request', 听求)
  页.on('response', 听回)
  // 真鼠标：移进去 → 停一下 → 按下 → 按住 → 抬起（xdotool 支持 delay）
  xd('mousemove', 目.x - 3, 目.y - 2)
  await 睡(200)
  xd('mousemove', 目.x, 目.y)
  await 睡(300)
  xd('click', '--delay', '120', '1')
  for (let i = 0; i < 14 && !回执; i++) await 睡(600)
  页.off('request', 听求)
  页.off('response', 听回)
  结果.请求体 = 请求体
  结果.回执 = 回执
  结果.点完后 = await 页.evaluate(() => {
    const 见 = [...document.querySelectorAll('[data-e2e="video-player-digg"]')]
      .find((e) => { const r = e.getBoundingClientRect(); return r.width > 4 && r.height > 4 })
    return 见 ? 见.getAttribute('data-e2e-state') : null
  })

  // ---------------------------------------------------------------- 落地
  for (let 次 = 0; 次 < 4; 次++) {
    await 睡(4000)
    const 我2 = await 页.evaluate(async (q) => {
      const r = await fetch('/aweme/v1/web/user/profile/self/?' + q, { credentials: 'include' })
      const j = await r.json()
      return (j && j.user && j.user.favoriting_count)
    }, COMMON)
    结果.喜欢数 = 我2
    const 列 = await 页.evaluate(async ({ q, sec }) => {
      const r = await fetch('/aweme/v1/web/aweme/favorite/?' + q + '&count=20&max_cursor=0'
        + '&sec_user_id=' + encodeURIComponent(sec), { credentials: 'include' })
      const j = await r.json()
      const a = Array.isArray(j.aweme_list) ? j.aweme_list : []
      return a.map((x) => String(x.aweme_id || ''))
    }, { q: COMMON, sec: 我.sec_uid })
    结果.列表 = 列
    if (作品id && 列.includes(作品id)) { 结果.含目标 = true; break }
  }
  结果.ok = true
  结果.说明 = 结果.含目标
    ? '✅ 真鼠标点进去了（喜欢数 ' + 结果.喜欢数 + '）—— CDP 合成输入就是被区别对待的那个点'
    : '❌ 真鼠标也没落地（喜欢数 ' + 结果.喜欢数 + '）—— 网页端点赞对自动化彻底关着'
} catch (e) {
  结果.说明 = String(e && e.message || e).slice(0, 200)
} finally {
  try { await 页.screenshot({ path: '/tmp/真鼠标点赞.png' }) } catch { /* */ }
  try { await 浏览器.close() } catch { /* */ }
}
说(结果)
