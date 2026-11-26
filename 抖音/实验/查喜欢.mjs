#!/usr/bin/env node
/**
 * 查喜欢.mjs —— 点赞到底落没落地，用**接口**问一次，别信页面。
 *
 * 背景（2026-11-26）：点赞回执 `is_digg=1`、按钮变 `video-player-is-digged`，
 * 但个人主页「喜欢」那一格写着「暂无喜欢的视频」。两种解释完全相反：
 *   · 抖音静默风控（请求收下不落地）
 *   · 「喜欢」列表页没加载出来（我们点 tab 的方式不对/页面慢）
 * 页面截图只能证明"页面这么显示"，所以这里直接打列表接口：
 *   `GET /aweme/v1/web/aweme/favorite/`  mine.sec_uid + count/cursor
 * 回 `aweme_list` —— 里面有这条就是真落地了，没有就是真没落地。
 *
 * 用法：node 查喜欢.mjs --profile <资料> [--作品 <id>] [--不许点] [--等 20]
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
const 无头 = !有('--有头')
const 等秒 = Math.max(0, Number(取('--等', '20')) || 20)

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

const { 参, 挑了 } = 启动选项({ headless: 无头, 资料目录 })
const 浏览器 = await puppeteer.launch(参)
const 页 = (await 浏览器.pages())[0] || await 浏览器.newPage()
await 页.setUserAgent?.('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 ' +
  '(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36')

const 结果 = { ok: false, 浏览器: 挑了.说明, 说明: '' }
try {
  await 页.goto('https://www.douyin.com/?recommend=1&from_nav=1', { waitUntil: 'domcontentloaded', timeout: 60000 })
  await 睡(7000)

  const 我 = await 页.evaluate(async (q) => {
    const r = await fetch('/aweme/v1/web/user/profile/self/?' + q, { credentials: 'include' })
    const j = await r.json()
    const u = j.user || {}
    return { status_code: j.status_code, uid: u.uid, 昵称: u.nickname, sec_uid: u.sec_uid,
      喜欢数: u.favoriting_count, 作品数: u.aweme_count }
  }, COMMON)
  结果.我 = 我
  if (!我.uid) throw new Error('没登录（status_code=' + 我.status_code + '）')

  // 当前作品
  let 作品id = 作品指定
  if (!作品id) {
    作品id = await 页.evaluate(() => {
      const c = document.querySelector('[data-e2e="feed-active-video"]')
      return c ? String(c.getAttribute('data-e2e-vid') || '') : ''
    })
  }
  结果.作品id = 作品id

  // 点赞前先问一遍列表
  const 拉列表 = async (标签) => {
    return 页.evaluate(async ({ q, sec, 标签 }) => {
      const 址 = '/aweme/v1/web/aweme/favorite/?' + q + '&count=20&max_cursor=0'
        + '&sec_user_id=' + encodeURIComponent(sec)
      const r = await fetch(址, { credentials: 'include' })
      let j = null
      try { j = await r.json() } catch { return { 标签, http: r.status, 解析失败: true } }
      const 列 = Array.isArray(j.aweme_list) ? j.aweme_list : []
      return { 标签, http: r.status, status_code: j.status_code, 条数: 列.length,
        ids: 列.map((x) => x.aweme_id).slice(0, 20), has_more: j.has_more }
    }, { q: COMMON, sec: 我.sec_uid, 标签 })
  }
  结果.点赞前 = await 拉列表('点赞前')

  if (!有('--不许点') && 作品id) {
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
      for (let 次 = 0; 次 < 2; 次++) { await 页.mouse.click(位.x, 位.y); await 睡(2000) }
    }
    结果.点完后 = await 页.evaluate(() => {
      const 见 = [...document.querySelectorAll('[data-e2e="video-player-digg"]')]
        .find((e) => { const r = e.getBoundingClientRect(); return r.width > 4 && r.height > 4 })
      return 见 ? 见.getAttribute('data-e2e-state') : null
    })
    结果.等秒 = 等秒
    await 睡(等秒 * 1000)
    结果.点赞后 = await 拉列表('点赞后')
    结果.含目标 = !!(结果.点赞后.ids || []).includes(作品id)
  }

  结果.ok = true
  结果.说明 = 结果.含目标 ? '点赞落地了（「喜欢」列表接口里看得见）'
    : (结果.点赞后 ? '「喜欢」列表接口里没有这条 —— 真没落地' : '没点（没给作品/没找到按钮）')
} catch (e) {
  结果.说明 = String(e && e.message || e).slice(0, 200)
} finally {
  try { await 页.screenshot({ path: '/tmp/查喜欢.png' }) } catch { /* */ }
  try { await 浏览器.close() } catch { /* */ }
}
console.log(JSON.stringify(结果, null, 1))
