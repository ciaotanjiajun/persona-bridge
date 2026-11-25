#!/usr/bin/env node
/**
 * 扫码登录.mjs —— 抖音登录那一步（整个抖音连接里**唯一**会开浏览器的地方）
 *
 * 为什么要开浏览器，而不是让人往 yaml 里抄一串 cookie
 * ---------------------------------------------------------------------------
 * 这是参考两个同类项目之后定下来的，不是偷懒：
 *   · dsh-douyin-scroll `tools/qr-login.mjs`：起一个**固定 profile 的有头 Chrome**，
 *     把二维码截成 PNG 给人看，人扫完再从 CDP 把 cookie 读出来存成 txt。
 *     它自己写着「profile 固定 ⇒ 设备指纹稳定 ⇒ 少一道风控」。
 *   · dsh-douyin-agent `docs/details.md:46`：专用持久资料在
 *     `.dsh/douyin-browser/cli-profile`，CDP 只听 127.0.0.1:9227，
 *     「遇登录或验证码，在可见专用窗口手动完成」，而且「登录、验证码…不能靠删登录目录解决」。
 *
 * 两个项目同一套做法，说明这不是风格问题：**抖音的登录态是一个长期活着的浏览器资料目录**，
 * 里面那串 cookie 只是它吐出来的东西。人抄一串 sessionid 贴进 yaml 的模型在抖音这边不成立
 * —— 抖音一个会话要用到 sessionid / ttwid / msToken / passport_csrf_token 好几格，
 * 登录还要过滑块，抄一次掉一半，掉哪一格都不报错、只表现为「拉不到会话」。
 *
 * 所以：
 *   登录态正本 = `<账号目录>/浏览器资料/`（固定路径，反复登录复用）
 *   导出的 cookie = 给协议端轮询用的一次快照，随时能用 `--读` 从 profile 里再抓一份
 *
 * 用法（一般由 扫码登录.py 调，不直接手敲）
 *   node 扫码登录.mjs --profile <dir> --截图 <png> [--等 <秒>] [--只读]
 *
 * 输出：一行 JSON 到 stdout
 *   { ok, 已登录, 昵称?, cookie:{…}, 截图?, 说明 }
 * 退出码：0 = 拿到登录态；1 = 没拿到（超时 / 卡验证 / 窗口被关）
 *
 * 🔴 不碰任何写操作：只读页面、只读 cookie、只截图。
 */

import { createRequire } from 'node:module'

const argv = process.argv.slice(2)
const 取 = (k, d = '') => {
  const i = argv.indexOf(k)
  return i >= 0 && i + 1 < argv.length ? argv[i + 1] : d
}
const 有 = (k) => argv.includes(k)

const 资料目录 = 取('--profile')
const 截图路径 = 取('--截图')
const 等秒 = Math.max(0, Number(取('--等', '0')) || 0)
const 只读 = 有('--只读')

const 说 = (o) => {
  console.log(JSON.stringify(o, null, 1))
  process.exitCode = o.ok ? 0 : 1
}

if (!资料目录) {
  说({ ok: false, 说明: '缺 --profile（浏览器资料目录）' })
  process.exit()
}

/** puppeteer 从哪儿来：环境变量 → 项目旁边 → 布局自检那份（本机就这一份装好了）。 */
function 找puppeteer() {
  const 候选 = [
    process.env.DOUYIN_PUPPETEER,
    new URL('../node_modules/puppeteer/lib/esm/puppeteer/puppeteer.js', import.meta.url).pathname,
    process.env.HOME + '/.local/share/布局自检/node_modules/puppeteer',
  ].filter(Boolean)
  for (const c of 候选) {
    try {
      return createRequire(import.meta.url)(c)
    } catch { /* 下一个 */ }
  }
  return null
}

const puppeteer = 找puppeteer()
if (!puppeteer) {
  说({ ok: false, 说明: '找不到 puppeteer —— 设 DOUYIN_PUPPETEER 指到它的目录' })
  process.exit()
}

/** 登录态要看的那几格。别的（msToken 之类）会滚，但缺了容易掉风控，所以一起带出去。 */
const 要的键 = ['sessionid', 'sessionid_ss', 'sid_guard', 'ttwid', 'msToken',
  'passport_csrf_token', 'passport_csrf_token_default', 'odin_tt', 'uid_tt', 'sid_tt']

let 浏览器 = null
const 收尾 = async () => {
  try { if (浏览器) await 浏览器.close() } catch { /* 关不掉就算了 */ }
}

