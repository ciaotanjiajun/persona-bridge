#!/usr/bin/env node
/**
 * 刷视频.mjs —— 推荐流「刷」和「说话」这三件事：看、刷、评论、弹幕。
 *
 * 为什么是浏览器
 * ---------------------------------------------------------------------------
 * 私信那条路已经证明：抖音网页版的**发**没有可用的 HTTP 口（`接口实测.md` 记着
 * 2026-11-26 又探了一遍）。评论/弹幕同属「发」，能走的路只有一条 ——
 * **在抖音自己的前端里打字，让页面自己去签名、去连接**。
 * 播放推进（下一条）就更没有 HTTP 口了：那是前端的滑动容器，只能点、只能滚。
 *
 * 所以这一份只做四件事，一件也不多做：
 *   ① --看        推荐流里**当前在放**的那条：作品 id、作者、文案、进度/时长、评论数
 *   ② --下一条    往下翻一条（滚轮），**回读作品 id 变了**才算翻过去了
 *   ③ --评论      进作品页，点开评论框，打字，点发送，然后**回读评论列表**里有没有这条
 *   ④ --弹幕      视频弹幕（作品页/推荐流底部的「发一条（友好的）弹幕吧」+ 发送）
 *   ⑤ --直播间们  直播首页的房间号（拿 `--房间` 用）
 *   ⑥ --直播弹幕  进直播间（`live.douyin.com/<房间号>`），打字回车，**回读聊天列表**
 *   ⑦ --自动刷    连着刷 N 条：看 → 随机停 5–20 秒 → 翻下一条，全程一个浏览器会话
 *
 * 选择器一条都不是猜的（2026-11-26 只读探针在真号上量出来的）：
 *   · 当前作品 id：`[data-e2e="feed-active-video"]` 上的 `data-e2e-vid`
 *     （React fiber 里同一份叫 `awemeInfo.id`，两处对得上，所以不是巧合）
 *   · 作者 `[data-e2e="feed-video-nickname"]`、文案 `[data-e2e="video-desc"]`
 *   · 评论列表 `[data-e2e="comment-list"]` / 每条 `[data-e2e="comment-item"]`
 *   · 评论输入：`.comment-input-inner-container .public-DraftEditor-content`
 *     （Draft.js，**必须先点一下「留下你的精彩评论吧」/输入区**才挂上编辑态）
 *   · 视频弹幕：`[data-e2e="danmaku-container"]` 里的 `input[placeholder*="弹幕"]`
 *     + 同一个容器里的「发送」按钮
 *   · 直播间弹幕：`div.zone-container.editor-kit-container[contenteditable]`
 *     （placeholder「与大家互动一下...」），聊天列表 `.webcast-chatroom___list`
 *
 * 用法（一般不手敲，由 `刷视频.py` 调）
 *   node 刷视频.mjs --profile <dir> --看
 *   node 刷视频.mjs --profile <dir> --下一条 --次 3
 *   node 刷视频.mjs --profile <dir> --自动刷 --条数 10 --最短秒 5 --最长秒 20
 *   node 刷视频.mjs --profile <dir> --评论 --文字 "说得对" [--作品 7xxxxxxxxxxxxxxx]
 *   node 刷视频.mjs --profile <dir> --弹幕 --文字 "哈哈" [--作品 …]
 *   node 刷视频.mjs --profile <dir> --直播间们
 *   node 刷视频.mjs --profile <dir> --直播弹幕 --房间 763742395868 --文字 "在的"
 *
 * 输出：stdout **只有一行 JSON**（日志一律 stderr）。退出码 0 = ok。
 *   · 发出去的动作，判据一律是**回读**：评论看评论列表、弹幕看弹幕层、直播看聊天列表。
 *     回读不到就如实说「结果不明」，**不假装发成功**（这跟发私信那条桥一个规矩）。
 */

import { createRequire } from 'node:module'
import { readFileSync } from 'node:fs'

import { 启动选项 } from './找浏览器.mjs'

const argv = process.argv.slice(2)
const 取 = (k, d = '') => {
  const i = argv.indexOf(k)
  return i >= 0 && i + 1 < argv.length ? argv[i + 1] : d
}
const 有 = (k) => argv.includes(k)

const 资料目录 = 取('--profile')
const 文字 = 取('--文字')
const 作品指定 = 取('--作品')
const 房间 = 取('--房间')
const 次 = Math.max(1, Math.min(20, Number(取('--次', '1')) || 1))
const 条数 = Math.max(1, Math.min(200, Number(取('--条数', '10')) || 10))
const 最短秒 = Math.max(1, Number(取('--最短秒', '5')) || 5)
const 最长秒 = Math.max(最短秒, Number(取('--最长秒', '20')) || 20)
const 用户指定 = 取('--用户')
const 截图 = 取('--截图')
// --cookie <json 文件>：账号信息.yaml 里那份**已验证有效**的 cookie，由 刷视频.py 传进来。
const cookie文件 = 取('--cookie')
// --抽帧：把作品采样成几张画面（给模型看）。--张/--质量/--到 是它的旋钮。
const 帧张数 = Math.max(2, Math.min(8, Number(取('--张', '4')) || 4))
const 帧质量 = Math.max(40, Math.min(90, Number(取('--质量', '70')) || 70))
const 帧目录 = 取('--到', '/tmp')
// --有头：开一个能看见的窗口。抖音有时要人对一次二次验证（短信/原设备扫码），
// 无头窗口里没人能过，所以留这个口子；平时一律无头。
const 有头 = 有('--有头')
const 模式 = 有('--抽帧') ? '抽帧'
  : 有('--看') ? '看'
  : 有('--点赞') ? '点赞'
  : 有('--取消赞') ? '取消赞'
  : 有('--收藏') ? '收藏'
  : 有('--取消收藏') ? '取消收藏'
  : 有('--关注') ? '关注'
  : 有('--取关') ? '取关'
  : 有('--评论们') ? '评论们'
  : 有('--下一条') ? '下一条'
    : 有('--自动刷') ? '自动刷'
      : 有('--删评论') ? '删评论'
      : 有('--评论') ? '评论'
        : 有('--弹幕') ? '弹幕'
          : 有('--直播间们') ? '直播间们'
            : 有('--直播弹幕') ? '直播弹幕' : ''

// 起来之后验到的登录身份（昵称/uid），每个结果的 `登录` 那格都带出去 ——
// 「游客在点但看着像成功」是这个号上摔过最贵的一次，所以要能一眼看见。
let 登录者 = { uid: '', 昵称: '' }
const 说 = (o) => {
  console.log(JSON.stringify({ ...o, 登录: 登录者.昵称 || '' }, null, 1))
  process.exitCode = o.ok ? 0 : 1
}
const 睡 = (ms) => new Promise((r) => setTimeout(r, ms))

/**
 * 拟人点击 —— 为什么不用 `页.mouse.click()`。
 *
 * `mouse.click()` 是「移动→按下→抬起」三件事挤在同一毫秒里完成的：没有轨迹、没有停顿。
 * 抖音的 `a_bogus` 是**行为签名**（前端 SDK 把鼠标轨迹/时间间隔一起编码进去），
 * 这种瞬时点击签出来的票很可能被服务端认成脚本 —— 读接口照样放行，
 * 写接口（点赞/收藏/关注）就「收下不算数」。
 * 所以这里先抖着移过去（steps）、停一下、按下按住一会儿再抬起。
 */
async function 拟人点击(页, x, y) {
  const 抖 = () => (Math.random() - 0.5) * 6
  try { await 页.mouse.move(x + 抖() * 4, y + 抖() * 4, { steps: 8 }) } catch { /* */ }
  await 睡(120 + Math.round(Math.random() * 200))
  try { await 页.mouse.move(x + 抖(), y + 抖(), { steps: 4 }) } catch { /* */ }
  await 睡(70 + Math.round(Math.random() * 120))
  try { await 页.mouse.down() } catch { /* */ }
  await 睡(70 + Math.round(Math.random() * 90))
  try { await 页.mouse.up() } catch { /* */ }
}


if (!资料目录) { 说({ ok: false, 说明: '缺 --profile（浏览器资料目录）' }); process.exit() }
if (!模式) {
  说({ ok: false, 说明: '缺模式：--看 / --下一条 / --自动刷 / --点赞 / --取消赞 / --收藏 / --取消收藏 / '
    + '--关注 / --取关 / --评论们 / --评论 / --删评论 / --弹幕 / --直播间们 / --直播弹幕' })
  process.exit()
}
if ((模式 === '评论' || 模式 === '弹幕' || 模式 === '删评论' || 模式 === '直播弹幕') && !String(文字 || '').trim()) {
  说({ ok: false, 说明: '缺 --文字（要说的话）' }); process.exit()
}
if (模式 === '抽帧' && !/^\d{10,30}$/.test(作品指定)) {
  说({ ok: false, 说明: '缺 --作品（抽帧要指名道姓抽哪一条）' }); process.exit()
}
if (模式 === '直播弹幕' && !/^\d{4,30}$/.test(房间)) {
  说({ ok: false, 说明: '缺 --房间（直播间号，一串数字；先用 --直播间们 拿）' }); process.exit()
}

/** puppeteer 从哪儿来：环境变量 → 本机那一份（跟 浏览器桥.mjs / 扫码登录.mjs 同一套找法）。 */
function 找puppeteer() {
  const 候选 = [
    process.env.DOUYIN_PUPPETEER,
    new URL('../node_modules/puppeteer/lib/esm/puppeteer/puppeteer.js', import.meta.url).pathname,
    process.env.HOME + '/.local/share/布局自检/node_modules/puppeteer',
  ].filter(Boolean)
  for (const c of 候选) {
    try { return createRequire(import.meta.url)(c) } catch { /* 下一个 */ }
  }
  return null
}

