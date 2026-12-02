#!/usr/bin/env node
/**
 * 查digg.mjs —— 用**作品详情接口**看 `is_digg`，给「点赞到底落没落地」做第三个证据。
 *
 * 前两个证据都指向「没落地」：
 *   · `/aweme/v1/web/aweme/favorite/` → aweme_list 空
 *   · `/user/profile/self/` 的 `favoriting_count` → 0
 * 但这两个都依赖「喜欢列表」这一个概念。如果账号把喜欢设成不公开、或者列表接口
 * 对网页端另有口径，那它会一直空 —— 而作品详情里的 `is_digg` 是**逐条作品**的状态，
 * 口径不同，能互相印证。
 *
 * 用法：node 查digg.mjs --profile <资料> --作品 <id> [--点] [--等 10]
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
const 作品id = 取('--作品')
const 要点 = 有('--点')
const 直连 = 有('--直连')
const 等秒 = Math.max(0, Number(取('--等', '8')) || 8)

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

const { 参, 挑了 } = 启动选项({ headless: true, 资料目录 })
if (直连) 参.args.push('--no-proxy-server', '--proxy-bypass-list=*')
const 浏览器 = await puppeteer.launch(参)
const 页 = (await 浏览器.pages())[0] || await 浏览器.newPage()

const 结果 = { ok: false, 浏览器: 挑了.说明, 作品id, 说明: '' }

/** 详情接口里跟「我赞没赞」有关的那几格 */
const 读详情 = () => 页.evaluate(async ({ q, id }) => {
  const 址 = '/aweme/v1/web/aweme/detail/?' + q + '&aweme_id=' + id
  const r = await fetch(址, { credentials: 'include' })
  let j = null
  try { j = await r.json() } catch { return { http: r.status, 解析失败: true } }
  const d = j.aweme_detail || (j.aweme_details && j.aweme_details[0]) || {}
  return {
    http: r.status, status_code: j.status_code,
    有详情: !!d.aweme_id,
    is_digg: d.is_digg,
    digg_count: d.statistics && d.statistics.digg_count,
    is_collect: d.is_collect,
    collect_count: d.statistics && d.statistics.collect_count,
  }
}, { q: COMMON, id: 作品id })

try {
  await 页.goto('https://www.douyin.com/?modal_id=' + 作品id, { waitUntil: 'domcontentloaded', timeout: 60000 })
  await 睡(8000)
  结果.点前 = await 读详情()

  if (要点) {
    const 位 = await 页.evaluate(() => {
      const 见 = [...document.querySelectorAll('[data-e2e="video-player-digg"]')]
        .find((e) => { const r = e.getBoundingClientRect(); return r.width > 4 && r.height > 4 })
      if (!见) return null
      const r = 见.getBoundingClientRect()
      return { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2),
        态: 见.getAttribute('data-e2e-state') }
    })
    结果.按钮 = 位
    let 回执 = null
    const 听 = async (res) => {
      if (res.url().includes('/commit/item/digg/')) { try { 回执 = await res.json() } catch { /* */ } }
    }
    页.on('response', 听)
    if (位) {
      for (let 次 = 1; 次 <= 3 && !回执; 次++) {
        await 页.mouse.click(位.x, 位.y)
        for (let i = 0; i < 12 && !回执; i++) await 睡(600)
      }
    }
    页.off('response', 听)
    结果.回执 = 回执
    结果.等秒 = 等秒
    await 睡(等秒 * 1000)
    结果.点后 = await 读详情()
  }
  结果.ok = true
  结果.说明 = 结果.点后
    ? ('详情接口 is_digg 点前=' + JSON.stringify(结果.点前.is_digg) + ' 点后=' + JSON.stringify(结果.点后.is_digg))
    : '只读了状态'
} catch (e) {
  结果.说明 = String(e && e.message || e).slice(0, 200)
} finally {
  try { await 浏览器.close() } catch { /* */ }
}
console.log(JSON.stringify(结果, null, 1))