async function 读cookie() {
  const 页们 = await 浏览器.pages()
  const 域 = 页们.length ? 页们[0] : null
  const 全部 = 域 ? await 域.cookies() : await 浏览器.cookies?.() || []
  const 出 = {}
  for (const c of 全部) {
    if (/douyin\.com$/.test(String(c.domain || '').replace(/^\./, '')) && 要的键.includes(c.name)) {
      出[c.name] = c.value
    }
  }
  return 出
}

try {
  浏览器 = await puppeteer.launch({
    // 扫码那一次必须能看见（人要扫、要过滑块）；`--只读` 只是从 profile 里捞一份
    // 现有 cookie，不给窗口添乱，走无头。
    headless: 只读 ? 'new' : false,
    defaultViewport: null,
    userDataDir: 资料目录,                  // 固定 profile = 设备指纹稳定
    args: ['--start-maximized', '--no-first-run', '--no-default-browser-check',
      '--disable-blink-features=AutomationControlled'],
  })
  const 页 = (await 浏览器.pages())[0] || await 浏览器.newPage()
  await 页.setUserAgent?.('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 ' +
    '(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36')

  let cookie = await 读cookie()
  if (!cookie.sessionid) {
    // 只读模式：只从 profile 里捞现有登录态，不开页面、不等人
    if (只读) {
      await 收尾()
      说({ ok: false, 已登录: false, cookie, 说明: 'profile 里没有 sessionid（这个资料目录还没登录过）' })
      process.exit()
    }
    await 页.goto('https://www.douyin.com/', { waitUntil: 'domcontentloaded', timeout: 60000 })
    await new Promise((r) => setTimeout(r, 2500))
    // 登录弹层不一定自己弹出来（实测：全新 profile 打开是信息流，看不到二维码）。
    // 所以点一下那颗「登录」。**只点一次、按文字找、点不到就算了** ——
    // 不去猜按钮的 class 或位置：页面改版比按钮名快，猜错了反而把人带沟里。
    const 已开弹层 = await 页.evaluate(() => (document.body.innerText || '').includes('扫码登录'))
    if (!已开弹层) {
      const 点到了 = await 页.evaluate(() => {
        const 字 = (el) => (el.innerText || el.textContent || '').trim()
        const 可见 = (el) => el && el.offsetParent !== null
        const 候选 = [...document.querySelectorAll('button, [role="button"], a, div, span')]
          .filter((el) => 可见(el) && 字(el) === '登录')
        // 文字完全等于「登录」的元素里挑**面积最小**的那个：整块 header 也含这两个字
        候选.sort((a, b) => {
          const ra = a.getBoundingClientRect(), rb = b.getBoundingClientRect()
          return ra.width * ra.height - rb.width * rb.height
        })
        if (!候选.length) return false
        候选[0].click()
        return true
      })
      await new Promise((r) => setTimeout(r, 2000))
      if (!点到了) console.error('[登录] 页面上没找到「登录」那颗按钮（页面可能改版了，人自己点一下）')
    }
    if (截图路径) {
      await 页.bringToFront?.()
      await 页.screenshot({ path: 截图路径 })
    }
    // 等 sessionid 出现。不自己去点「登录」按钮 —— 页面改版比按钮名快得多，
    // 而且有的号还要过滑块，人手点一下比脚本模拟点十下稳。
    const 截止 = Date.now() + 等秒 * 1000
    while (Date.now() < 截止 && !cookie.sessionid) {
      await new Promise((r) => setTimeout(r, 2000))
      cookie = await 读cookie()
    }
  }

  if (cookie.sessionid) {
    let 昵称 = ''
    try {
      const 回 = await 页.evaluate(async () => {
        const r = await fetch('/aweme/v1/web/user/profile/self/?device_platform=webapp&aid=6383',
          { credentials: 'include' })
        return await r.json()
      })
      昵称 = String(回?.user?.nickname || '')
    } catch { /* 只为了多带一个昵称，拿不到不影响登录 */ }
    await 收尾()
    说({ ok: true, 已登录: true, 昵称, cookie, 截图: 截图路径 || '',
      说明: '拿到登录态（sessionid 在）' })
  } else {
    await 收尾()
    说({ ok: false, 已登录: false, cookie, 截图: 截图路径 || '',
      说明: 等秒 ? `等了 ${等秒} 秒还没扫上（或卡在验证码）` : '没扫（没给 --等 秒数）' })
  }
} catch (e) {
  await 收尾()
  说({ ok: false, 已登录: false, 说明: '浏览器没起来：' + String(e && e.message || e).slice(0, 200) })
}