const puppeteer = 找puppeteer()
if (!puppeteer) {
  说({ ok: false, 说明: '找不到 puppeteer —— 设 DOUYIN_PUPPETEER 指到它的目录' })
  process.exit()
}

let 用哪个浏览器 = ''
let 浏览器 = null
let 发会话 = null
const 收尾 = async () => { try { if (浏览器) await 浏览器.close() } catch { /* 关不掉就算了 */ } }

const 推荐页 = 'https://www.douyin.com/?recommend=1&from_nav=1'

async function 起浏览器(地址) {
  let 参
  let 挑了
  ;({ 参, 挑了 } = 启动选项({ headless: !有头, 资料目录 }))
  用哪个浏览器 = 挑了.说明
  try {
    浏览器 = await puppeteer.launch(参)
  } catch (e) {
    const 文 = String(e && e.message || e)
    const 占 = /SingletonLock|ProcessSingleton|already (running|in use)|profile.*in use/i.test(文)
    说({ ok: false, 占用: 占,
      说明: 占
        ? '浏览器资料正被另一个窗口占着（扫码登录/发私信那个）。抖音一份 profile 只能一个浏览器用。'
        : '浏览器没起来：' + 文.slice(0, 200) })
    process.exit()
  }
  const 页 = (await 浏览器.pages())[0] || await 浏览器.newPage()
  // ⚠️ **不再改 UA**。以前统一塞一个 Windows 的 UA，可同一批请求里
  // `browser_platform=Linux x86_64`、`pc_libra_divert=Linux` 是浏览器自己报的 ——
  // 一个说 Windows、一个说 Linux，属于自动化最容易露的地方（2026-11-26 记）。
  // ---------------------------------------------------------------- 登录态
  // **每次起浏览器都注一遍**，不指望 profile 的 cookie 库。
  // 实测（2026-11-26）：sessionid 这类「会话 cookie」即使被设成 30 天过期，
  // `browser.setCookie` 写进去、会话里读得回来，**可浏览器一关，库里就没了**
  // （注入 → 关闭 → 查 sqlite：0 条）。而游客点赞的坑是「前端变蓝、接口回
  // is_digg=1、服务端不算数」—— 白查半天才看出来。所以宁可每次多花两秒。
  if (cookie文件) {
    let 原 = {}
    try { 原 = JSON.parse(readFileSync(cookie文件, 'utf8')) } catch { 原 = {} }
    const 要 = Object.entries(原).filter(([, v]) => v)
    if (要.length) {
      await 页.goto('https://www.douyin.com/', { waitUntil: 'domcontentloaded', timeout: 60000 })
      const 到 = Math.floor(Date.now() / 1000) + 30 * 86400
      for (const [名, 值] of 要) {
        for (const 域 of ['.douyin.com', 'www.douyin.com']) {
          try {
            await 浏览器.setCookie({ name: 名, value: String(值), domain: 域, path: '/',
              secure: true, httpOnly: true, sameSite: 'Lax', expires: 到 })
          } catch { /* 单条失败不影响其它 */ }
        }
      }
    }
  }
  await 页.goto(地址, { waitUntil: 'domcontentloaded', timeout: 60000 })

  // 验一次「真的登着」。⚠️ 这个接口**不带 COMMON 参数就一律回 status_code=8**
  // （看着像"没登录"，2026-11-26 被它骗过一次），所以必须带。
  登录者 = await 页.evaluate(async (q) => {
    try {
      const r = await fetch('/aweme/v1/web/user/profile/self/?' + q, { credentials: 'include' })
      const j = await r.json()
      const u = (j && j.user) || {}
      return { status_code: j && j.status_code, uid: String(u.uid || ''), 昵称: String(u.nickname || '') }
    } catch { return { uid: '', 昵称: '', 错: true } }
  }, COMMON)
  if (!登录者.uid) {
    说({ ok: false, 没登录: true,
      说明: '浏览器里没登录（profile/self 的 uid 是空的）—— 点/藏/关注/评论都会变成'
        + '「游客操作：前端变蓝、接口回 is_digg=1、服务端不算数」。跑一次 扫码登录.py',
      原样: 登录者 })
    await 收尾()
    process.exit()
  }
  return 页
}

/* ------------------------------------------------------------------ 读页面 */

/** 推荐流里「当前在放」的那一条。id 只认 `data-e2e-vid`（React 那边叫 awemeInfo.id，同一份）。 */
async function 读推荐流(页) {
  return 页.evaluate(() => {
    const 卡 = document.querySelector('[data-e2e="feed-active-video"]')
    const 标 = 卡 ? 卡.querySelector('video') : null
    const 大 = [...document.querySelectorAll('video')]
      .filter((v) => v.getBoundingClientRect().width > 200)
    const 在放 = 标 || 大.find((v) => !v.paused) || 大[0] || null
    const 数 = (s) => { const e = document.querySelector(s); return e ? String(e.innerText || '').replace(/\s+/g, ' ').trim() : '' }
    return {
      作品id: 卡 ? String(卡.getAttribute('data-e2e-vid') || '') : '',
      作者: 数('[data-e2e="feed-video-nickname"]'),
      文案: 数('[data-e2e="video-desc"]').slice(0, 200),
      评论数: 数('[data-e2e="feed-comment-icon"]'),
      时长: 在放 ? Math.round(在放.duration || 0) : 0,
      进度: 在放 ? Number((在放.currentTime || 0).toFixed(1)) : 0,
      暂停: 在放 ? 在放.paused : null,
      readyState: 在放 ? 在放.readyState : 0,
      有弹幕框: !!document.querySelector('[data-e2e="danmaku-container"] input[placeholder*="弹幕"]'),
      地址: location.href,
    }
  })
}

/** 翻下一条：滚轮最稳（箭头和 ArrowDown 也测过能过，但箭头有时压在浮层下面点不到）。 */
async function 切下一条(页) {
  const 前 = await 读推荐流(页)
  const 框 = await 页.evaluate(() => {
    const 卡 = document.querySelector('[data-e2e="feed-active-video"]')
    const v = 卡 ? 卡.querySelector('video') : document.querySelector('video')
    const r = v ? v.getBoundingClientRect() : { x: 400, y: 300, width: 600, height: 400 }
    return { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) }
  })
  await 页.mouse.move(框.x, 框.y)
  await 页.mouse.wheel({ deltaY: 1000 })
  let 后 = 前
  for (let i = 0; i < 12; i++) {
    await 睡(700)
    后 = await 读推荐流(页)
    if (后.作品id && 后.作品id !== 前.作品id) return { 翻了: true, 前, 后 }
  }
  // 滚轮没翻过去：兜底按一下 ↓（有些版本要靠键盘）
  await 页.keyboard.press('ArrowDown')
  for (let i = 0; i < 8; i++) {
    await 睡(700)
    后 = await 读推荐流(页)
    if (后.作品id && 后.作品id !== 前.作品id) return { 翻了: true, 前, 后, 靠: 'ArrowDown' }
  }
  return { 翻了: false, 前, 后 }
}

/** 等播放器就绪（readyState≥2）。直播间没有这个，读不到就当就绪。 */
async function 等就绪(页, 秒 = 20) {
  for (let i = 0; i < 秒; i++) {
    const 就 = await 页.evaluate(() => {
      const v = [...document.querySelectorAll('video')].some((x) => x.readyState >= 2)
      return v || location.href.includes('live.douyin.com')
    })
    if (就) return true
    await 睡(1000)
  }
  return false
}

/**
 * 抖音发出去之前可能弹**二次验证**（2026-11-26 实测：评论点发送后弹「接收短信验证码 ——
 * 为确保是本人操作抖音账号」，同时打了 `/aweme/v1/web/comment/publish` 和
 * `passport/safe/query_decision`，字留在框里）。
 * 这种事只能人来做（手机短信 / 原设备扫码），所以**认出来就明说**，不让上层当成「没发出去」重试。
 */
async function 要人验证(页) {
  return 页.evaluate(() => {
    const 文 = String(document.body.innerText || '')
    const 命中 = /接收短信验证码|为确保是本人操作|请输入验证码|安全验证|拖动滑块|请完成下方验证|使用原设备扫码/.test(文)
    const 框 = !!document.querySelector('#captcha_container,[id^="captcha_container"],[data-e2e="captcha-container"],[class*="second_verification"],[class*="secondVerification"]')
    return { 要: 命中 || 框, 片段: 命中 ? (文.match(/接收短信验证码|为确保是本人操作账号?[^\s]{0,10}|请输入验证码|安全验证|拖动滑块|使用原设备扫码/) || [''])[0] : '' }
  })
}

/* ------------------------------------------------------------------ 评论 */

/** 把评论列表读到最新在顶上（抖音是按时间倒序，最新的在最上面）。 */
async function 读评论(页, 最多 = 30) {
  return 页.evaluate((个) => {
    const 列 = document.querySelector('[data-e2e="comment-list"]')
    if (!列) return []
    return [...列.querySelectorAll('[data-e2e="comment-item"]')]
      .slice(0, 个)
      .map((e) => String(e.innerText || '').replace(/\s+/g, ' ').trim())
  }, 最多)
}

