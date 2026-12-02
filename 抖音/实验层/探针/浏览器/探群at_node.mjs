#!/usr/bin/env node
/** 探群at —— 在**抖音群**的输入框里敲一个「@」，看页面到底弹不弹成员列表。
 *
 * 要回答的问题：机器人能不能在群里 @ 到具体的人（而不是发一串纯文字「@昵称」）。
 * 做法只读：敲 @、截一张图、把页面上新冒出来的东西抄下来，**不发任何消息**（不按回车）。
 *
 * 用法（由 探群at.py 调，一般不用手敲）
 *   node 探群at.mjs --profile <资料目录> [--cookie <json>] [--群 大鸡窝] [--筛 喵]
 */
import { createRequire } from 'node:module'
import { readFileSync } from 'node:fs'
import { 启动选项 } from '../协议层/找浏览器.mjs'

const argv = process.argv.slice(2)
const 取 = (k, d = '') => { const i = argv.indexOf(k); return i >= 0 && i + 1 < argv.length ? argv[i + 1] : d }
const 资料目录 = 取('--profile')
const cookie文件 = 取('--cookie')
const 群目标 = 取('--群')
const 筛 = 取('--筛')
const 点谁 = 取('--点')
const 截图路径 = 取('--截图')

const 排 = () => {
  for (const c of [process.env.DOUYIN_PUPPETEER,
    process.env.HOME + '/.local/share/布局自检/node_modules/puppeteer'].filter(Boolean)) {
    try { return createRequire(import.meta.url)(c) } catch { /* 下一个 */ }
  }
  return null
}
const puppeteer = 排()
if (!puppeteer) { console.log(JSON.stringify({ ok: false, 说明: '找不到 puppeteer' })); process.exit() }
const 睡 = (ms) => new Promise((r) => setTimeout(r, ms))
const 说 = (o) => { console.log(JSON.stringify(o, null, 1)); process.exitCode = o.ok ? 0 : 1 }

const 找浮层 = (页) => 页.evaluate(() => {
    const 净 = (s) => String(s || '').replace(/\s+/g, '').trim()
    const 叶们 = Array.prototype.slice.call(document.querySelectorAll('div,span,li,p'))
      .filter((e) => e.children.length === 0 && 净(e.innerText) && 净(e.innerText).length <= 16)
    // 找「同一个父容器下有很多这种叶子」的那些容器，取子节点最多的
    const 数 = new Map()
    for (const 叶 of 叶们) {
      let p = 叶.parentElement
      for (let i = 0; i < 4 && p; i++) {
        // 只认看得见的浮层：位置 absolute/fixed，或者 z-index 很高
        const s = getComputedStyle(p)
        const r = p.getBoundingClientRect()
        const 像浮层 = (s.position === 'absolute' || s.position === 'fixed' || Number(s.zIndex) > 100)
        if (像浮层 && r.width > 120 && r.height > 80) {
          数.set(p, (数.get(p) || 0) + 1)
          break
        }
        p = p.parentElement
      }
    }
    const 排 = Array.from(数.entries()).sort((a, b) => b[1] - a[1])
    if (!排.length) return null
    const 框 = 排[0][0]
    const r = 框.getBoundingClientRect()
    // 一行行抄：叶子节点（名字）各自的位置，方便后面按名字点
    const 行 = Array.prototype.slice.call(框.querySelectorAll('div,span,li'))
      .filter((e) => e.children.length === 0 && 净(e.innerText))
      .map((e) => {
        const q = e.getBoundingClientRect()
        return { 名: 净(e.innerText).slice(0, 24), x: Math.round(q.x + q.width / 2),
          y: Math.round(q.y + q.height / 2), 宽: Math.round(q.width), 高: Math.round(q.height) }
      })
    return { 类: String(框.className || '').slice(0, 80), 位: [Math.round(r.x), Math.round(r.y)],
      宽: Math.round(r.width), 高: Math.round(r.height), 文: String(框.innerText || '')
        .replace(/\s+/g, ' ').slice(0, 200), 行们: 行.slice(0, 40), 行数: 行.length }
  })


