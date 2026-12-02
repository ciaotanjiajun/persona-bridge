#!/usr/bin/env node
/**
 * 抽帧.mjs —— 把一条抖音视频**采样成几张画面**，给模型看。
 *
 * 参考 LockyBee/dsh-douyin-agent 的做法（README：「采样真实画面交给模型」，
 * video-storyboard.mjs 把多帧拼成分镜再压缩）。它不下载视频、不读音轨，
 * 就是「把页面上的视频画面截下来」。我们这边缺的正是这一步：
 * 现在 `--看` 只能读到文案、作者、评论数 —— 看不见画面，等于没看过。
 *
 * 注意两件事：
 *   ① 视频元素是 `<video>`，seek 之后**必须等它真的画出新的一帧**（seeked + 一帧 rAF），
 *      立刻截图会拍到上一帧。
 *   ② 截图要**裁到视频本身**：右侧那列赞/藏按钮和底部文案都别混进去，
 *      否则模型一半注意力在看 UI。
 *
 * 用法：node 抽帧.mjs --profile <资料> --作品 <id> [--张 4] [--质量 70] [--到 /tmp]
 * 输出一行 JSON：{ok, 作品id, 作者, 文案, 时长, 帧们:[{路, 宽, 高, 秒}]}
 */

import { createRequire } from 'node:module'
import { 启动选项 } from '../协议层/找浏览器.mjs'

const argv = process.argv.slice(2)
const 取 = (k, d = '') => {
  const i = argv.indexOf(k)
  return i >= 0 && i + 1 < argv.length ? argv[i + 1] : d
}
const 资料目录 = 取('--profile')
const 作品指定 = 取('--作品')
const 张数 = Math.max(2, Math.min(8, Number(取('--张', '4')) || 4))
const 质量 = Math.max(40, Math.min(90, Number(取('--质量', '70')) || 70))
const 目录 = 取('--到', '/tmp')
const cookie文件 = 取('--cookie')

const 排 = () => {
  for (const c of [process.env.DOUYIN_PUPPETEER, process.env.HOME + '/.local/share/布局自检/node_modules/puppeteer'].filter(Boolean)) {
    try { return createRequire(import.meta.url)(c) } catch { /* */ }
  }
}
const puppeteer = 排()
const 睡 = (ms) => new Promise((r) => setTimeout(r, ms))
const 说 = (o) => { console.log(JSON.stringify(o, null, 1)); process.exitCode = o.ok ? 0 : 1 }

const { 参, 挑了 } = 启动选项({ headless: true, 资料目录 })
const 浏览器 = await puppeteer.launch(参)
const 页 = (await 浏览器.pages())[0] || await 浏览器.newPage()

const 结果 = { ok: false, 浏览器: 挑了.说明, 作品id: 作品指定, 帧们: [], 说明: '' }
try {
  if (!/^\d{10,30}$/.test(作品指定)) throw new Error('缺 --作品（作品 id，一串数字）')
  await 页.goto('https://www.douyin.com/?modal_id=' + 作品指定, { waitUntil: 'domcontentloaded', timeout: 60000 })
  await 睡(7000)

  const 基本 = await 页.evaluate(() => {
    const v = [...document.querySelectorAll('video')]
      .filter((x) => x.getBoundingClientRect().width > 200)
      .sort((a, b) => b.getBoundingClientRect().width - a.getBoundingClientRect().width)[0]
    const 数 = (s) => { const e = document.querySelector(s); return e ? String(e.innerText || '').replace(/\s+/g, ' ').trim() : '' }
    if (!v) return null
    const r = v.getBoundingClientRect()
    return { 时长: Number(v.duration || 0), 宽: Math.round(r.width), 高: Math.round(r.height),
      x: Math.round(r.x), y: Math.round(r.y),
      作者: 数('[data-e2e="video-player-nickname"]') || 数('[data-e2e="feed-video-nickname"]'),
      文案: 数('[data-e2e="video-desc"]').slice(0, 200) }
  })
  if (!基本) throw new Error('页面上没有可截的视频元素（可能是图文/直播/广告位）')
  结果.作者 = 基本.作者
  结果.文案 = 基本.文案
  结果.时长 = Math.round(基本.时长)
  if (!基本.时长 || 基本.时长 < 1) throw new Error('读不到视频时长（' + 基本.时长 + '）')

  // 裁掉右侧按钮列（约 90px）和底部文案条（约 110px），只留画面
  const 边 = {
    x: 基本.x,
    y: 基本.y,
    width: Math.max(80, 基本.宽 - 90),
    height: Math.max(80, 基本.高 - 110),
  }
  结果.裁剪 = 边

  // 均匀取几个点（避开最开头/最末尾 —— 那两处常是黑帧或片尾卡）
  const 点们 = []
  for (let i = 0; i < 张数; i++) 点们.push(基本.时长 * (0.08 + 0.84 * (i / Math.max(1, 张数 - 1))))

  for (let i = 0; i < 点们.length; i++) {
    const 秒 = Math.round(点们[i] * 10) / 10
    // seek + 等「真的画出来了」：seeked 事件 + 两帧 rAF
    await 页.evaluate(async (t) => {
      const v = [...document.querySelectorAll('video')]
        .filter((x) => x.getBoundingClientRect().width > 200)
        .sort((a, b) => b.getBoundingClientRect().width - a.getBoundingClientRect().width)[0]
      if (!v) return
      v.pause()
      await new Promise((r) => {
        let 完 = false
        const 收 = () => { if (!完) { 完 = true; r() } }
        v.addEventListener('seeked', 收, { once: true })
        v.currentTime = t
        setTimeout(收, 2500)                       // 有的流 seek 慢，别死等
      })
      await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)))
    }, 秒)
    await 睡(350)
    const 路 = 目录 + '/抖音帧_' + 作品指定 + '_' + (i + 1) + '.jpg'
    await 页.screenshot({ path: 路, type: 'jpeg', quality: 质量, clip: 边 })
    结果.帧们.push({ 路, 秒, 宽: 边.width, 高: 边.height })
  }

  结果.ok = 结果.帧们.length > 0
  结果.说明 = '抽了 ' + 结果.帧们.length + ' 帧'
} catch (e) {
  结果.说明 = String(e && e.message || e).slice(0, 200)
} finally {
  try { await 浏览器.close() } catch { /* */ }
}
说(结果)