/**
 * 点开评论输入框。抖音的评论框是 Draft.js：**容器在、编辑器没挂上**时点它才长出来。
 * 所以这里做的不是「找输入框」，是「点一下输入区，再等编辑器出现」—— 两步都可能失败，
 * 失败就如实报，不硬塞。
 */
async function 打开发评论框(页) {
  const 有编辑器 = () => 页.evaluate(() =>
    !![...document.querySelectorAll('.public-DraftEditor-content')]
      .find((e) => { const r = e.getBoundingClientRect(); return r.width > 80 && r.height > 5 }))
  if (await 有编辑器()) return { 开了: true }
  // 先把评论输入行滚进视口 —— 有头窗口比无头矮，输入行常在折叠线以下，
  // 不在视口里点就是「点了个寂寞」（2026-11-26 实测：无头点得开，有头点不开）。
  await 页.evaluate(() => {
    const 容 = document.querySelector('.comment-input-inner-container, .comment-input-container, [data-e2e="comment-input"]')
    if (容 && 容.scrollIntoView) 容.scrollIntoView({ block: 'center' })
  })
  await 睡(600)
  // 点哪儿才长编辑器：优先点输入行本身（靠左那段空白），再退到「留下你的精彩评论吧」那行字。
  for (let 轮 = 0; 轮 < 4; 轮++) {
    const 位 = await 页.evaluate(() => {
      const 容 = document.querySelector('.comment-input-inner-container, .comment-input-container, [data-e2e="comment-input"]')
      if (容) {
        const r = 容.getBoundingClientRect()
        if (r.width > 100 && r.height > 10) return { x: Math.round(r.x + Math.min(60, r.width / 3)), y: Math.round(r.y + r.height / 2) }
      }
      const 提 = [...document.querySelectorAll('div,span,p')]
        .filter((e) => !e.childElementCount && /留下你的精彩评论|善语结善缘|说点什么/.test(String(e.textContent || '')))[0]
      if (!提) return null
      const r = 提.getBoundingClientRect()
      if (r.width < 20 || r.height < 5) return null
      return { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) }
    })
    if (位) { await 拟人点击(页, 位.x, 位.y); await 睡(1200) }
    for (let i = 0; i < 8; i++) {
      if (await 有编辑器()) return { 开了: true, 第几轮: 轮 }
      await 睡(800)
    }
  }
  return { 开了: false }
}

/**
 * 发视频评论。
 *
 * 发送按钮**不是**文字「发送」—— 是输入行右边那个红色上箭头的图标
 * （`span.wchsYBpK.jfGCpJo0`，2026-11-26 在真号上量出来的）。
 * 参考实现 dsh-douyin-agent 也是认 `jfGCpJo0` 这一格，两边对得上，所以不是巧合。
 * 回车 / Ctrl+Enter 都不发（实测按了没反应，字还留在框里）。
 *
 * 回读判据：编辑器空了 **且** 评论列表里出现这句一模一样的话。
 * 回读不到一律算「没发出去 / 结果不明」，不假装成功。
 */
async function 发评论(页, 话) {
  const 开 = await 打开发评论框(页)
  if (!开.开了) return { ok: false, 说明: '评论输入框点不开（页面可能改版/没登录/被风控）' }

  const 位 = await 页.evaluate(() => {
    const e = [...document.querySelectorAll('.public-DraftEditor-content')]
      .filter((x) => { const r = x.getBoundingClientRect(); return r.width > 80 && r.height > 5 }).pop()
    if (!e) return null
    e.setAttribute('data-评用框', '1')
    const r = e.getBoundingClientRect()
    return { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) }
  })
  if (!位) return { ok: false, 说明: '看不到评论编辑器（尺寸为 0）' }

  const 旧 = await 页.evaluate(() => {
    const e = document.querySelector('[data-评用框="1"]')
    return String((e && (e.innerText || e.textContent)) || '').replace(/[\u200b\s]/g, '')
  })
  if (旧) return { ok: false, 说明: '评论框里已经有草稿（' + 旧.slice(0, 20) + '），保留原样没动' }

  await 拟人点击(页, 位.x, 位.y)
  await 睡(400)
  if (!发会话) 发会话 = await 页.createCDPSession()
  // 多行照私信那条的教训：整串 \n 丢进去会「塞进去但发不出去」，所以按段塞。
  const 段们 = String(话).split('\n')
  for (let i = 0; i < 段们.length; i++) {
    if (i) { await 页.keyboard.down('Shift'); await 页.keyboard.press('Enter'); await 页.keyboard.up('Shift'); await 睡(150) }
    if (段们[i]) await 发会话.send('Input.insertText', { text: 段们[i] })
  }
  await 睡(900)

  const 进了 = await 页.evaluate(() => {
    const e = document.querySelector('[data-评用框="1"]')
    return String((e && (e.innerText || e.textContent)) || '').replace(/[\u200b]/g, '').trim()
  })
  if (!进了) return { ok: false, 发出: false, 说明: '字没进评论框（可能被风控拦了）' }

  // 发送键：输入行右侧那个 jfGCpJo0（打字之后才挂上）。等它出现再点，别硬点。
  let 钮 = null
  for (let i = 0; i < 8 && !钮; i++) {
    钮 = await 页.evaluate(() => {
      const 在框里 = [...document.querySelectorAll('.comment-input-inner-container .jfGCpJo0')]
        .filter((e) => { const r = e.getBoundingClientRect(); return r.width > 8 && r.height > 8 })
      const 候选 = 在框里.length ? 在框里
        : [...document.querySelectorAll('.jfGCpJo0')].filter((e) => { const r = e.getBoundingClientRect(); return r.width > 8 && r.height > 8 })
      if (!候选.length) return null
      const 选 = 候选[候选.length - 1]
      选.setAttribute('data-评发送', '1')
      const r = 选.getBoundingClientRect()
      return { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) }
    })
    if (!钮) await 睡(700)
  }
  if (!钮) return { ok: false, 发出: false, 说明: '找不到评论的发送键（jfGCpJo0 没出现）—— 没敢乱点，字留在框里' }

  await 拟人点击(页, 钮.x, 钮.y)

  const 要 = String(话).replace(/\s+/g, ' ').trim()
  const 查 = () => 页.evaluate((t) => {
    const 编 = document.querySelector('[data-评用框="1"]')
    const 编辑器剩 = String((编 && (编.innerText || 编.textContent)) || '').replace(/[\u200b\s]/g, '').length
    const 列 = document.querySelector('[data-e2e="comment-list"]')
    const 行们 = 列 ? [...列.querySelectorAll('[data-e2e="comment-item"]')].map((e) => String(e.innerText || '').replace(/\s+/g, ' ').trim()) : []
    const 在列表里 = 行们.some((行) => 行.includes(t))
    // 有的版式不把新评论塞进 comment-list，而是散在评论面板里 —— 兜底按「整页文本节点里有这句」
    const 在页面里 = !编辑器剩 && [...document.querySelectorAll('*')]
      .some((e) => !e.childElementCount && String(e.textContent || '').trim() === t)
    return { 编辑器剩, 在列表里, 在页面里, 列表头: 行们.slice(0, 3), 列表条数: 行们.length }
  }, 要)

  let 状 = await 查()
  for (let i = 0; i < 15 && !(状.在列表里 || 状.在页面里); i++) {
    await 睡(1000)
    状 = await 查()
  }
  let 成了 = (状.在列表里 || 状.在页面里) && 状.编辑器剩 === 0
  let 验 = 成了 ? { 要: false } : await 要人验证(页)
  /* 要验证 + 这个窗口人看得见（--有头）→ **等人把验证做完**，然后看抖音自己会不会补发。
     抖音验完之后一般会接着把这条发出去；也可能只解锁不发 —— 所以两种都认：
     编辑器空了 + 列表里出现了这句 = 发了。等不到就如实说没发出去（不重按发送键）。
     无头窗口没人能验，直接如实报，不白等三分钟。 */
  let 等验证秒 = 0
  let 补按次数 = 0
  if (验.要 && 有头) {
    for (let i = 0; i < 180; i++) {
      await 睡(1000)
      等验证秒 = i + 1
      状 = await 查()
      成了 = (状.在列表里 || 状.在页面里) && 状.编辑器剩 === 0
      if (成了) break
      const 还 = await 要人验证(页)
      if (!还.要 && 状.编辑器剩 === 0) { 成了 = true; break }
      // 验完了但抖音只解除拦截、没自动补发（字还在框里）→ 再按一次发送键。
      // 只在「验证确实消失了」之后按，而且最多按两次，不刷屏。
      if (!还.要 && 状.编辑器剩 > 0 && 补按次数 < 2) {
        const 钮2 = await 页.evaluate(() => {
          const 候 = [...document.querySelectorAll('.comment-input-inner-container .jfGCpJo0')]
            .filter((e) => { const r = e.getBoundingClientRect(); return r.width > 8 && r.height > 8 })
          if (!候.length) return null
          const r = 候[候.length - 1].getBoundingClientRect()
          return { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) }
        })
        if (钮2) { 补按次数++; await 拟人点击(页, 钮2.x, 钮2.y); await 睡(1500) }
      }
    }
    验 = 成了 ? { 要: false } : await 要人验证(页)
  }
  return {
    ok: 成了, 发出: 成了, 回读: !!(状.在列表里 || 状.在页面里), 要人验证: 验.要, 等验证秒,
    输入框剩余: 状.编辑器剩, 列表条数: 状.列表条数, 列表头条: 状.列表头,
    说明: 成了 ? '评论列表里回读到了这条（输入框也空了）'
      : 验.要
        ? '抖音要二次验证（' + (验.片段 || '短信/扫码') + '）—— 这条评论没发出去'
          + (有头 ? '；等 ' + 等验证秒 + ' 秒没见到验证完成' : '；得用 --有头 开个窗口让人验一次')
        : (状.编辑器剩 > 0 ? '字还在框里，没发出去' : '输入框空了但列表没回读到 —— 结果不明，没有再点'),
  }
}

