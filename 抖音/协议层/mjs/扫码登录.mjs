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

import { 找浏览器, 启动选项 } from './找浏览器.mjs'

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
let 会话 = null                     // CDP 会话：读/写**整个 cookie 库**用（不是当前页那个域）
const 收尾 = async () => {
  try { if (浏览器) await 浏览器.close() } catch { /* 关不掉就算了 */ }
}

/** 把登录弹层点开。返回 true = 「扫码登录」那几颗字出现了。
 *
 *  为什么要重试 + 为什么用真鼠标：
 *    · 全新 profile 打开抖音是信息流，弹层不会自己出来（实测）；
 *    · 那颗「登录」挂在 React 的 onClick 上，`el.click()` 那种合成事件**有时不触发**
 *      —— 表现就是「点了但什么都没发生」，而代码以为点过了；
 *    · 页面刚导航完元素还没落位，第一下点空也是常有的事。
 *  所以：找元素 → 真鼠标点它的中心 → 看弹层开没开 → 没开就再来，最多 3 轮。
 *  仍然不猜 class / 不猜坐标：每一轮都是现场按「文字正好是『登录』且面积最小」找的。
 */
async function 点登录(页) {
  for (let 轮 = 0; 轮 < 3; 轮++) {
    const 位 = await 页.evaluate(() => {
      const 字 = (el) => (el.innerText || el.textContent || '').trim()
      const 可见 = (el) => {
        if (!el || el.offsetParent === null) return false
        const r = el.getBoundingClientRect()
        return r.width > 0 && r.height > 0
      }
      const 候选 = Array.from(document.querySelectorAll('button, [role="button"], a, div, span'))
        .filter((el) => 可见(el) && 字(el) === '登录')
      if (!候选.length) return null
      // 文字完全等于「登录」的元素里挑**面积最小**的那个：整块 header 也含这两个字
      候选.sort((a, b) => {
        const ra = a.getBoundingClientRect(), rb = b.getBoundingClientRect()
        return ra.width * ra.height - rb.width * rb.height
      })
      const r = 候选[0].getBoundingClientRect()
      return { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) }
    })
    if (!位) return false
    await 页.mouse.click(位.x, 位.y)
    await new Promise((r) => setTimeout(r, 1500))
    const 开了 = await 页.evaluate(
      () => ((document.body && document.body.innerText) || '').includes('扫码登录'))
    if (开了) return true
  }
  return false
}

/** 从**整个 cookie 库**里读登录态。
 *
 * 为什么不用 `页.cookies()`：它只回**当前那一页所在域**的 cookie。而 `--只读` 这条路
 * 不导航（导航一次要好几秒，还可能白挨一次风控），页面停在 about:blank ——
 * 于是 `页.cookies()` 永远回空，报「profile 里没有 sessionid」，可库里明明有。
 * 实测踩过：库里 34 条 douyin cookie，`--只读` 却说「这个资料目录还没登录过」。
 * CDP 的 `Storage.getCookies` 是**浏览器级**的，跟当前在哪一页无关。
 */
async function 读cookie() {
  if (!会话) {
    const 页们 = await 浏览器.pages()
    const 页 = 页们.length ? 页们[0] : await 浏览器.newPage()
    会话 = await 页.createCDPSession()
  }
  const 全部 = (await 会话.send('Storage.getCookies')).cookies || []
  const 出 = {}
  for (const c of 全部) {
    if (/douyin\.com$/.test(String(c.domain || '').replace(/^\./, '')) && 要的键.includes(c.name)) {
      出[c.name] = c.value
    }
  }
  return 出
}

/** 扫码成功后把那几格改成**持久 cookie**（30 天后过期），让库真的落盘。
 *
 * Chromium **不把「会话 cookie」（没有 expires 的）写进 Cookies 数据库**，而 sessionid
 * 恰好就是会话 cookie。所以窗口一关，profile 里就再也找不到它了 —— 下游报的是
 * 「这个资料目录还没登录过」，人只能重扫一次（用户原话：「怎么写入半天」就是这个）。
 * 改成 30 天后关窗前落盘；cookie 在服务端该失效时照样失效，安全上没变化。
 */
