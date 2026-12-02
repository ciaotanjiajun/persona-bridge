#!/usr/bin/env node
/** 探分享2 —— 打开分享面板，把「分享给朋友」那段的结构摸清楚（不发东西）。 */
import { createRequire } from 'node:module'
import { 启动选项 } from '../协议层/找浏览器.mjs'
const argv = process.argv.slice(2)
const 取 = (k, d = '') => { const i = argv.indexOf(k); return i >= 0 && i + 1 < argv.length ? argv[i + 1] : d }
const 资料目录 = 取('--profile'); const 作品指定 = 取('--作品')
const 排 = () => { for (const c of [process.env.DOUYIN_PUPPETEER, process.env.HOME + '/.local/share/布局自检/node_modules/puppeteer'].filter(Boolean)) { try { return createRequire(import.meta.url)(c) } catch { } } }
const puppeteer = 排(); const 睡 = (ms) => new Promise((r) => setTimeout(r, ms))
const 说 = (o) => { console.log(JSON.stringify(o, null, 1)); process.exitCode = o.ok ? 0 : 1 }
const { 参 } = 启动选项({ headless: true, 资料目录 })
const 浏览器 = await puppeteer.launch(参)
const 页 = (await 浏览器.pages())[0] || await 浏览器.newPage()
const 结果 = { ok: false }
try {
  await 页.goto('https://www.douyin.com/?modal_id=' + 作品指定, { waitUntil: 'domcontentloaded', timeout: 60000 })
  await 睡(8000)
  const 位 = await 页.evaluate(() => {
    const 见 = [...document.querySelectorAll('[data-e2e="video-player-share"]')]
      .find((e) => { const r = e.getBoundingClientRect(); return r.width > 4 && r.height > 4 })
    if (!见) return null
    const r = 见.getBoundingClientRect()
    return { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) }
  })
  await 页.mouse.move(位.x, 位.y, { steps: 6 }); await 睡(300)
  await 页.mouse.click(位.x, 位.y); await 睡(4000)
  结果.结构 = await 页.evaluate(() => {
    // 找所有写着「分享给朋友」的元素，取它最近的容器，再列出容器里每一行
    const 标 = [...document.querySelectorAll('div,span')].filter((e) => String(e.innerText || '').trim() === '分享给朋友')
      .pop()
    if (!标) return { 没找到: true }
    let 框 = 标
    for (let i = 0; i < 6; i++) {
      if (!框.parentElement) break
      框 = 框.parentElement
      if (框.innerText && 框.innerText.includes('复制链接')) break
    }
    const 行 = [...框.querySelectorAll('*')].filter((e) => {
      const t = String(e.innerText || '').trim()
      return t === '分享' && e.children.length === 0
    }).map((e) => {
      // 往上找有意义的行容器
      let p = e, 链 = []
      for (let i = 0; i < 5 && p; i++) {
        链.push({ 标: p.tagName + '.' + String(p.className || '').slice(0, 40), 文: String(p.innerText || '').replace(/\s+/g, ' ').slice(0, 40) })
        p = p.parentElement
      }
      const r = e.getBoundingClientRect()
      return { 分享按钮: { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2), 宽: Math.round(r.width) }, 链 }
    })
    return {
      框类: String(框.className || '').slice(0, 80),
      框文: String(框.innerText || '').replace(/\s+/g, ' ').slice(0, 200),
      行们: 行,
    }
  })
  await 页.keyboard.press('Escape'); await 睡(600)
  结果.ok = true
} catch (e) { 结果.说明 = String(e && e.message || e).slice(0, 200) }
finally { try { await 浏览器.close() } catch { } }
说(结果)