/**
 * 删掉自己发的一条评论（按**文字**找，不按 id —— 抖音的评论 id 前端不给我们稳定的那一份）。
 *
 * 为什么单独一个动作：评论是公开的，发错了要能收回来。这条路跟「发」一样脆：
 * 列表按热度排，自己刚发的那条（0 赞）常常在后面，得先**滚到它**才谈得上删。
 * 删除入口是每行右边那个 `···`（`div.d1ZggioA` / `[data-e2e="video-comment-more"]`），
 * 点开才有「删除」。
 *
 * @returns {ok, 删了, 滚了几轮, 说明}
 */
async function 删评论(页, 话) {
  const 要 = String(话).replace(/\s+/g, ' ').trim()
  const 有这行 = () => 页.evaluate((t) =>
    [...document.querySelectorAll('[data-e2e="comment-item"]')]
      .some((e) => String(e.innerText || '').includes(t)), 要)

  // ① 等评论区先长出来（首屏只有 5 条，得等它渲染），再滚到它（最多 60 屏）
  for (let i = 0; i < 20; i++) {
    const 条 = await 页.evaluate(() => document.querySelectorAll('[data-e2e="comment-item"]').length)
    if (条 >= 3) break
    await 睡(1000)
  }
  let 轮 = 0
  for (; 轮 < 60; 轮++) {
    if (await 有这行()) break
    // 滚轮必须落在**评论区里**才滚得动评论；落在视频上就是滚整页（会一路滚到底然后什么也不发生）
    const 区 = await 页.evaluate(() => {
      const 列 = document.querySelector('[data-e2e="comment-list"]')
      const r = 列 ? 列.getBoundingClientRect() : null
      if (!r || r.width < 50) return null
      return { x: Math.round(r.x + Math.min(200, r.width / 2)), y: Math.round(Math.min(innerHeight - 60, Math.max(60, r.y + 40))) }
    })
    await 页.mouse.move(区 ? 区.x : 400, 区 ? 区.y : 800)
    await 页.mouse.wheel({ deltaY: 1200 })
    await 睡(1400)
  }
  if (!(await 有这行())) {
    return { ok: false, 删了: false, 滚了几轮: 轮,
      说明: '评论列表里滚了 ' + 轮 + ' 屏也没找到这句（可能已经删了，或不在这个作品的评论区）' }
  }

  // ② 把它滚到视口中间，悬停，点行右边那个 ···
  await 页.evaluate((t) => {
    const 行 = [...document.querySelectorAll('[data-e2e="comment-item"]')]
      .find((e) => String(e.innerText || '').includes(t))
    if (行) { 行.setAttribute('data-我行', '1'); 行.scrollIntoView({ block: 'center' }) }
  }, 要)
  await 睡(1000)
  const 位 = await 页.evaluate(() => {
    const 行 = document.querySelector('[data-我行="1"]')
    if (!行) return null
    const r = 行.getBoundingClientRect()
    return { x: Math.round(r.right - 30), y: Math.round(r.top + 15) }
  })
  if (!位) return { ok: false, 删了: false, 说明: '这条评论在列表里又找不到了（页面重渲染）' }
  await 页.mouse.move(位.x, 位.y)
  await 睡(1200)

  const 更多 = await 页.evaluate(() => {
    const 行 = document.querySelector('[data-我行="1"]')
    const 候选 = [...行.querySelectorAll('[data-e2e="video-comment-more"], .d1ZggioA')]
      .filter((e) => { const r = e.getBoundingClientRect(); return r.width > 4 && r.height > 4 })
    if (!候选.length) return null
    候选[候选.length - 1].setAttribute('data-我更多', '1')
    const r = 候选[候选.length - 1].getBoundingClientRect()
    return { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) }
  })
  if (!更多) return { ok: false, 删了: false, 说明: '这条评论上没有 ··· 入口（可能不是自己的评论）' }
  await 拟人点击(页, 更多.x, 更多.y)
  await 睡(1500)

  // ③ 菜单里点「删除」
  const 删 = await 页.evaluate(() => {
    const 候选 = [...document.querySelectorAll('div,span,li,button')]
      .filter((e) => !e.childElementCount && /^(删除|删除评论)$/.test(String(e.textContent || '').trim()))
      .map((e) => ({ e, r: e.getBoundingClientRect() }))
      .filter((x) => x.r.width > 8 && x.r.height > 8)
    if (!候选.length) return null
    候选[0].e.setAttribute('data-我删', '1')
    return { x: Math.round(候选[0].r.x + 候选[0].r.width / 2), y: Math.round(候选[0].r.y + 候选[0].r.height / 2) }
  })
  if (!删) return { ok: false, 删了: false, 说明: '··· 点开了但没有「删除」这一项（不是自己的评论？）' }
  await 拟人点击(页, 删.x, 删.y)
  await 睡(1200)

  // 可能要再确认一次
  const 确认 = await 页.evaluate(() => {
    const 候选 = [...document.querySelectorAll('button,div,span')]
      .filter((e) => /^(确定|确认|删除)$/.test(String(e.textContent || '').trim()))
      .map((e) => ({ e, r: e.getBoundingClientRect() }))
      .filter((x) => x.r.width > 20 && x.r.width < 200 && x.r.height > 15)
    if (!候选.length) return null
    // 确认框里的按钮一般在页面正中偏下；挑离屏幕中心最近的那个
    候选.sort((a, b) => Math.abs(a.r.y - innerHeight / 2) - Math.abs(b.r.y - innerHeight / 2))
    return { x: Math.round(候选[0].r.x + 候选[0].r.width / 2), y: Math.round(候选[0].r.y + 候选[0].r.height / 2) }
  })
  if (确认) { await 拟人点击(页, 确认.x, 确认.y); await 睡(1200) }

  // ④ 回读：这句从列表里消失了才算删掉
  let 没了 = false
  for (let i = 0; i < 10 && !没了; i++) {
    await 睡(1000)
    没了 = !(await 有这行())
  }
  return { ok: 没了, 删了: 没了, 滚了几轮: 轮,
    说明: 没了 ? '评论列表里已经没有这句了（删掉了）' : '点了删除但列表里还看得见 —— 结果不明，去页面看一眼' }
}

/* ------------------------------------------------------------------ 弹幕 */

/**
 * 视频弹幕：推荐流/作品页底部那个「发一条（友好的）弹幕吧」+ 同容器里的「发送」。
 * 回读：抖音的弹幕层是**飘过去的**，掉帧/清屏时读不到，所以判据取
 * 「输入框清空 + 弹幕层/评论列表里出现这句（能读到就算）」，读不到就说结果不明。
 */