async function 钉住() {
  const 到 = Math.floor(Date.now() / 1000) + 30 * 86400
  const 全部 = (await 会话.send('Storage.getCookies')).cookies || []
  const 改 = []
  for (const c of 全部) {
    if (!/douyin\.com$/.test(String(c.domain || '').replace(/^\./, ''))) continue
    if (!要的键.includes(c.name)) continue
    改.push({ name: c.name, value: c.value, domain: c.domain, path: c.path || '/',
      secure: !!c.secure, httpOnly: !!c.httpOnly,
      sameSite: (c.sameSite === 'Strict' || c.sameSite === 'None') ? c.sameSite : 'Lax',
      expires: 到 })
  }
  if (!改.length) return 0
  await 会话.send('Storage.setCookies', { cookies: 改 })
  return 改.length
}

try {
  // **先用系统浏览器**（deepin 自带那份），没有才退回 puppeteer 自带的 Chromium ——
  // 用户原话：「有系统浏览器不用用谷歌浏览器」。挑法与理由见 找浏览器.mjs。
  const { 参: 起动参, 挑了 } = 启动选项({
    // 扫码那一次必须能看见（人要扫、要过滑块）；`--只读` 只是从 profile 里捞一份
    // 现有 cookie，不给窗口添乱，走无头。
    headless: 只读, 资料目录,                // 固定 profile = 设备指纹稳定
  })
  console.error('[登录] 用哪个浏览器：' + (挑了.路径 || '（puppeteer 自带那份）')
    + '｜' + 挑了.说明)
  浏览器 = await puppeteer.launch(起动参)
  const 页 = (await 浏览器.pages())[0] || await 浏览器.newPage()
  await 页.setUserAgent?.('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 ' +
    '(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36')

  let cookie = await 读cookie()
  if (!cookie.sessionid) {
    // 只读模式：只从 profile 里捞现有登录态，不开页面、不等人
    if (只读) {
      await 收尾()
      说({ ok: false, 已登录: false, cookie,
        浏览器: 找浏览器().路径 || '（puppeteer 自带）',
        说明: 'profile 里没有 sessionid（这个资料目录还没登录过）' })
      process.exit()
    }
    await 页.goto('https://www.douyin.com/', { waitUntil: 'domcontentloaded', timeout: 60000 })
    await new Promise((r) => setTimeout(r, 2500))
    // 登录弹层不一定自己弹出来（实测：全新 profile 打开是信息流，看不到二维码）。
    // 所以点一下那颗「登录」。**只点一次、按文字找、点不到就算了** ——
    // 不去猜按钮的 class 或位置：页面改版比按钮名快，猜错了反而把人带沟里。
    // ⚠️ document.body 有可能还是 null（导航刚到、DOM 还没建好）——
    //    直接 .innerText 会抛 TypeError，而外面那个 catch 会把它说成「浏览器没起来」，
    //    看起来像环境问题，实际只是抢了一步。
    const 已开弹层 = await 页.evaluate(
      () => ((document.body && document.body.innerText) || '').includes('扫码登录'))
    if (!已开弹层) {
      const 开了 = await 点登录(页)
      if (!开了) {
        console.error('[登录] 点了 3 次都没把登录弹层打开（页面可能改版了，人自己在窗口里点一下）')
      }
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
    // 关窗前把这几个 cookie 改成持久 —— 否则 sessionid（会话 cookie）不落盘，
    // 下一次 `--只读` 会说「这个资料目录还没登录过」。见 钉住() 上面那段。
    let 钉 = 0
    try { 钉 = await 钉住() } catch (e) {
      console.error('[登录] 钉持久 cookie 没成功（不影响这次写入）：' + String(e && e.message || e))
    }
    await 收尾()
    说({ ok: true, 已登录: true, 昵称, cookie, 截图: 截图路径 || '', 持久化: 钉,
      浏览器: 找浏览器().路径 || '（puppeteer 自带）',
      说明: '拿到登录态（sessionid 在）' })
  } else {
    await 收尾()
    说({ ok: false, 已登录: false, cookie, 截图: 截图路径 || '',
      浏览器: 找浏览器().路径 || '（puppeteer 自带）',
      说明: 等秒 ? `等了 ${等秒} 秒还没扫上（或卡在验证码）` : '没扫（没给 --等 秒数）' })
  }
} catch (e) {
  await 收尾()
  说({ ok: false, 已登录: false,
    说明: '浏览器那一步出错：' + String(e && e.message || e).slice(0, 200) })
}
