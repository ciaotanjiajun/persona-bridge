#!/usr/bin/env node
/**
 * 探点赞.mjs —— 只查一件事：**点赞到底落没落地**。
 *
 * 2026-11-26 之前的结论是「回执 is_digg=1，但「喜欢」列表里没有 → 静默风控」。
 * 那条结论只靠一个证据（列表页），而列表页本身可能是误判来源：
 * 直接 goto `?showTab=like` 未必真的切到「喜欢」那个 tab。
 *
 * 所以这里换成**三条互不依赖的证据**，一起看：
 *   ① 点赞请求体全文 —— 里面到底有没有 `aweme_id`，点的是不是那条作品
 *   ② 回执全文 —— 是不是 `status_code=0 / is_digg=1`，有没有 `status_msg` 之类的暗桩
 *   ③ 重新加载这条作品的详情页，抓 `/aweme/v1/web/aweme/detail/` 的响应里
 *      `aweme_detail.statistics.digg_count` 与 `aweme_detail.is_digg`，
 *      再读按钮的 `data-e2e-state`
 *   ④ 走真实用户路径：点左侧导航「喜欢」，再看列表里有没有这条
 *
 * 输出一行 JSON。用法：
 *   node 探点赞.mjs --profile <资料目录> [--有头] [--作品 <id>]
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
const 有头 = 有('--有头')

const 排puppeteer = () => {
  const 候选 = [
    process.env.DOUYIN_PUPPETEER,
    process.env.HOME + '/.local/share/布局自检/node_modules/puppeteer',
  ].filter(Boolean)
  for (const c of 候选) {
    try { return createRequire(import.meta.url)(c) } catch { /* 下一个 */ }
  }
  return null
}
const puppeteer = 排puppeteer()
if (!puppeteer) { console.log(JSON.stringify({ ok: false, 说明: '找不到 puppeteer' })); process.exit(1) }

const 睡 = (ms) => new Promise((r) => setTimeout(r, ms))
const 推荐页 = 'https://www.douyin.com/?recommend=1&from_nav=1'

const { 参, 挑了 } = 启动选项({ headless: !有头, 资料目录 })
const 浏览器 = await puppeteer.launch(参)
const 页 = (await 浏览器.pages())[0] || await 浏览器.newPage()
await 页.setUserAgent?.('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 ' +
  '(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36')

const 结果 = { ok: false, 浏览器: 挑了.说明, 登录: null, 作品id: '', 请求体: '', 回执: null,
  刷新后: null, 列表: null, 说明: '' }

/** 页面里「当前在放」的作品 id */
const 读当前 = () => 页.evaluate(() => {
  const 卡 = document.querySelector('[data-e2e="feed-active-video"]')
  return {
    作品id: 卡 ? String(卡.getAttribute('data-e2e-vid') || '') : '',
    作者: (() => { const e = document.querySelector('[data-e2e="feed-video-nickname"]'); return e ? e.innerText.trim() : '' })(),
  }
})

/** 点赞按钮现在什么样 */
const 读按钮 = () => 页.evaluate(() => {
  const 们 = [...document.querySelectorAll('[data-e2e="video-player-digg"]')]
  const 见 = 们.find((e) => { const r = e.getBoundingClientRect(); return r.width > 4 && r.height > 4 })
  return 见 ? { 态: 见.getAttribute('data-e2e-state') || '', 文字: String(见.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 20) } : null
})