async function 发视频弹幕(页, 话) {
  const 位 = await 页.evaluate(() => {
    const 输 = [...document.querySelectorAll('[data-e2e="danmaku-container"] input, [data-e2e="danmaku-container"] [contenteditable="true"]')]
      .filter((e) => { const r = e.getBoundingClientRect(); return r.width > 40 && r.height > 8 })
      .find((e) => /弹幕/.test(String(e.getAttribute('placeholder') || e.getAttribute('data-placeholder') || '')))
      || [...document.querySelectorAll('[data-e2e="danmaku-container"] input, [data-e2e="danmaku-container"] [contenteditable="true"]')]
        .filter((e) => { const r = e.getBoundingClientRect(); return r.width > 40 && r.height > 8 })[0]
    if (!输) return null
    输.setAttribute('data-弹用框', '1')
    const r = 输.getBoundingClientRect()
    return { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2),
      占位: 输.getAttribute('placeholder') || 输.getAttribute('data-placeholder') || '' }
  })
  if (!位) return { ok: false, 说明: '这个页面没有弹幕输入框（推荐流/作品页才有；直播间走 --直播弹幕）' }

  await 拟人点击(页, 位.x, 位.y)
  await 睡(400)
  if (!发会话) 发会话 = await 页.createCDPSession()
  await 发会话.send('Input.insertText', { text: String(话).replace(/\n/g, ' ') })
  await 睡(600)
  const 进了 = await 页.evaluate(() => {
    const e = document.querySelector('[data-弹用框="1"]')
    return e ? String(e.value !== undefined ? e.value : e.innerText || '') : ''
  })
  if (!String(进了).trim()) return { ok: false, 发出: false, 说明: '字没进弹幕框（可能被风控拦了）' }

  const 钮 = await 页.evaluate(() => {
    const 容 = document.querySelector('[data-e2e="danmaku-container"]')
    if (!容) return null
    /* ⚠️ 外层容器（.isDark.BpJmrV14 / .danmakuInputContainer）的 textContent 也正好是
       「发送」两个字，按「第一个」取会点到 309px 宽的**外框**上 —— 点了什么都不会发生，
       字一直留在框里（2026-11-26 实测就是这个坑）。所以取**最窄的那个叶子**：真按钮 60px。 */
    const 钮们 = [...容.querySelectorAll('div,button,span')]
      .filter((e) => /^发送$/.test(String(e.textContent || '').trim()))
      .map((e) => { const r = e.getBoundingClientRect(); return { e, r } })
      .filter((x) => x.r.width > 20 && x.r.width < 160 && x.r.height > 10)
      .sort((a, b) => (a.e.childElementCount - b.e.childElementCount) || (a.r.width - b.r.width))
    if (!钮们.length) return null
    钮们[0].e.setAttribute('data-弹发送', '1')
    const r = 钮们[0].r
    return { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) }
  })
  if (钮) await 拟人点击(页, 钮.x, 钮.y)
  else await 页.keyboard.press('Enter')
  await 睡(1200)
  // 点了之后字还在框里 = 那一下没落到按钮上。允许**再点一次**（框里还有字说明没发出去，
  // 不会重复发），第二次走 CDP 的原始鼠标事件，绕过 puppeteer 的合成点击。
  const 还在 = await 页.evaluate(() => {
    const e = document.querySelector('[data-弹用框="1"]')
    return String(e ? (e.value !== undefined ? e.value : e.innerText || '') : '').trim().length > 0
  })
  if (还在 && 钮) {
    if (!发会话) 发会话 = await 页.createCDPSession()
    await 发会话.send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: 钮.x, y: 钮.y })
    await 发会话.send('Input.dispatchMouseEvent', { type: 'mousePressed', x: 钮.x, y: 钮.y, button: 'left', clickCount: 1 })
    await 睡(60)
    await 发会话.send('Input.dispatchMouseEvent', { type: 'mouseReleased', x: 钮.x, y: 钮.y, button: 'left', clickCount: 1 })
  }

  // 回读：输入框空 + 弹幕层里能读到这句
  const 要 = String(话).replace(/\s+/g, ' ').trim()
  let 读到 = false
  for (let i = 0; i < 10 && !读到; i++) {
    await 睡(1000)
    // 弹幕是**飘过去的文字节点**，挂在播放器自己那一层（class 名各家版本不一样，
    // 所以不认容器、认「页面上有没有一个叶子节点的文字正好是这句」）。
    // 输入框自己也可能是这么一个节点 —— 所以排除掉框里的那个。
    读到 = await 页.evaluate((t) => {
      const 框 = document.querySelector('[data-弹用框="1"]')
      return [...document.querySelectorAll('*')].some((e) => {
        if (e.childElementCount) return false
        if (框 && (e === 框 || 框.contains(e))) return false
        return String(e.textContent || '').replace(/\s+/g, ' ').trim() === t
      })
    }, 要)
  }
  const 空 = await 页.evaluate(() => {
    const e = document.querySelector('[data-弹用框="1"]')
    const v = e ? String(e.value !== undefined ? e.value : e.innerText || '') : ''
    return v.replace(/[\u200b\s]/g, '').length
  })
  const 成 = 读到
  const 验 = 成 ? { 要: false } : await 要人验证(页)
  return {
    ok: 成, 发出: 成, 回读: 读到, 输入框剩余: 空, 要人验证: 验.要,
    说明: 成 ? '弹幕层/评论里回读到了这句'
      : 验.要
        ? '抖音要二次验证（' + (验.片段 || '短信/扫码') + '）—— 弹幕没发出去'
        : (空 === 0 ? '输入框已清空，但弹幕层没回读到（弹幕是飘过去的，可能已经飞走了）——结果不明'
          : '字还在框里，没发出去'),
  }
}

/* ------------------------------------------------------------------ 互动：赞 / 收藏 / 关注 */

/**
 * 抖音这几个按钮都自带**状态属性**，不用靠数数字判断（数会四舍五入成「1.5万」，看不出来）：
 *   · 点赞 `[data-e2e="video-player-digg"]` + `data-e2e-state`
 *     `video-player-no-digged` ⇄ `video-player-is-digged`
 *   · 收藏 `[data-e2e="video-player-collect"]` + `data-e2e-state`
 *     `video-player-no-collect` ⇄ `video-player-is-collect`
 * 关注没有 e2e，只能看按钮上的字：`关注` ⇄ `已关注` / `互相关注`。
 *
 * ⚠️ 作品详情页（`/video/<id>`）右边是「推荐视频」，那两个按钮在那儿是**0 宽**（挂着但没画出来），
 * 点它等于点了个寂寞。能点的是 `?modal_id=<id>` 那个版式（会跳到 /jingxuan?modal_id=…，
 * 但它确实是**目标作品 + 右边一竖条互动按钮**），或者推荐流当前这条。
 */
async function 打开可互动(页, 作品id) {
  if (/^\d{10,30}$/.test(String(作品id || ''))) {
    await 页.goto('https://www.douyin.com/?modal_id=' + 作品id, { waitUntil: 'domcontentloaded', timeout: 60000 })
  } else {
    await 页.goto(推荐页, { waitUntil: 'domcontentloaded', timeout: 60000 })
  }
  await 等就绪(页, 20)
  await 睡(3000)
  // 到底停在哪个作品上：只认 data-e2e-vid（modal 那个版式也给）
  const 卡 = await 页.evaluate(() => {
    const c = document.querySelector('[data-e2e="feed-active-video"]')
    return c ? String(c.getAttribute('data-e2e-vid') || '') : ''
  })
  return { 作品id: 卡, 和预期一致: !作品id || 卡 === String(作品id) }
}

/** 读赞/藏这两个按钮现在的状态（取可见的那个）。 */
async function 读互动态(页) {
  return 页.evaluate(() => {
    const 挑 = (e2e) => {
      const 们 = [...document.querySelectorAll(`[data-e2e="${e2e}"]`)]
      const 见 = 们.find((e) => { const r = e.getBoundingClientRect(); return r.width > 4 && r.height > 4 })
      return 见 ? { 态: 见.getAttribute('data-e2e-state') || '', 文字: String(见.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 12) } : null
    }
    return { 赞: 挑('video-player-digg'), 藏: 挑('video-player-collect') }
  })
}

/**
 * 点一下赞 / 收藏，然后用**接口回执**判断成没成。
 *
 * 为什么不能只看按钮上那个 `data-e2e-state`：这个版式的初值不一定对，
 * 而两件事的「真相」来源还不一样（2026-11-26 真号实测）：
 *
 *   · 点赞 `POST /aweme/v1/web/commit/item/digg/`  体 `type=1` 赞 / `type=0` 取消
 *     回执 `{"status_code":0,"is_digg":1}` ← 这是**结果状态**，认它。
 *     ⚠️ 但网页端这个按钮**只会发 type=1**（连点三次都是 1，即便按钮已经显示已赞）——
 *     所以**「取消赞」在网页端点不出来**。这一点如实报，不假装。
 *   · 收藏 `POST /aweme/v1/web/aweme/collect/`  体 `action=1` 藏 / `action=0` 取消
 *     回执只有 status_code，所以认**我们发出去的那个 action** + `data-e2e-state`
 *     （实测这个是可以开关的：`no-collect` ⇄ `is-collected`）。
 *
 * 还有个小坑：**第一次点击经常只是「聚焦」，不发请求**（点赞收藏都这样）——
 * 所以「等回执」等不到时要再点一次，不能当失败。
 */
async function 点互动(页, 哪个, 想开) {
  const 是赞 = 哪个 === '赞'
  const 按钮 = 是赞 ? 'video-player-digg' : 'video-player-collect'
  const 接口 = 是赞 ? '/commit/item/digg/' : '/aweme/collect/'
  const 想 = 想开 ? 1 : 0
  const 记 = { 请求体: '', 回执: null }
  const 看请求 = (req) => { if (req.url().includes(接口)) { 记.请求体 = req.postData() || ''; 记.回执 = null } }
  const 看回执 = async (res) => { if (res.url().includes(接口)) { try { 记.回执 = await res.json() } catch { 记.回执 = { 解析失败: true } } } }
  页.on('request', 看请求)
  页.on('response', 看回执)

  let 结果 = { ok: false, 说明: '没点到' }
  try {
    for (let 次 = 1; 次 <= 3; 次++) {
      const 位 = await 页.evaluate((选) => {
        const 见 = [...document.querySelectorAll(`[data-e2e="${选}"]`)]
          .find((e) => { const r = e.getBoundingClientRect(); return r.width > 4 && r.height > 4 })
        if (!见) return null
        const r = 见.getBoundingClientRect()
        return { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2), 态: 见.getAttribute('data-e2e-state') || '' }
      }, 按钮)
      if (!位) {
        结果 = { ok: false, 说明: '这个页面上没有可点的「' + 哪个 + '」按钮（作品详情页那边是 0 宽，要用 modal 或推荐流）' }
        break
      }
      记.请求体 = ''; 记.回执 = null
      await 拟人点击(页, 位.x, 位.y)
      for (let i = 0; i < 10 && !记.回执; i++) await 睡(700)

      if (!记.回执) {
        结果 = { ok: false, 第几次: 次, 说明: '第 ' + 次 + ' 次点击没发出请求（先点是聚焦），再点一次' }
        await 睡(600)
        continue
      }
      const 状态码 = 记账码(记.回执)
      if (状态码 !== 0) {
        结果 = { ok: false, 第几次: 次, 回执: 记.回执, 说明: '接口回了 status_code=' + 状态码 }
        break
      }
      const 发了 = 是赞 ? /(?:^|&)type=(\d)/.exec(记.请求体) : /(?:^|&)action=(\d)/.exec(记.请求体)
      const 发了值 = 发了 ? Number(发了[1]) : null
      const 现在态 = await 页.evaluate((选) => {
        const 见 = [...document.querySelectorAll(`[data-e2e="${选}"]`)]
          .find((e) => { const r = e.getBoundingClientRect(); return r.width > 4 && r.height > 4 })
        return 见 ? (见.getAttribute('data-e2e-state') || '') : ''
      }, 按钮)

      let 成了 = 是赞 ? Number(记.回执.is_digg) === 想 : 发了值 === 想
      if (成了) {
        // 接口说成了，再去自己的列表里看一眼（落地校验）
        const 作品id = await 页.evaluate(() => {
          const c = document.querySelector('[data-e2e="feed-active-video"]')
          return c ? String(c.getAttribute('data-e2e-vid') || '') : ''
        })
        const 落地 = 作品id ? await 在列表里(页, 哪个, 作品id) : false
        if (!落地) {
          结果 = { ok: false, 第几次: 次, 发了: 发了值, 回执: 记.回执, 落地: false,
            说明: '接口回了' + (是赞 ? ' is_digg=' + 记.回执.is_digg : ' status_code=0') + '，但「'
              + (是赞 ? '喜欢' : '收藏') + '」列表里没有这条 —— 抖音收下请求但**没落地**（静默风控），不算成功' }
          break
        }
      }
      if (成了) {
        结果 = { ok: true, 第几次: 次, 发了: 发了值, 状态: 现在态, 回执: 记.回执,
          说明: (想 ? '已' : '已取消') + 哪个 + '（' + (是赞 ? '回执 is_digg=' + 记.回执.is_digg : '这次发的 action=' + 发了值 + '，status_code=0') + '）' }
        break
      }
      结果 = {
        ok: false, 第几次: 次, 发了: 发了值, 状态: 现在态, 回执: 记.回执,
        说明: 是赞 && 想 === 0 && 发了值 === 1
          ? '网页端**取消不了赞**：这个按钮只会发 type=1（连点也不切）。要去手机端或「喜欢」列表里取消。'
          : '这次发的是 ' + (发了值 === null ? '未知动作' : 发了值) + '，不是想要的那个，再点一次',
      }
      if (是赞 && 想 === 0 && 发了值 === 1) break          // 取消赞这条路网页端就是断的，别白点
      await 睡(1000)
    }
  } finally {
    页.off('request', 看请求)
    页.off('response', 看回执)
  }
  return 结果
}