const { 参, 挑了 } = 启动选项({ headless: true, 资料目录 })
const 浏览器 = await puppeteer.launch(参)
const 页 = (await 浏览器.pages())[0] || await 浏览器.newPage()
const 结果 = { ok: false, 浏览器: 挑了 && 挑了.路径 }
try {
  await 页.setUserAgent?.('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 ' +
    '(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36')
  if (cookie文件) {
    let 原 = {}
    try { 原 = JSON.parse(readFileSync(cookie文件, 'utf8')) } catch { 原 = {} }
    const 要 = Object.entries(原).filter(([, v]) => v)
    if (要.length) {
      await 页.goto('https://www.douyin.com/', { waitUntil: 'domcontentloaded', timeout: 60000 })
      const 到点 = Math.floor(Date.now() / 1000) + 30 * 86400
      for (const [名, 值] of 要) {
        for (const 域 of ['.douyin.com', 'www.douyin.com']) {
          try {
            await 浏览器.setCookie({ name: 名, value: String(值), domain: 域, path: '/',
              secure: true, httpOnly: true, sameSite: 'Lax', expires: 到点 })
          } catch { /* 单条失败不影响其它 */ }
        }
      }
    }
  }
  await 页.goto('https://www.douyin.com/chat', { waitUntil: 'domcontentloaded', timeout: 60000 })

  // 等会话列表
  let 个数 = 0
  for (let i = 0; i < 25; i++) {
    个数 = await 页.evaluate(() => document.querySelectorAll('[data-e2e="conversation-item"]').length)
    if (个数) break
    await 睡(1000)
  }
  结果.会话个数 = 个数
  if (!个数) throw new Error('会话列表没画出来（没登录？页面改版？）')

  // 点开会话：按昵称找那一行
  const 点 = await 页.evaluate((名) => {
    const 行们 = Array.prototype.slice.call(document.querySelectorAll('[data-e2e="conversation-item"]'))
    const 净 = (s) => String(s || '').replace(/\s+/g, '')
    const 候选 = 名 ? 行们.filter((n) => 净(n.innerText).includes(净(名))) : 行们
    const 行 = 候选[0]
    if (!行) return { ok: false, 有: 行们.map((n) => String(n.innerText || '').replace(/\s+/g, ' ').slice(0, 30)) }
    const r = 行.getBoundingClientRect()
    行.scrollIntoView({ block: 'center' })
    return { ok: true, x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2),
      文: String(行.innerText || '').replace(/\s+/g, ' ').slice(0, 40) }
  }, 群目标)
  结果.点开的行 = 点.文 || null
  if (!点.ok) throw new Error('没找到会话行：' + JSON.stringify(点.有 || []))
  await 页.mouse.click(点.x, 点.y)
  await 睡(2500)

  // 记下敲 @ 之前的页面文字，敲完好做差集
  const 文前 = await 页.evaluate(() => String(document.body.innerText || ''))
  const 框 = await 页.evaluate(() => {
    const 框们 = Array.prototype.slice
      .call(document.querySelectorAll('[contenteditable="true"], textarea'))
      .filter((e) => { const r = e.getBoundingClientRect(); return r.width > 80 && r.height > 10 })
    if (!框们.length) return null
    const 选 = 框们.sort((a, b) => {
      const ra = a.getBoundingClientRect(), rb = b.getBoundingClientRect()
      return (rb.bottom - ra.bottom) || (rb.width - ra.width)
    })[0]
    选.setAttribute('data-探框', '1')
    const r = 选.getBoundingClientRect()
    return { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) }
  })
  if (!框) throw new Error('找不到输入框')
  await 页.mouse.click(框.x, 框.y)
  await 睡(600)
  await 页.keyboard.type('@', { delay: 150 })
  await 睡(1800)

  结果.敲完框里 = await 页.evaluate(() => {
    const e = document.querySelector('[data-探框="1"]')
    return e ? String(e.innerText || e.value || '').replace(/[\u200b]/g, '') : ''
  })

  const 文后 = await 页.evaluate(() => String(document.body.innerText || ''))
  const 前集 = new Set(文前.split('\n').map((s) => s.trim()).filter(Boolean))
  结果.新增行 = 文后.split('\n').map((s) => s.trim()).filter((s) => s && !前集.has(s)).slice(0, 30)

  let 浮层 = await 找浮层(页)
  结果.浮层 = 浮层

  if (筛) {
    await 页.keyboard.type(筛, { delay: 120 })
    await 睡(1500)
    结果.筛后 = await 页.evaluate(() => {
      const e = document.querySelector('[data-探框="1"]')
      const 文 = String(document.body.innerText || '').replace(/\n+/g, ' | ').slice(0, 400)
      return { 框里: e ? String(e.innerText || '').replace(/[\u200b]/g, '') : '', 页文: 文 }
    })
    浮层 = await 找浮层(页)                 // 筛完列表会变，坐标得重新抄一次
    结果.筛后浮层 = 浮层
  }

  // --点 <昵称>：从浮层里按名字点一个人，然后把输入框的结构抄下来（**不按回车**）
  if (点谁 && 浮层) {
    const 中 = 浮层.行们.find((x) => x.名 === 点谁) ||
      浮层.行们.find((x) => x.名.includes(点谁) || 点谁.includes(x.名))
    if (!中) {
      结果.点谁 = { 没找到: 点谁, 有: 浮层.行们.map((x) => x.名) }
    } else {
      await 页.mouse.click(中.x, 中.y)
      await 睡(1200)
      结果.点谁 = await 页.evaluate(() => {
        const e = document.querySelector('[data-探框="1"]')
        return {
          点了: null,
          框文本: e ? String(e.innerText || '').replace(/\u200b/g, '') : '',
          // 结构是关键：真 at 段在 contenteditable 里通常是个 span（带 data-* / 特殊类）
          框html: e ? String(e.innerHTML || '').slice(0, 800) : '',
          框html子: e ? Array.prototype.slice.call(e.children).map((c) => ({
            标: c.tagName, 类: String(c.className || '').slice(0, 60),
            属性: Array.prototype.slice.call(c.attributes).map((a) => a.name + '=' + String(a.value).slice(0, 40)),
            文: String(c.innerText || '').slice(0, 30),
          })) : [],
        }
      })
      if (点谁) 结果.点谁.目标 = 点谁
      // 清空输入框（Ctrl+A 再退格），不留草稿
      await 页.keyboard.down('Control')
      await 页.keyboard.press('KeyA')
      await 页.keyboard.up('Control')
      await 页.keyboard.press('Backspace')
      await 睡(400)
      结果.清空后 = await 页.evaluate(() => {
        const e = document.querySelector('[data-探框="1"]')
        return e ? String(e.innerText || '').replace(/\u200b/g, '') : ''
      })
    }
  }

  if (截图路径) { try { await 页.screenshot({ path: 截图路径 }) } catch { /* */ } }
  结果.ok = true
} catch (e) {
  结果.说明 = String((e && e.message) || e).slice(0, 300)
} finally {
  try { await 浏览器.close() } catch { /* */ }
}
说(结果)