try {
  // ---------------------------------------------------------------- 登录态
  await 页.goto(推荐页, { waitUntil: 'domcontentloaded', timeout: 60000 })
  await 睡(8000)
  // ⚠️ 这个接口**不带 COMMON 那串参数就一律回 status_code=8**（看着像"没登录"）。
  // 2026-11-26 就是被它骗过：把「号没登录」当成了「点赞被风控」。
  const COMMON = 'device_platform=webapp&aid=6383&channel=channel_pc_web&pc_client_type=1'
    + '&version_code=190500&version_name=19.5.0&cookie_enabled=true&screen_width=1920'
    + '&screen_height=1080&browser_language=zh-CN&browser_platform=Win32&browser_name=Chrome'
    + '&browser_version=130.0.0.0&engine_name=Blink&engine_version=130.0.0.0&os_name=Windows'
    + '&os_version=10&platform=PC'
  const 登录 = await 页.evaluate(async (q) => {
    try {
      const r = await fetch('/aweme/v1/web/user/profile/self/?' + q, { credentials: 'include' })
      const j = await r.json()
      return { status_code: j.status_code, 昵称: j.user && j.user.nickname, uid: j.user && j.user.uid }
    } catch (e) { return { 错: String(e).slice(0, 120) } }
  }, COMMON)
  结果.登录 = 登录

  let 当前 = await 读当前()
  if (作品指定) {
    await 页.goto('https://www.douyin.com/video/' + 作品指定, { waitUntil: 'domcontentloaded', timeout: 60000 })
    await 睡(6000)
    当前 = { 作品id: 作品指定, 作者: (await 读当前()).作者 }
  }
  结果.作品id = 当前.作品id
  结果.作者 = 当前.作者
  结果.点之前 = await 读按钮()
  if (!当前.作品id) {
    结果.说明 = '读不到当前作品 id —— 推荐流停在直播预告/广告位？换 --作品 指定一条'
    throw new Error('no-vid')
  }

  // ---------------------------------------------------------------- 点赞 + 抓请求
  let 请求体 = ''
  let 回执 = null
  const 看请求 = (req) => { if (req.url().includes('/commit/item/digg/')) { 请求体 = req.postData() || ''; 回执 = null } }
  const 看回执 = async (res) => {
    if (res.url().includes('/commit/item/digg/')) {
      try { 回执 = await res.json() } catch { 回执 = { 解析失败: true } }
    }
  }
  页.on('request', 看请求)
  页.on('response', 看回执)

  const 位 = await 页.evaluate(() => {
    const 见 = [...document.querySelectorAll('[data-e2e="video-player-digg"]')]
      .find((e) => { const r = e.getBoundingClientRect(); return r.width > 4 && r.height > 4 })
    if (!见) return null
    const r = 见.getBoundingClientRect()
    return { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) }
  })
  结果.按钮找到 = !!位
  if (位) {
    for (let 次 = 1; 次 <= 3 && !回执; 次++) {
      await 页.mouse.click(位.x, 位.y)
      for (let i = 0; i < 12 && !回执; i++) await 睡(600)
      if (!回执) await 睡(800)
    }
  }
  页.off('request', 看请求)
  页.off('response', 看回执)
  结果.请求体 = 请求体
  结果.回执 = 回执
  结果.点之后 = await 读按钮()
  await 睡(2500)

  // ---------------------------------------------------------------- 刷新详情页看真实状态
  let 详情 = null
  const 抓详情 = async (res) => {
    if (res.url().includes('/aweme/v1/web/aweme/detail/')) {
      try {
        const j = await res.json()
        const d = j.aweme_detail || (j.aweme_details && j.aweme_details[0]) || null
        详情 = d ? {
          aweme_id: d.aweme_id,
          is_digg: d.is_digg,
          digg_count: d.statistics && d.statistics.digg_count,
          status_code: j.status_code,
        } : { 无: true, status_code: j.status_code }
      } catch (e) { 详情 = { 解析失败: String(e).slice(0, 80) } }
    }
  }
  页.on('response', 抓详情)
  await 页.goto('https://www.douyin.com/video/' + 当前.作品id, { waitUntil: 'domcontentloaded', timeout: 60000 })
  await 睡(9000)
  页.off('response', 抓详情)
  结果.刷新后 = { 详情接口: 详情, 按钮: await 读按钮() }

  // ---------------------------------------------------------------- 走用户真实路径看「喜欢」
  await 页.goto('https://www.douyin.com/user/self', { waitUntil: 'domcontentloaded', timeout: 60000 })
  await 睡(7000)
  // 点左侧/顶部写着「喜欢」的那个入口（真实用户就是这么切的）
  const 点喜欢 = await 页.evaluate(() => {
    const 们 = [...document.querySelectorAll('div,span,a,li')]
      .filter((e) => {
        const t = String(e.innerText || '').replace(/\s+/g, '')
        if (t !== '喜欢' && t !== '赞过' && t !== '喜欢 ') return false
        const r = e.getBoundingClientRect()
        return r.width > 0 && r.height > 0 && r.width < 300
      })
    const 见 = 们[0]
    if (!见) return null
    const r = 见.getBoundingClientRect()
    return { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2), 文: String(见.innerText).slice(0, 8) }
  })
  if (点喜欢) { await 页.mouse.click(点喜欢.x, 点喜欢.y); await 睡(6000) }
  const 列表 = await 页.evaluate((id) => {
    const 链 = [...document.querySelectorAll('a[href*="/video/"]')].map((a) => a.getAttribute('href') || '')
    const 文 = String(document.body.innerText || '')
    return {
      点了: !!document.querySelector('a[href*="/video/"]') || 文.includes('喜欢'),
      视频链接数: 链.length,
      含目标: 链.some((h) => h.includes(id)),
      前几条: 链.slice(0, 8),
      片段: 文.replace(/\s+/g, ' ').slice(0, 300),
    }
  }, 当前.作品id)
  结果.列表 = { 入口: 点喜欢, ...列表 }

  结果.ok = true
  结果.说明 = 结果.回执 && Number(结果.回执.is_digg) === 1 ? '回执说赞了' : '回执不是 is_digg=1'
} catch (e) {
  if (!结果.说明) 结果.说明 = String(e && e.message || e).slice(0, 200)
} finally {
  try { await 页.screenshot({ path: '/tmp/探点赞.png' }) } catch { /* */ }
  try { await 浏览器.close() } catch { /* */ }
}
console.log(JSON.stringify(结果, null, 1))