/** 回执里的状态码：digg 和 collect 都是 status_code，兜底看 statusCode。 */
function 记账码(回) {
  const v = 回.status_code !== undefined ? 回.status_code : 回.statusCode
  return v === undefined ? -1 : Number(v)
}

/** 页面里发请求要带的那串公共参数。少一格（尤其 `device_platform` / `aid`）
 *  `/user/profile/self/` 就一律回 `status_code=8` —— 看着像"没登录"。
 * 2026-11-26 就是被它骗过一次：把「号没登录」判断成了「点赞被风控」。 */
const COMMON = 'device_platform=webapp&aid=6383&channel=channel_pc_web&pc_client_type=1'
  + '&version_code=190500&version_name=19.5.0&cookie_enabled=true&screen_width=1920'
  + '&screen_height=1080&browser_language=zh-CN&browser_platform=Win32&browser_name=Chrome'
  + '&browser_version=130.0.0.0&engine_name=Blink&engine_version=130.0.0.0&os_name=Windows'
  + '&os_version=10&platform=PC'

/**
 * 落地校验：接口说成了不算成，**自己列表里查得到**才算。
 *
 * 为什么不信页面（2026-11-26 踩的坑）：原来 goto `/user/self?showTab=like` 再找链接，
 * 那个页面**大概率还停在首页推荐流**（tab 是 SPA 切的，直接带 query 进不去），
 * 于是「找不到目标」既可能是没落地、也可能只是页面没切过去 —— 两种结论完全相反。
 * 所以改成**直接打列表接口**（同一个浏览器上下文，cookie 自带，不用签名）：
 *   · 喜欢 `GET /aweme/v1/web/aweme/favorite/?...&sec_user_id=<自己>` → `aweme_list[]`
 *   · 收藏 `GET /aweme/v1/web/aweme/listcollection/`（POST，`count`/`cursor`）
 * 再加 `favoriting_count` 兜底：两个独立来源都说 0，才敢说没落地。
 * 点赞落地有秒级延迟，所以轮询几次，不是看一眼就判。
 */
async function 在列表里(页, 哪个, 作品id) {
  if (!作品id) return false
  const 拉一次 = () => 页.evaluate(async ({ q, id, 哪个 }) => {
    let 列表 = []
    let 计数 = null
    try {
      const 我 = await (await fetch('/aweme/v1/web/user/profile/self/?' + q, { credentials: 'include' })).json()
      计数 = 我 && 我.user ? 我.user.favoriting_count : null
      const sec = 我 && 我.user ? 我.user.sec_uid : ''
      if (!sec) return { 列表, 计数, 说明: '拿不到自己的 sec_uid（没登录？）' }
      if (哪个 === '赞') {
        const r = await fetch('/aweme/v1/web/aweme/favorite/?' + q + '&count=20&max_cursor=0'
          + '&sec_user_id=' + encodeURIComponent(sec), { credentials: 'include' })
        const j = await r.json()
        列表 = (j.aweme_list || []).map((x) => String(x.aweme_id || ''))
      } else {
        const r = await fetch('/aweme/v1/web/aweme/listcollection/?' + q, {
          method: 'POST', credentials: 'include',
          headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
          body: 'count=20&cursor=0',
        })
        const j = await r.json()
        列表 = (j.aweme_list || j.collect_list || []).map((x) => String(x.aweme_id || (x.aweme_info && x.aweme_info.aweme_id) || ''))
      }
    } catch (e) { return { 列表: [], 计数: null, 说明: String(e).slice(0, 120) } }
    return { 列表, 计数, 说明: '' }
  }, { q: COMMON, id: 作品id, 哪个 })

  for (let 次 = 0; 次 < 3; 次++) {
    const 回 = await 拉一次()
    if ((回.列表 || []).includes(String(作品id))) return true
    if (次 < 2) await 睡(4000)
  }
  return false
}

/**
 * 关注 / 取关。
 *
 * 只认**用户主页**那颗 `button.semi-button`：
 * 推荐流/作品页上那个字面写着「关注」的 128px 宽块其实是**左侧导航的「关注」Tab**
 * （class `tab-follow`）—— 点它只会切页面，一条关注请求都不会发（2026-11-26 实测踩过）。
 *
 * 判据：`POST /aweme/v1/web/commit/follow/user/` 回 `{"follow_status":1}`（1 关注 / 0 取关）。
 * 关注对象：给了 `--用户 <sec_uid>` 就用它；否则从 `--作品` 那条作品页里找出作者的 sec_uid。
 */
async function 点关注(页, 想关注) {
  const 记 = { 回执: null }
  const 看回执 = async (res) => {
    if (!res.url().includes('/commit/follow/user/')) return
    try { 记.回执 = await res.json() } catch { 记.回执 = { 解析失败: true } }
  }
  const 读按钮 = () => 页.evaluate(() => {
    const 钮 = [...document.querySelectorAll('button.semi-button')]
      .filter((e) => /^(关注|已关注|互相关注|回关)$/.test(String(e.textContent || '').trim()))
      .map((e) => { const r = e.getBoundingClientRect(); return { e, r } })
      .filter((x) => x.r.width > 30 && x.r.height > 12)
    if (!钮.length) return null
    const r = 钮[0].r
    return { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2), 文字: String(钮[0].e.textContent || '').trim() }
  })

  页.on('response', 看回执)
  try {
    /* 主页刚打开时按钮先渲染成「关注」，一会儿才按真实关注状态改成「已关注」——
       读早了就会把「已经关注着」当成「没关注」（2026-11-26 实测踩过：
       刚关注完立刻去取关，页面上读到的还是「关注」，于是「没动」，人还是被关注着）。
       所以等文字**连续两次一样**才算稳定。 */
    let 前 = await 读按钮()
    for (let i = 0; i < 12; i++) {
      await 睡(1000)
      const 再 = await 读按钮()
      if (再 && 前 && 再.文字 === 前.文字) { 前 = 再; break }
      前 = 再 || 前
    }
    if (!前) return { ok: false, 说明: '页面上没有「关注」按钮（不在用户主页 / 没登录 / 改版）' }
    const 已 = /^(已关注|互相关注|回关)$/.test(前.文字)
    if (已 === 想关注 && 已) return { ok: true, 之前: 前.文字, 说明: '本来就关注着，没动' }
    if (!想关注 && !已) return { ok: true, 之前: 前.文字, 说明: '本来就没关注，没动' }

    await 拟人点击(页, 前.x, 前.y)
    // 取关可能弹「不再关注？」确认框
    await 睡(1200)
    const 确认 = await 页.evaluate(() => {
      const 候 = [...document.querySelectorAll('button,div,span')]
        .filter((e) => /^(取消关注|不再关注|确定|确认)$/.test(String(e.textContent || '').trim()))
        .map((e) => ({ e, r: e.getBoundingClientRect() }))
        .filter((x) => x.r.width > 20 && x.r.width < 200 && x.r.height > 12)
      if (!候.length) return null
      const r = 候[0].r
      return { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) }
    })
    if (确认) { await 拟人点击(页, 确认.x, 确认.y); await 睡(1200) }

    for (let i = 0; i < 12 && !记.回执; i++) await 睡(700)
    const 后 = await 读按钮()
    const 后文字 = 后 ? 后.文字 : ''
    if (!记.回执) return { ok: false, 之前: 前.文字, 之后: 后文字, 说明: '点了但没有 follow 接口回执（可能被浮层挡住），没重试' }
    const 状态码 = 记账码(记.回执)
    let 成了 = 状态码 === 0 && Number(记.回执.follow_status) === (想关注 ? 1 : 0)
    let 落地 = null
    if (成了) {
      // 落地校验：刷新这一页再看按钮 —— 关注数/状态没变说明抖音没认
      await 页.reload({ waitUntil: 'domcontentloaded', timeout: 60000 })
      await 睡(10000)
      const 刷后 = await 读按钮()
      const 刷后文字 = 刷后 ? 刷后.文字 : ''
      落地 = /^(已关注|互相关注|回关)$/.test(刷后文字) === 想关注
      if (!落地) {
        return { ok: false, 之前: 前.文字, 之后: 后文字, 刷新后: 刷后文字, 回执: 记.回执, 落地: false,
          说明: '接口回了 follow_status=' + 记.回执.follow_status + '、按钮也变了，但**刷新后又回到「'
            + 刷后文字 + '」** —— 抖音收下请求但没落地（静默风控），不算成功' }
      }
    }
    return {
      ok: 成了, 之前: 前.文字, 之后: 后文字, 刷新后: undefined, 回执: 记.回执, 落地,
      说明: 成了
        ? (想关注 ? '关注上了（follow_status=1，按钮变成「' + 后文字 + '」）' : '取关好了（follow_status=0，按钮变回「' + 后文字 + '」）')
        : '接口回执不对（status_code=' + 状态码 + '，follow_status=' + (记.回执.follow_status) + '）',
    }
  } finally {
    页.off('response', 看回执)
  }
}

