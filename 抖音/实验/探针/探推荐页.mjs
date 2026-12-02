#!/usr/bin/env node
/**
 * 探推荐页.mjs —— 只读探针：看清楚「推荐页」和「直播间」到底长什么样。
 *
 * 目的只有一件事：**不猜选择器**。把真实页面上的 video 元素、data-e2e 名单、
 * 评论输入框、弹幕输入框、以及「怎么读到当前作品 id」原样打出来。
 *
 *   node 实验/探推荐页.mjs --profile <浏览器资料目录> [--直播间 <房间号>] [--截图 /tmp/x.png]
 *
 * 只读：不点赞、不评论、不发弹幕、不切换任何东西（除了页面自己滚动）。
 */

import { createRequire } from 'node:module'

const argv = process.argv.slice(2)
const 取 = (k, d = '') => { const i = argv.indexOf(k); return i >= 0 && i + 1 < argv.length ? argv[i + 1] : d }
const 有 = (k) => argv.includes(k)
const 资料目录 = 取('--profile')
const 房间号 = 取('--直播间')
const 截图 = 取('--截图')

const 找puppeteer = () => {
  const 候选 = [process.env.DOUYIN_PUPPETEER, process.env.HOME + '/.local/share/布局自检/node_modules/puppeteer'].filter(Boolean)
  for (const c of 候选) { try { return createRequire(import.meta.url)(c) } catch { /* */ } }
  return null
}
const puppeteer = 找puppeteer()
if (!puppeteer) { console.log(JSON.stringify({ ok: false, 说明: '找不到 puppeteer' })); process.exit(1) }

const { 启动选项 } = await import('../协议层/找浏览器.mjs')
const 睡 = (ms) => new Promise((r) => setTimeout(r, ms))

const 地址 = 房间号 ? `https://live.douyin.com/${房间号}` : 'https://www.douyin.com/?recommend=1'
const { 参, 挑了 } = 启动选项({ headless: true, 资料目录 })
const 浏览器 = await puppeteer.launch(参)
const 页 = (await 浏览器.pages())[0] || await 浏览器.newPage()
await 页.setUserAgent?.('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36')
await 页.goto(地址, { waitUntil: 'domcontentloaded', timeout: 60000 })
await 睡(6000)

// 等第一个 video 能播
for (let i = 0; i < 20; i++) {
  const ok = await 页.evaluate(() => [...document.querySelectorAll('video')].some((v) => v.readyState >= 2))
  if (ok) break
  await 睡(1000)
}

const 结果 = await 页.evaluate(() => {
  const 出 = {}
  出.地址 = location.href
  出.标题 = document.title
  出.已登录 = (document.cookie || '').includes('sessionid=')
  出.video们 = [...document.querySelectorAll('video')].map((v) => {
    const r = v.getBoundingClientRect()
    return {
      宽: Math.round(r.width), 高: Math.round(r.height), 左: Math.round(r.left), 上: Math.round(r.top),
      时长: Math.round(v.duration || 0), 进度: Number((v.currentTime || 0).toFixed(2)),
      暂停: v.paused, readyState: v.readyState,
      src头: String(v.currentSrc || v.src || '').slice(0, 80),
      所在e2e: (() => { const a = v.closest('[data-e2e]'); return a ? a.getAttribute('data-e2e') : '' })(),
    }
  })
  出.e2e名单 = [...new Set([...document.querySelectorAll('[data-e2e]')].map((n) => n.getAttribute('data-e2e')))].sort()
  出.评论框 = [...document.querySelectorAll('.comment-input-inner-container,[data-e2e="comment-input"],.comment-input-container')].map((n) => {
    const r = n.getBoundingClientRect()
    return { tag: n.tagName, cls: String(n.className).slice(0, 60), 宽: Math.round(r.width), 高: Math.round(r.height) }
  })
  出.可编辑框 = [...document.querySelectorAll('[contenteditable="true"],textarea')].map((n) => {
    const r = n.getBoundingClientRect()
    return {
      tag: n.tagName, 宽: Math.round(r.width), 高: Math.round(r.height), 左: Math.round(r.left), 上: Math.round(r.top),
      占位: n.getAttribute('data-placeholder') || n.getAttribute('placeholder') || n.getAttribute('aria-label') || '',
      在评论区内: !!n.closest('.comment-input-inner-container,[data-e2e="comment-input"],[data-e2e="danmaku-container"]'),
      cls: String(n.className).slice(0, 50),
    }
  })
  // 当前作品 id：从 video 往上翻 React fiber，看哪一层 props 带 awemeId / aweme_id
  出.作品id线索 = (() => {
    const v = [...document.querySelectorAll('video')].filter((x) => { const r = x.getBoundingClientRect(); return r.width > 200 }).pop()
    if (!v) return { 说明: '没有大 video' }
    let n = v
    const 线索 = []
    for (let 层 = 0; n && 层 < 12; 层++, n = n.parentElement) {
      const 键 = Object.keys(n).find((k) => k.indexOf('__reactFiber$') === 0 || k.indexOf('__reactProps$') === 0)
      if (!键) { 线索.push({ 层, 说明: '无 react 键' }); continue }
      let f = n[键]
      let 深 = 0
      const 命中 = []
      while (f && 深 < 20) {
        const p = f.memoizedProps
        if (p && typeof p === 'object') {
          for (const [k, val] of Object.entries(p)) {
            if (/aweme/i.test(k) && val && typeof val === 'object') 命中.push('props.' + k + '=' + Object.keys(val).slice(0, 8).join(','))
            if (/aweme[Ii]d/.test(k) && (typeof val === 'string' || typeof val === 'number')) 命中.push('props.' + k + '=' + val)
          }
        }
        f = f.return
        深++
      }
      if (命中.length) 线索.push({ 层, 命中: 命中.slice(0, 6) })
    }
    return 线索
  })()
  // 页面上有没有「作者/文案」这种能读到的文本块
  出.可能的文案块 = [...document.querySelectorAll('[data-e2e="video-desc"],[data-e2e="feed-video-desc"],[data-e2e="recommend-list-item-container"]')].slice(0, 3).map((n) => String(n.innerText || '').replace(/\s+/g, ' ').slice(0, 120))
  出.body片断 = String(document.body.innerText || '').replace(/\s+/g, ' ').slice(0, 400)
  return 出
})

if (截图) { try { await 页.screenshot({ path: 截图 }) } catch { /* */ } }
console.log(JSON.stringify({ ok: true, 浏览器: 挑了.说明, 页面: 结果 }, null, 1))
await 浏览器.close()