/** 从作品页里找出作者的 sec_uid（`a[href*="/user/MS4w…"]`，要排除 /user/self 那种）。 */
async function 找作者sec(页) {
  return 页.evaluate(() => {
    const 见 = [...document.querySelectorAll('a[href]')].map((a) => a.getAttribute('href') || '')
    for (const h of 见) {
      const m = /\/user\/(MS4w[A-Za-z0-9_-]{20,})/.exec(h)
      if (m) return m[1]
    }
    return ''
  })
}

/* ------------------------------------------------------------------ 直播间 */

async function 读直播(页) {
  return 页.evaluate(() => {
    const 列 = document.querySelector('.webcast-chatroom___list')
    const 行们 = 列 ? [...列.querySelectorAll('.webcast-chatroom___item')] : []
    const 输 = [...document.querySelectorAll('div.zone-container[contenteditable="true"], [contenteditable="true"]')]
      .filter((e) => { const r = e.getBoundingClientRect(); return r.width > 60 })
      .map((e) => { const r = e.getBoundingClientRect(); return { e, r } })[0]
    return {
      地址: location.href,
      标题: document.title.slice(0, 60),
      房主: String((document.querySelector('[data-e2e="live-room-nickname"]') || {}).innerText || '').trim(),
      在线: String((document.querySelector('[data-e2e="rooom-info-bar-anchor"]') || {}).innerText || '').replace(/\s+/g, ' ').slice(0, 40),
      聊天行数: 行们.length,
      头几行: 行们.slice(-5).map((e) => String(e.innerText || '').replace(/\s+/g, ' ').trim()).filter(Boolean),
      有输入框: !!输,
      输入框位: 输 ? { x: Math.round(输.r.x + 输.r.width / 2), y: Math.round(输.r.y + 输.r.height / 2) } : null,
    }
  })
}

async function 发直播弹幕(页, 话) {
  // 直播间是慢的：页面一进来、播放器一报就绪，但右侧聊天区和输入框要十几秒才画出来
  // （2026-11-26 实测：等 4 秒没有输入框，等 18 秒就有）。所以这里按「等输入框出现」来等，
  // 不按「页面加载完」来等。
  let 状 = await 读直播(页)
  for (let i = 0; i < 30 && !状.有输入框; i++) {
    await 睡(1000)
    状 = await 读直播(页)
  }
  if (!状.有输入框) return { ok: false, 说明: '直播间没有弹幕输入框（没登录/未开播/改版）' }
  await 拟人点击(页, 状.输入框位.x, 状.输入框位.y)
  await 睡(400)
  if (!发会话) 发会话 = await 页.createCDPSession()
  await 发会话.send('Input.insertText', { text: String(话).replace(/\n/g, ' ') })
  await 睡(600)
  const 进了 = await 页.evaluate(() => {
    const e = [...document.querySelectorAll('[contenteditable="true"]')].filter((x) => x.getBoundingClientRect().width > 60)[0]
    return e ? String(e.innerText || '') : ''
  })
  if (!String(进了).trim()) return { ok: false, 发出: false, 说明: '字没进直播间弹幕框（可能被风控/要绑手机）' }

  await 页.keyboard.press('Enter')
  // 回读：聊天列表里出现「昵称：这句话」（抖音直播聊天是「昵称：内容」格式）
  const 要 = String(话).replace(/\s+/g, ' ').trim()
  let 读到 = false
  let 尾几行 = []
  for (let i = 0; i < 12 && !读到; i++) {
    await 睡(1000)
    const 后 = await 读直播(页)
    尾几行 = 后.头几行
    读到 = 尾几行.some((行) => 行.includes(要))
  }
  const 验 = 读到 ? { 要: false } : await 要人验证(页)
  return {
    ok: 读到, 发出: 读到, 回读: 读到, 要人验证: 验.要, 聊天尾几行: 尾几行,
    说明: 读到 ? '聊天列表里回读到了这条'
      : 验.要
        ? '抖音要二次验证（' + (验.片段 || '短信/扫码') + '）—— 弹幕没发出去'
        : '聊天列表没回读到 —— 弹幕刷得快或要审核，结果不明（没有重发）',
  }
}

async function 读直播间列表(页) {
  return 页.evaluate(() => {
    const 见 = [...document.querySelectorAll('a[href*="live.douyin.com/"]')]
    const 出 = []
    for (const a of 见) {
      const 路 = String(a.getAttribute('href') || '')
      const m = /live\.douyin\.com\/(\d{4,30})/.exec(路)
      if (!m) continue
      const 文 = String(a.innerText || '').replace(/\s+/g, ' ').trim()
      if (出.some((x) => x.房间 === m[1])) continue
      出.push({ 房间: m[1], 卡片文字: 文.slice(0, 80) })
    }
    return 出
  })
}

/* ------------------------------------------------------------------ 干活 */

try {
  let 页
  if (模式 === '直播间们') {
    页 = await 起浏览器('https://live.douyin.com/')
    await 睡(6000)
    const 房们 = await 读直播间列表(页)
    if (截图) { try { await 页.screenshot({ path: 截图 }) } catch { /* 排查用 */ } }
    await 收尾()
    说({ ok: 房们.length > 0, 模式, 浏览器: 用哪个浏览器, 个数: 房们.length, 房间们: 房们.slice(0, 30),
      说明: 房们.length ? '' : '直播首页没列出房间（可能没登录/改版）' })
    process.exit()
  }

  if (模式 === '直播弹幕') {
    页 = await 起浏览器('https://live.douyin.com/' + 房间)
    await 睡(4000)
    const 前 = await 读直播(页)
    const 答 = await 发直播弹幕(页, 文字)
    if (截图) { try { await 页.screenshot({ path: 截图 }) } catch { /* */ } }
    await 收尾()
    说({ ...答, 模式, 浏览器: 用哪个浏览器, 房间, 房主: 前.房主, 文字 })
    process.exit()
  }

  页 = await 起浏览器(推荐页)
  const 就绪 = await 等就绪(页, 25)
  await 睡(2500)
  if (!就绪) {
    await 收尾()
    说({ ok: false, 说明: '推荐流没起来（没登录？被风控？页面改版？）—— 先跑一次 扫码登录.py 看看', 浏览器: 用哪个浏览器 })
    process.exit()
  }

  // ---------------------------------------------------------------- 抽帧（看懂视频）
  // 参考 LockyBee/dsh-douyin-agent 的做法：**采样真实画面**交给模型，不下载视频。
  // 我们这边 `--看` 只能读到文案/作者/评论数，等于没看过 —— 这一支补上画面。
  if (模式 === '抽帧') {
    const 帧们 = []
    const 出 = { ok: false, 作品id: 作品指定, 帧们 }
    try {
      if (!/^\d{10,30}$/.test(作品指定)) {
        出.说明 = '缺 --作品（作品 id，一串数字）'
      } else {
        await 页.goto('https://www.douyin.com/?modal_id=' + 作品指定,
          { waitUntil: 'domcontentloaded', timeout: 60000 })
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
            文案: 数('[data-e2e="video-desc"]').slice(0, 300) }
        })
        if (!基本) throw new Error('页面上没有可截的视频元素（图文/直播/广告位？）')
        出.作者 = 基本.作者
        出.文案 = 基本.文案
        出.时长 = Math.round(基本.时长)
        if (!(基本.时长 >= 1)) throw new Error('读不到视频时长（' + 基本.时长 + '）')
        // 裁掉右侧按钮列和底部文案条，只留画面
        const 边 = { x: 基本.x, y: 基本.y,
          width: Math.max(80, 基本.宽 - 90), height: Math.max(80, 基本.高 - 110) }
        出.裁剪 = 边
        for (let i = 0; i < 帧张数; i++) {
          const 秒 = Math.round(基本.时长 * (0.08 + 0.84 * (i / Math.max(1, 帧张数 - 1))) * 10) / 10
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
              setTimeout(收, 2500)                 // 有的流 seek 很慢，别死等
            })
            await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)))
          }, 秒)
          await 睡(350)
          const 路 = 帧目录 + '/抖音帧_' + 作品指定 + '_' + (i + 1) + '.jpg'
          await 页.screenshot({ path: 路, type: 'jpeg', quality: 帧质量, clip: 边 })
          帧们.push({ 路, 秒, 宽: 边.width, 高: 边.height })
        }
        出.ok = 帧们.length > 0
        出.说明 = '抽了 ' + 帧们.length + ' 帧'
      }
    } catch (e) {
      出.说明 = String(e && e.message || e).slice(0, 200)
    }
    if (截图) { try { await 页.screenshot({ path: 截图 }) } catch { /* */ } }
    await 收尾()
    说({ ...出, 模式, 浏览器: 用哪个浏览器 })
    process.exit()
  }

  if (模式 === '看') {
    const 作品 = await 读推荐流(页)
    if (截图) { try { await 页.screenshot({ path: 截图 }) } catch { /* */ } }
    await 收尾()
    说({ ok: !!作品.作品id, 模式, 浏览器: 用哪个浏览器, 作品,
      说明: 作品.作品id ? '' : '读不到当前作品 id（可能在直播预告/广告位上）' })
    process.exit()
  }

  if (模式 === '下一条' || 模式 === '自动刷') {
    const 走 = []
    let 当前 = await 读推荐流(页)
    走.push({ ...当前, 停留秒: 0 })
    // 「条数」数是**看到几条**，所以翻的次数比它少一次
    const 总 = 模式 === '自动刷' ? Math.max(0, 条数 - 1) : 次
    for (let i = 0; i < 总; i++) {
      // 自动刷：先停一会儿（随机，别做成匀速机器人），再翻
      if (模式 === '自动刷') {
        const 停 = 最短秒 + Math.random() * Math.max(0, 最长秒 - 最短秒)
        await 睡(Math.round(停 * 1000))
        走[走.length - 1].停留秒 = Number(停.toFixed(1))
        // sv-SE 的格式正好是「2026-11-26 09:10:29」，本地时区，不用再转
        走[走.length - 1].看完时刻 = new Date().toLocaleString('sv-SE')
      }
      const 翻 = await 切下一条(页)
      if (!翻.翻了) {
        if (截图) { try { await 页.screenshot({ path: 截图 }) } catch { /* */ } }
        await 收尾()
        说({ ok: 模式 === '自动刷' ? 走.length > 1 : false, 模式, 浏览器: 用哪个浏览器,
          翻了: 走.length - 1, 看到的: 走,
          说明: '第 ' + (i + 1) + ' 次没翻过去（滚轮和 ↓ 都试了）—— 可能到底了/被浮层挡住' })
        process.exit()
      }
      走.push({ ...翻.后, 停留秒: 0 })
      当前 = 翻.后
      await 睡(1200)
    }
    // 最后一条也要停够时间再记 —— 不然「刷了 N 条」里最后一条的停留秒永远是 0
    if (模式 === '自动刷' && 走.length) {
      const 停 = 最短秒 + Math.random() * Math.max(0, 最长秒 - 最短秒)
      await 睡(Math.round(停 * 1000))
      走[走.length - 1].停留秒 = Number(停.toFixed(1))
      // sv-SE 的格式正好是「2026-11-26 09:10:29」，本地时区，不用再转
        走[走.length - 1].看完时刻 = new Date().toLocaleString('sv-SE')
    }
    if (截图) { try { await 页.screenshot({ path: 截图 }) } catch { /* */ } }
    await 收尾()
    说({ ok: true, 模式, 浏览器: 用哪个浏览器, 翻了: 走.length - 1, 看到的: 走 })
    process.exit()
  }

  // ---------------------------------------------------------------- 赞 / 藏 / 关注
  if (['点赞', '取消赞', '收藏', '取消收藏'].includes(模式)) {
    const 落 = await 打开可互动(页, 作品指定)
    if (作品指定 && !落.和预期一致) {
      await 收尾()
      说({ ok: false, 模式, 浏览器: 用哪个浏览器, 说明: '打开的不是指定作品（当前 ' + (落.作品id || '空') + '）',
        想要: 作品指定 })
      process.exit()
    }
    const 答 = await 点互动(页, 模式.endsWith('赞') ? '赞' : '藏', !模式.startsWith('取消'))
    const 态 = await 读互动态(页)
    if (截图) { try { await 页.screenshot({ path: 截图 }) } catch { /* */ } }
    await 收尾()
    说({ ...答, 模式, 浏览器: 用哪个浏览器, 作品id: 落.作品id, 现在: 态 })
    process.exit()
  }

  if (模式 === '关注' || 模式 === '取关') {
    // 关注只走「用户主页」：推荐流上那个写着「关注」的大块是左侧导航 Tab，点它没用。
    let sec = 用户指定
    let 落 = { 作品id: '' }
    if (!sec) {
      if (/^\d{10,30}$/.test(String(作品指定 || ''))) {
        await 页.goto('https://www.douyin.com/video/' + 作品指定, { waitUntil: 'domcontentloaded', timeout: 60000 })
      } else {
        落 = await 打开可互动(页, '')
      }
      await 睡(4000)
      sec = await 找作者sec(页)
      if (!sec) {
        await 收尾()
        说({ ok: false, 模式, 说明: '找不到这条作品的作者 sec_uid —— 用 --用户 <sec_uid> 直接指定' })
        process.exit()
      }
    }
    await 页.goto('https://www.douyin.com/user/' + sec, { waitUntil: 'domcontentloaded', timeout: 60000 })
    await 睡(6000)
    const 答 = await 点关注(页, 模式 === '关注')
    if (截图) { try { await 页.screenshot({ path: 截图 }) } catch { /* */ } }
    await 收尾()
    说({ ...答, 模式, 浏览器: 用哪个浏览器, 作品id: 落.作品id || '', sec_uid: sec })
    process.exit()
  }

  // 评论 / 弹幕都要先落到「作品页」—— 只有那一页评论列表和弹幕框同时齐整
  let 作品 = await 读推荐流(页)
  let 目标id = 作品指定 || 作品.作品id
  if (!/^\d{10,30}$/.test(目标id)) {
    await 收尾()
    说({ ok: false, 说明: '拿不到作品 id（推荐流上可能停在直播预告/广告位），也没给 --作品', 当前: 作品 })
    process.exit()
  }
  await 页.goto('https://www.douyin.com/video/' + 目标id, { waitUntil: 'domcontentloaded', timeout: 60000 })
  await 等就绪(页, 20)
  await 睡(3500)

  if (模式 === '评论们') {
    // 读评论列表：给机器人当「这条视频大家在说什么」的上下文。
    // 抖音按热度排，首屏 5 条，滚几次能再多拿一些 —— 默认拿两屏就够，不贪。
    for (let i = 0; i < 6; i++) {
      const 条 = await 页.evaluate(() => document.querySelectorAll('[data-e2e="comment-item"]').length)
      if (条 >= 3) break
      await 睡(1000)
    }
    const 前 = await 读评论(页, 30)
    if (前.length < 12) {
      const 区 = await 页.evaluate(() => {
        const 列 = document.querySelector('[data-e2e="comment-list"]')
        const r = 列 ? 列.getBoundingClientRect() : null
        if (!r) return null
        return { x: Math.round(r.x + Math.min(200, r.width / 2)), y: Math.round(Math.min(innerHeight - 60, Math.max(60, r.y + 40))) }
      })
      if (区) {
        for (let i = 0; i < 2; i++) { await 页.mouse.move(区.x, 区.y); await 页.mouse.wheel({ deltaY: 900 }); await 睡(1500) }
      }
    }
    const 列表 = await 读评论(页, 30)
    if (截图) { try { await 页.screenshot({ path: 截图 }) } catch { /* */ } }
    await 收尾()
    说({ ok: 列表.length > 0, 模式, 浏览器: 用哪个浏览器, 作品id: 目标id,
      条数: 列表.length, 评论们: 列表,
      说明: 列表.length ? '抖音按热度排，只给这一屏能读到的' : '评论列表没读到（没登录/关评论/改版）' })
    process.exit()
  }

  if (模式 === '删评论') {
    const 答 = await 删评论(页, 文字)
    if (截图) { try { await 页.screenshot({ path: 截图 }) } catch { /* */ } }
    await 收尾()
    说({ ...答, 模式, 浏览器: 用哪个浏览器, 作品id: 目标id, 文字 })
    process.exit()
  }

  if (模式 === '评论') {
    const 答 = await 发评论(页, 文字)
    if (截图) { try { await 页.screenshot({ path: 截图 }) } catch { /* */ } }
    await 收尾()
    说({ ...答, 模式, 浏览器: 用哪个浏览器, 作品id: 目标id, 作品: { 作者: 作品.作者, 文案: 作品.文案 }, 文字 })
    process.exit()
  }

  // 弹幕
  const 答 = await 发视频弹幕(页, 文字)
  if (截图) { try { await 页.screenshot({ path: 截图 }) } catch { /* */ } }
  await 收尾()
  说({ ...答, 模式, 浏览器: 用哪个浏览器, 作品id: 目标id, 作品: { 作者: 作品.作者, 文案: 作品.文案 }, 文字 })
} catch (e) {
  await 收尾()
  说({ ok: false, 说明: '桥出错：' + String(e && e.message || e).slice(0, 300) })
}
