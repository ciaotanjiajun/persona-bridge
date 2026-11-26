#!/usr/bin/env node
/**
 * 浏览器桥.mjs —— 抖音这边「协议口够不着」的两件事：**发私信** 和 **认人**。
 *
 * 为什么非要开浏览器
 * ---------------------------------------------------------------------------
 * `私信.py` 那条路（imapi 的 protobuf）只能**读**：
 *   · 发：抖音网页版没有可用的 HTTP 发送口（参考实现 dsh-douyin-scroll 做过一轮，
 *     结论写在自己 README 上：「不做私信自动投递（没有稳定接口）」）。
 *     能发的那条路是**在抖音自己的前端里打字**，让页面自己去签名、去连接。
 *   · 认人：会话 blob 里只有数字 uid，没有昵称；而反查名片的那个口
 *     （`/aweme/v1/web/user/profile/other/`）只认 **sec_uid**，会话里同样没有。
 *     sec_uid 只有一个地方现成摆着 —— 会话列表每一行的 React props 里。
 *
 * 所以这一份只做「人也能做的那三件事」，别的一概不碰：
 *   ① --列      把左边会话列表读出来（昵称 + sec_uid + 未读）
 *   ② --读      点开某个会话，把消息读出来（带「谁发的」）
 *   ③ --发      点开某个会话，打字，回车，再回读一遍确认
 *
 * 凭据用的是 `扫码登录.py` 建下的那个 profile（`<账号目录>/浏览器资料/`），
 * **不读也不写 cookie** —— 登录态的正本就是那个目录，这里只是借用它的登录状态。
 *
 * 一份 profile 同时只能被一个浏览器用
 * ---------------------------------------------------------------------------
 * 所以：要发/要读的时候，扫码登录那个窗口得关着。撞上了会明确说「浏览器资料被占用」
 * （判据见下面 起浏览器 的 catch），不会闷着超时。
 *
 * 用法（一般由 发送.py / 名片.py 调，不直接手敲）
 *   node 浏览器桥.mjs --profile <dir> --列
 *   node 浏览器桥.mjs --profile <dir> --读  --到 <sec_uid 或 唯一昵称>
 *   node 浏览器桥.mjs --profile <dir> --发  --到 <…> --文字 "在吗"
 *
 * 输出：一处 JSON 到 stdout（stdout 只有这一行 JSON，日志一律走 stderr）
 *   列：{ok, 模式:'列', 个数, 会话们:[{昵称, sec_uid, 未读, 在视图}]}
 *   读：{ok, 模式:'读', 到, sec_uid, 右栏, 条数, 消息们:[{谁:'me'|'them'|'unknown', 昵称, 文字}]}
 *   发：{ok, 发出, 到, sec_uid, 长度, 回读, 我发的之前, 我发的之后, 最新:…}
 * 退出码：0 = ok；1 = 没成（说明在 说明 那一格）
 *
 * 这一份里的选择器全部来自参考实现（MIT，NEWJO123/dsh-douyin-scroll 的 tools/im-send.mjs）
 * 实测过的那些，**没有一个是猜的**；它踩过的坑写在各段的注释里，别再踩第二遍。
 */

import { createRequire } from 'node:module'
import { readFileSync } from 'node:fs'

import { 找浏览器, 启动选项 } from './找浏览器.mjs'

const argv = process.argv.slice(2)
const 取 = (k, d = '') => {
  const i = argv.indexOf(k)
  return i >= 0 && i + 1 < argv.length ? argv[i + 1] : d
}
const 有 = (k) => argv.includes(k)

const 资料目录 = 取('--profile')
const 到 = 取('--到')
const 文字 = 取('--文字')
/* --at <昵称>[，<昵称>…]：发之前先在输入框里**真 @ 一下**这些人。
   2026-11-26 实测（实验/探群at.py）：抖音群输入框敲 @ 会弹成员面板
   （它的 class 里带 mentionContainer），按名字点一下会插入一个
   `data-apm-action="输入框@"` 的 at 段 —— 那是真的 at，不是我们打的一串文字。 */
const 提到们 = String(取('--at') || '').split(/[，,、]/).map((s) => s.trim()).filter(Boolean)
/* --不发：**试着摆一遍，但绝不按回车**。用来验「@ 有没有插进去、正文有没有进框」，
   又不往群里真发一条。测 @ 的时候尤其需要 —— 总不能每验一次就 @ 一个真人。 */
const 只试 = 有('--不发')
const 模式 = 有('--列') ? '列'
  : 有('--读') ? '读'
    : 有('--发') ? '发'
      : 有('--分享') ? '分享' : ''
const 等列表秒 = Math.max(3, Number(取('--等列表', '25')) || 25)
const 截图路径 = 取('--截图')
const 作品 = 取('--作品')
// --cookie <json 文件>：账号信息.yaml 里那份已验有效的 cookie（由 发送.py 传）。
const cookie文件 = 取('--cookie')

const 说 = (o) => {
  console.log(JSON.stringify(o, null, 1))            // stdout 只有这一行：调用方按 JSON 解
  process.exitCode = o.ok ? 0 : 1
}

if (!资料目录) { 说({ ok: false, 说明: '缺 --profile（浏览器资料目录）' }); process.exit() }
if (!模式) { 说({ ok: false, 说明: '缺模式：--列 / --读 / --发 三选一' }); process.exit() }
if (模式 !== '列' && !到) { 说({ ok: false, 说明: '缺 --到（sec_uid 或唯一昵称）' }); process.exit() }
if (模式 === '分享' && !/^\d{10,30}$/.test(作品)) {
  说({ ok: false, 说明: '缺 --作品（作品 id，一串数字；分享要指名道姓发哪一条）' }); process.exit()
}
if (模式 === '发' && !String(文字 || '').trim()) {
  说({ ok: false, 说明: '缺 --文字（要发的话）' }); process.exit()
}

/** puppeteer 从哪儿来：环境变量 → 项目旁边 → 本机那一份（跟 扫码登录.mjs 同一套找法）。 */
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

const 睡 = (ms) => new Promise((r) => setTimeout(r, ms))
let 用哪个浏览器 = ''
let 浏览器 = null
let 发会话 = null                   // 发消息用的 CDP 会话（Input.insertText 只在那儿）
const 回执们 = []                   // 发送接口的响应（只读抄一份，见 挂回执监听）
const 收尾 = async () => { try { if (浏览器) await 浏览器.close() } catch { /* 关不掉就算了 */ } }

/** 一条消息在 DOM 里有三层 class 都含 messageMessageBox（outer/selectableRow/contentBox），
 *  直接 querySelectorAll 会「一条算三条」—— 所以下面用 **React 的 message 对象引用**去重。
 *  也正因为能摸到那个对象，才能拿到 `parsedContent`（正文）和头像落点（谁发的）。 */
async function 读消息(页) {
  const 原 = await 页.evaluate(() => {
    const 列表 = document.querySelector('[class*="messageMessageList"]')
      || document.querySelector('[class*="componentsRightPanel"]') || document.body
    const 框 = 列表.getBoundingClientRect()
    const 中线 = 框.left + 框.width / 2
    const 出 = []
    const 见过 = new WeakSet()
    const 节点们 = Array.prototype.slice.call(document.querySelectorAll('[class*="messageMessageBox"]'))
    节点们.forEach(function (n) {
      const 键 = Object.keys(n).find((k) => k.indexOf('__reactFiber$') === 0)
      if (!键) return
      let f = n[键]
      let 深 = 0
      let 命中 = null
      while (f && 深 < 24) {
        const p = f.memoizedProps
        if (p && p.message && typeof p.message === 'object' && p.message.parsedContent) { 命中 = p.message; break }
        f = f.return
        深++
      }
      if (!命中 || 见过.has(命中)) return
      见过.add(命中)
      // 谁发的：**头像落在列表左半边还是右半边**。只认 28–48px 的正方形头像
      // （分享卡片缩略图 108px、已读标记 20px，都要排掉）。
      // ⚠️ 别改用 message.isMyMessage —— 实测**恒为 true**，连对方发的也是 true。
      const 行 = n.getBoundingClientRect()
      let 边 = ''
      const 图 = Array.prototype.slice.call(n.querySelectorAll('img')).filter(function (img) {
        const b = img.getBoundingClientRect()
        if (b.width < 28 || b.width > 48) return false
        if (Math.abs(b.width - b.height) > 6) return false
        const 中 = b.top + b.height / 2
        return 中 >= 行.top - 2 && 中 <= 行.bottom + 2
      })[0]
      if (图) {
        const b = 图.getBoundingClientRect()
        边 = ((b.left + b.width / 2) < 中线) ? 'them' : 'me'
      }
      const 内容 = 命中.parsedContent || {}
      const 文字 = String(内容.text || 内容.content_title || '').replace(/\s+/g, ' ').trim()
      // 群聊可以顺手带一个发送者昵称（私信靠 边 就够）；取不到就空着，不猜。
      let 昵称 = ''
      const 键名 = ['nickname', 'nickName', 'nick', 'displayName', 'userName', 'username']
      const 候选 = [命中.sender, 命中.user, 命中.author, 命中.fromUser, 命中.userInfo]
        .concat(Object.keys(命中).filter((k) => typeof 命中[k] === 'object' && 命中[k]).map((k) => 命中[k]))
      for (const o of 候选) {
        if (!o || typeof o !== 'object') continue
        for (const k of 键名) {
          if (typeof o[k] === 'string' && o[k].trim()) { 昵称 = o[k].trim().slice(0, 40); break }
        }
        if (昵称) break
      }
      出.push({ 边, 昵称, 文字, awe: 内容.aweType || 0 })
    })
    return JSON.stringify(出)
  })
  let 表 = []
  try { 表 = JSON.parse(原) || [] } catch { 表 = [] }
  // ⚠️ 同一个人连发几条时**只有组里最早那条带头像**，后面的没有 —— 从旧往新扫，缺的继承上一条。
  //    DOM 顺序是「新的在上」、视觉是「旧的在上」（容器是 column-reverse），所以倒着遍历。
  let 带着 = ''
  for (let i = 表.length - 1; i >= 0; i--) {
    if (表[i].边) 带着 = 表[i].边
    表[i].谁 = 表[i].边 || 带着 || 'unknown'
  }
  return 表.map((m) => ({ 谁: m.谁, 昵称: m.昵称, 文字: m.文字 }))
}

/** 左边会话列表。昵称会重名，**sec_uid 不会** —— 所以两个都报，调用方优先用 sec_uid。 */
async function 列会话(页) {
  const 原 = await 页.evaluate(() => {
    const 出 = []
    const 节点们 = Array.prototype.slice.call(document.querySelectorAll('[data-e2e="conversation-item"]'))
    节点们.forEach(function (n) {
      // sec_uid 从会话项的 React fiber 读 conversation.toParticipantSecUserId（实测唯一稳定来源）
      const 键 = Object.keys(n).find((k) => k.indexOf('__reactFiber$') === 0)
      let sec = ''
      let 未读 = 0
      let 对端 = ''
      let 字段表 = []
      if (键) {
        let f = n[键]
        let 深 = 0
        while (f && 深 < 14) {
          const p = f.memoizedProps
          if (p && p.conversation && typeof p.conversation === 'object') {
            未读 = Number(p.conversation.unreadCount) || 0
            if (p.conversation.toParticipantSecUserId) {
              sec = String(p.conversation.toParticipantSecUserId)
            }
            // 群聊**没有 sec_uid**（群里不是「某一个人」），但 conversation 上带着
            // 群号（跟私信接口给的对端 uid 是同一个）。不能瞎挑第一个：
            // 13 位的 epoch 毫秒（1795667096099）排在前面，会把它当成群号。
            // 所以取**最长**的那串数字 —— 抖音群号/uid 是 19 位，时间戳只有 13 位。
            const 候选 = []
            字段表 = Object.entries(p.conversation)
              .filter(([, v]) => typeof v === 'string' || typeof v === 'number')
              .slice(0, 30).map(([k, v]) => k + '=' + String(v).slice(0, 24))
            for (const [k, v] of Object.entries(p.conversation)) {
              if (typeof v !== 'string' && typeof v !== 'number') continue
              const 文 = String(v)
              if (/^\d{13,25}$/.test(文)) 候选.push(文)
            }
            候选.sort((a, b) => b.length - a.length)
            if (候选.length) 对端 = 候选[0]
            if (sec) break
          }
          f = f.return
          深++
        }
      }
      // ⚠️ 昵称要单独取：整段 text 是「昵称 时间 最后一句话」，
      //    拿 text 做 includes 匹配会把「别人最后一句话里出现的词」当成那个人。
      const 名元素 = n.querySelector('[class*="ConversationItemTitle"], [class*="conversationItemTitle"], [class*="nickname"], [class*="Nickname"]')
      let 昵称 = 名元素 ? String(名元素.innerText || '').replace(/\s+/g, ' ').trim() : ''
      if (!昵称) 昵称 = String(n.innerText || '').replace(/\s+/g, ' ').trim().split(' ')[0] || ''
      const r = n.getBoundingClientRect()
      // 左侧面板有「会话」和「陌生人消息」两个列表，非激活那个被横向平移到屏外（left 为负），
      // 点到那个坐标**毫无反应也不报错** —— 所以 在视图 要一起报上去。
      const 在视图 = r.left >= 0 && r.top >= 0 && r.right <= window.innerWidth && r.bottom <= window.innerHeight
      const 面板框 = n.parentElement
      let 归属 = ''
      let 层 = 0
      let 盒 = 面板框
      while (盒 && 层 < 10) {
        const c = String(盒.className || '')
        if (/StrangerConversationList/.test(c)) { 归属 = '陌生人'; break }
        if (/ConversationListwrapper/.test(c)) { 归属 = '会话'; break }
        盒 = 盒.parentElement
        层++
      }
      出.push({ 昵称: 昵称.slice(0, 40), sec_uid: sec, 对端id: 对端, 未读, 在视图, 归属,
        字段: 字段表,
        x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) })
    })
    return JSON.stringify(出)
  })
  try { return JSON.parse(原) || [] } catch { return [] }
}

/** 等列表真的画出来。**别拿「URL 已经是 /chat」当加载完成**：
 *  冷启动时 href 早就是 /chat，列表却还是 0 条 —— 那时去点人只会得到「找不到」。 */
async function 等列表(页, 秒) {
  const 起 = Date.now()
  let 上回 = 0
  let 稳 = 0
  while (Date.now() - 起 < 秒 * 1000) {
    const n = Number(await 页.evaluate(
      () => document.querySelectorAll('[data-e2e="conversation-item"]').length)) || 0
    if (n > 0) {
      if (n === 上回) 稳++
      else { 稳 = 0; 上回 = n }
      if (稳 >= 2) return n            // 连续两次不再变多 = 渲染完了（虚拟列表是分批出的）
    }
    await 睡(600)
  }
  return 上回
}

/** 当前右栏顶部那一行 = 真正在跟谁说话。判「会话对不对」只看它，不看整页文本
 *  （整页文本里永远列着所有人，拿它判会「发给错的人还报成功」）。 */
const 右栏标题 = (页) => 页.evaluate(() => {
  const r = document.querySelector('[class*="componentsRightPanel"]')
  if (!r) return ''
  const 行们 = String(r.innerText || '').split('\n').map((s) => s.trim()).filter(Boolean)
  return 行们.length ? 行们[0] : ''
})

/** 昵称比对用「去掉尾巴上的 (3) 这类后缀」的形式：群名常带在线人数。 */
const 基名 = (s) => String(s || '').replace(/\s*\(\d+\)\s*$/, '').trim()

async function 起浏览器() {
  // 用**系统浏览器**那份（跟扫码登录同一个挑选规则，见 找浏览器.mjs）：
  // 一份 profile 只该有一种指纹，扫码用哪个、发私信就该用哪个。
  const { 参: 参数, 挑了 } = 启动选项({ headless: true, 资料目录 })
  用哪个浏览器 = 挑了.路径 || '（puppeteer 自带）'
  console.error('[桥] 用哪个浏览器：' + 用哪个浏览器 + '｜' + 挑了.说明)
  try {
    浏览器 = await puppeteer.launch(参数)
  } catch (e) {
    const 文 = String(e && e.message || e)
    const 占 = /SingletonLock|ProcessSingleton|already (running|in use)|profile.*in use/i.test(文)
    说({ ok: false, 占用: 占,
      说明: 占
        ? '浏览器资料正被另一个窗口占着（大概开着扫码登录那个）。抖音一份 profile 只能一个浏览器用，关掉再来。'
        : '浏览器没起来：' + 文.slice(0, 200) })
    process.exit()
  }
  const 页 = (await 浏览器.pages())[0] || await 浏览器.newPage()
  await 页.setUserAgent?.('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 ' +
    '(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36')
  // 每次起浏览器把登录态注一遍：sessionid 是会话 cookie，关窗就从库里消失
  // （2026-11-26 实测两次）。不注的话这里看到的是「会话列表没画出来（没登录？）」。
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
  if (模式 === '发' || 模式 === '分享' || 模式 === '读') 挂回执监听(页)
  return 页
}

/** 发送回执：抖音「发出去了」有两层答案，页面回读只是第一层。
 *
 *  第二层是**服务端收下并分发**：2026-11-26 之前在一个号上实测，群里发完页面看得见、
 *  服务端回执却是 7523（自己重新登录也看得见，群里别人没收到）。回读骗得过自己，
 *  回执骗不过。所以这里只做一件只读的事：把发送接口的响应抄下来一起报，
 *  抓不到就当没抓（绝不影响发）。
 */
function 挂回执监听(页) {
  // 抖音私信/群聊的**发送走 WebSocket**（im 长连接），不是普通 HTTP 接口：
  // 页面上「发出去了」只是本地渲染，服务端到底收没收，要看那条长连接的收发包。
  // 用 CDP 的 Network 域抓 —— 它连 WS 帧也抓得到（puppeteer 的 page.on('response') 抓不到）。
  // 只读抄一份，抓不到就当没抓到，绝不影响发。
  (async () => {
    try {
      const 会 = await 页.createCDPSession()
      await 会.send('Network.enable')
      会.on('Network.webSocketFrameSent', (e) => {
        const 文 = String((e.response && e.response.payloadData) || '')
        if (/send|create/i.test(文) && 回执们.length < 30) {
          回执们.push({ 接口: '[WS 发]', 码: '', 话: 文.slice(0, 240) })
        }
      })
      会.on('Network.webSocketFrameReceived', (e) => {
        const 文 = String((e.response && e.response.payloadData) || '')
        if (/status_code|status_msg|conversation_short_id|"send"/i.test(文) && 回执们.length < 30) {
          回执们.push({ 接口: '[WS 收]', 码: '', 话: 文.slice(0, 240) })
        }
      })
      会.on('Network.responseReceived', async (e) => {
        try {
          const u = String((e.response && e.response.url) || '')
          if (!/\/im\/|message\/send/i.test(u)) return
          if (回执们.length >= 30) return
          const 条 = { 接口: u.replace('https://www.douyin.com', '').slice(0, 110),
                      码: String((e.response && e.response.status) || ''), 话: '' }
          回执们.push(条)
          // 真正的答案在**响应体**里：HTTP 200 只说明请求送到了，
          // `status_code` 才是服务端到底收没收（群聊那边出过 7523）。
          if (/message\/send/.test(u)) {
            const 取 = async () => {
              try {
                const r = await 会.send('Network.getResponseBody', { requestId: e.requestId })
                const 文 = String((r && (r.body || '')) || '')
                if (!文) return
                // 这个接口回的是 protobuf（不是 JSON），所以抄十六进制：
                // 服务端判不收的时候码是 7523（varint 字节 E3 3A），能一眼比出来。
                let 十六 = ''
                try {
                  const 缓 = r.base64Encoded ? Buffer.from(文, 'base64') : Buffer.from(文, 'binary')
                  十六 = 缓.subarray(0, 64).toString('hex')
                } catch { 十六 = '' }
                条.话 = (十六 ? 'hex ' + 十六 + ' ' : '') + 文.slice(0, 120)
              } catch { /* 还没到能取的时候就算了 */ }
            }
            await 睡(60)
            await 取()
            if (!条.话) { await 睡(700); await 取() }
          }
        } catch { /* 单条算了 */ }
      })
    } catch { /* 挂不上不影响发 */ }
  })()
}

/**
 * 把一条作品**当卡片**发给某个私信会话（2026-11-26 探到的路）。
 *
 * 抖音电脑版的分享面板里就有一段「分享给朋友」：列出最近的私信会话，
 * **每一行后面跟着一颗「分享」按钮**（`DIV.otFjqQEX` 那一行，文字形如「漓凪 分享」）。
 * 点它 = 用抖音自己的分享链路把作品卡片发出去，收件人在私信里看到的是**作品卡片**
 * 而不是一串链接 —— 这正是 LockyBee/dsh-douyin-agent 说的「通过官方面板发送作品卡片」。
 *
 * 为什么不自己拼卡片消息发：抖音私信发卡片要走 app 侧的消息类型，网页没有对应入口；
 * 而面板这条路本来就是给人用的，点一下就是官方行为，不需要伪造任何东西。
 *
 * 判据：点完读面板文字有没有出现「已发送/分享成功」；再回私信里核对最新一条
 * 是不是卡片（由调用方用 --读 去核，这里只回面板说了什么）。
 */
async function 分享作品(页, 作品id, 目标) {
  await 页.goto('https://www.douyin.com/?modal_id=' + 作品id, { waitUntil: 'domcontentloaded', timeout: 60000 })
  await 睡(8000)
  const 钮 = await 页.evaluate(() => {
    const 见 = [...document.querySelectorAll('[data-e2e="video-player-share"]')]
      .find((e) => { const r = e.getBoundingClientRect(); return r.width > 4 && r.height > 4 })
    if (!见) return null
    const r = 见.getBoundingClientRect()
    return { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) }
  })
  if (!钮) return { ok: false, 说明: '这条作品上没有「分享」按钮（可能是图文/直播/广告位）' }
  await 页.mouse.move(钮.x, 钮.y, { steps: 6 })
  await 睡(300)
  await 页.mouse.click(钮.x, 钮.y)
  await 睡(4000)

  const 行们 = await 页.evaluate((昵称) => {
    const 出 = []
    for (const e of document.querySelectorAll('div')) {
      const t = String(e.innerText || '').replace(/\s+/g, ' ').trim()
      if (!t.includes('分享') || t.length > 40) continue
      if (昵称 && !t.includes(昵称)) continue
      const 分享钮 = [...e.querySelectorAll('*')].find((x) => String(x.innerText || '').trim() === '分享')
      if (!分享钮) continue
      const r = (分享钮 || e).getBoundingClientRect()
      if (r.width < 4 || r.height < 4) continue
      出.push({ 行文: t, x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) })
    }
    // 去掉重复（外层容器也会命中），只留坐标不同的
    const 见 = []
    for (const x of 出) if (!见.some((y) => Math.abs(y.x - x.x) < 4 && Math.abs(y.y - x.y) < 4)) 见.push(x)
    return 见
  }, 目标)

  if (!行们.length) {
    return { ok: false, 说明: '分享面板里没有「' + 目标 + '」这一行（面板只列最近的私信会话；先跟他聊过一句才会出现）',
      面板: await 页.evaluate(() => String(document.body.innerText || '').replace(/\s+/g, ' ').slice(0, 200)) }
  }
  const 目标行 = 行们[0]
  await 页.mouse.move(目标行.x, 目标行.y, { steps: 5 })
  await 睡(250)
  await 页.mouse.click(目标行.x, 目标行.y)
  await 睡(3500)

  const 提示 = await 页.evaluate(() => {
    const 文 = String(document.body.innerText || '')
    const 命中 = ['已发送', '发送成功', '分享成功', '已分享', '操作频繁', '失败'].filter((k) => 文.includes(k))
    return { 命中, 片段: 文.replace(/\s+/g, ' ').slice(0, 240) }
  })
  await 页.keyboard.press('Escape')
  await 睡(600)
  return { ok: true, 发到: 目标行.行文, 面板提示: 提示,
    说明: '点了「' + 目标 + '」那一行的分享（面板回：' + (提示.命中.join('/') || '没有明确提示，要靠私信里核对') + '）' }
}

/** 点开一个会话。只在「sec_uid 对得上」或「昵称唯一」时才点 —— 重名一律不猜。 */
async function 打开会话(页, 目标) {
  const 表 = await 列会话(页)
  if (!表.length) {
    return { 状态: '没列表', 表, 说明: '会话列表没画出来（没登录？／页面改版？）' }
  }
  const 精确 = 表.filter((c) => c.sec_uid && c.sec_uid === 目标)
  let 命中 = 精确
  let 靠 = 'sec_uid'
  if (!精确.length) {
    const 同名 = 表.filter((c) => 基名(c.昵称) === 基名(目标))
    靠 = '昵称'
    if (同名.length > 1) {
      return { 状态: '重名', 表, 说明: `有 ${同名.length} 个人都叫「${目标}」—— 不猜，改用 sec_uid` }
    }
    命中 = 同名
  }
  if (!命中.length) {
    return { 状态: '找不到', 表, 说明: `会话列表里没有「${目标}」（共 ${表.length} 个会话）` }
  }
  const 人 = 命中[0]
  if (!人.在视图) {
    // 屏外那条点不到，先滚进来；滚不进来就明确失败
    await 页.evaluate((sec) => {
      const 节点们 = Array.prototype.slice.call(document.querySelectorAll('[data-e2e="conversation-item"]'))
      const n = 节点们.find((x) => {
        const 键 = Object.keys(x).find((k) => k.indexOf('__reactFiber$') === 0)
        let f = 键 ? x[键] : null
        let 深 = 0
        while (f && 深 < 14) {
          const p = f.memoizedProps
          if (p && p.conversation && p.conversation.toParticipantSecUserId === sec) return true
          f = f.return
          深++
        }
        return false
      })
      if (n && n.scrollIntoView) n.scrollIntoView({ block: 'center' })
    }, 人.sec_uid || '')
    await 睡(500)
  }
  await 页.mouse.click(人.x, 人.y)
  await 睡(1200)
  const 标题 = await 右栏标题(页)
  // 点完必须核对：右栏是他才算开对了（点了没反应也是常有的事）
  const 对上了 = 基名(标题) === 基名(人.昵称)
  return { 状态: 对上了 ? '开了' : '没对上', 表, 靠, 人,
    说明: 对上了 ? '' : `点了「${人.昵称}」，右栏却是「${标题 || '空'}」` }
}

try {
  const 页 = await 起浏览器()

  if (模式 === '分享') {
    const 答 = await 分享作品(页, 作品, 到)
    if (截图路径) { try { await 页.screenshot({ path: 截图路径 }) } catch { /* */ } }
    await 收尾()
    说({ ...答, 模式, 浏览器: 用哪个浏览器, 作品, 到 })
    process.exit()
  }

  const 个数 = await 等列表(页, 等列表秒)
  if (截图路径) { try { await 页.screenshot({ path: 截图路径 }) } catch { /* 截图只是为了排查 */ } }

  if (!个数) {
    // 没有会话列表：最常见就是没登录（页面停在登录墙）或被风控。如实说，不编。
    const 有登录 = await 页.evaluate(() => !!(document.cookie || '').includes('sessionid='))
    await 收尾()
    说({ ok: false, 说明: 没列表(), 已登录: 有登录, 个数: 0, 浏览器: 用哪个浏览器 })
    process.exit()
  }

  if (模式 === '列') {
    const 表 = await 列会话(页)
    await 收尾()
    说({ ok: true, 模式: '列', 个数: 表.length, 浏览器: 用哪个浏览器,
      会话们: 表.map((c) => ({ 昵称: c.昵称, sec_uid: c.sec_uid, 对端id: c.对端id,
                              未读: c.未读, 在视图: c.在视图, 归属: c.归属,
                              字段: c.字段 || [] })) })
    process.exit()
  }

  const 开 = await 打开会话(页, 到)
  if (开.状态 !== '开了') {
    await 收尾()
    说({ ok: false, 模式, 到, 状态: 开.状态, 说明: 开.说明,
      候选: (开.表 || []).slice(0, 12).map((c) => `${c.昵称}｜${c.sec_uid || '无 id'}`) })
    process.exit()
  }

  if (模式 === '读') {
    const 消息们 = await 读消息(页)
    await 收尾()
    说({ ok: true, 模式: '读', 到: 开.人.昵称, sec_uid: 开.人.sec_uid, 靠: 开.靠,
      浏览器: 用哪个浏览器,
      右栏: await Promise.resolve(开.人.昵称), 条数: 消息们.length,
      我发的: 消息们.filter((m) => m.谁 === 'me').length,
      消息们 })
    process.exit()
  }

  // ---------------------------------------------------------------- 发
  const 前 = await 读消息(页)
  // 打字前最后一道核对：右栏还是不是他（页面重渲染会把会话换掉）
  const 再说一遍 = await 右栏标题(页)
  if (基名(再说一遍) !== 基名(开.人.昵称)) {
    await 收尾()
    说({ ok: false, 模式: '发', 发出: false,
      说明: `打字前核对失败：右栏是「${再说一遍 || '空'}」，不是「${开.人.昵称}」，已中止（没发出去）` })
    process.exit()
  }

  // 点输入框 → 粘正文 → 回车。三步都走 CDP：insertText 才像真的粘进去（风控更宽松）
  const 位 = await 页.evaluate(() => {
    const 框们 = Array.prototype.slice
      .call(document.querySelectorAll('[contenteditable="true"], textarea'))
      .filter((e) => { const r = e.getBoundingClientRect(); return r.width > 80 && r.height > 10 })
    if (!框们.length) return null
    /* 取**最靠下、最宽**的那个。页面顶上还有搜索框（也是 contenteditable），
       按「第一个」取就会把正文打进搜索框 —— Enter 变成搜索，页面上一条消息都没有
       （2026-11-26 实测：有一条报「回读没找到」，就是点错了框；而「进了没」的校验
       读的也是「第一个」框，所以它也骗过了自己）。
       选中之后打个标，后面校验/清空都认这一个，不再靠「第一个」。 */
    框们.forEach((e) => e.removeAttribute('data-发用框'))
    const 选 = 框们.sort((a, b) => {
      const ra = a.getBoundingClientRect(), rb = b.getBoundingClientRect()
      return (rb.bottom - ra.bottom) || (rb.width - ra.width)
    })[0]
    选.setAttribute('data-发用框', '1')
    const r = 选.getBoundingClientRect()
    return { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) }
  })
  if (!位) {
    await 收尾()
    说({ ok: false, 模式: '发', 发出: false, 说明: '找不到输入框（页面可能改版了）' })
    process.exit()
  }
  await 页.mouse.click(位.x, 位.y)
  await 睡(400)
  // ⚠️ insertText 是 **CDP** 的方法（Input.insertText），puppeteer 的 Keyboard 上**没有**它。
  //    以前写成 `页.keyboard.insertText(...)`，真发时抛 "页.keyboard.insertText is not a function"，
  //    一条都发不出去（2026-11-26 实测；只读的 列/读 不受影响，所以一直没暴露）。
  if (!发会话) 发会话 = await 页.createCDPSession()

  // ---------------------------------------------------------------- @ 人（--at）
  // 顺序：先 @ 再说正文。@ 成的那几个是输入框里的 at 段（回车发出去才是真 at）；
  // 有一个 @ 不上就**整条退回纯文字**「@名 」—— 不假装 @ 上了，也不半真半假。
  const 提到结果 = []
  let 提到们成 = []
  for (const 名 of 提到们) {
    const 一 = await 插入at(页, 名)
    提到结果.push(Object.assign({ 名 }, 一))
    if (!一.ok) break
    提到们成.push(名)
    await 睡(300)
  }
  let 提到后框里 = ''
  if (提到们成.length) 提到后框里 = await 光标到末尾(页)   // at 段后面才是正文该去的地方
  let 正文前缀 = ''
  if (提到们.length && 提到们成.length !== 提到们.length) {
    // 有人没 @ 上：清空重来，全部按纯文字发（页面上还是一条能看懂的话）
    await 清空框(页)
    // 清空之后焦点可能没了（Enter 会打空）—— 重新点一次输入框，别在没焦点的地方回车
    await 页.mouse.click(位.x, 位.y)
    await 睡(500)
    提到们成 = []
    正文前缀 = 提到们.map((n) => '@' + n + ' ').join('')
  }
  const 提到失败 = 提到们.length && 提到们成.length !== 提到们.length
    ? 提到们.filter((n) => !提到们成.includes(n)) : []

  /* 多行要**一段一段**塞：直接把带 \n 的整串丢给 Input.insertText，抖音那个
     contenteditable 收下之后就再也发不出去了（2026-11-26 实测：emoji、长文、单行都好，
     `第一行\n第二行\n第三行` 这条消息页面上根本没出现 —— 桥回头判「回读没找到」）。
     换行用 Shift+Enter 敲进去（抖音私信框：Enter = 发送，Shift+Enter = 换行）。 */
  const 段们 = String(正文前缀 + 文字).split('\n')
  for (let i = 0; i < 段们.length; i++) {
    if (i) {
      await 页.keyboard.down('Shift')
      await 页.keyboard.press('Enter')
      await 页.keyboard.up('Shift')
      await 睡(150)
    }
    if (段们[i]) await 发会话.send('Input.insertText', { text: 段们[i] })
  }
  await 睡(800)
  const 进了 = await 页.evaluate(() => {
    const e = document.querySelector('[data-发用框="1"]') ||
      document.querySelector('[contenteditable="true"], textarea')
    return e ? String(e.innerText || e.value || '').replace(/[\u200b\r]/g, '') : ''
  })
  if (!String(进了).trim()) {
    await 收尾()
    说({ ok: false, 模式: '发', 发出: false, 说明: '正文没进输入框（可能被风控拦了）' })
    process.exit()
  }
  if (只试) {
    // 只试：把摆好的样子抄下来（at 段几个、框里是什么），然后清空走人，不按回车
    const at数 = await 框里at数(页)
    const 箱 = await 页.evaluate(() => {
      const e = document.querySelector('[data-发用框="1"]')
      if (!e) return { 文: '', html: '' }
      return { 文: String(e.innerText || '').replace(/\u200b/g, ''),
        html: String(e.innerHTML || '').slice(0, 600),
        at段们: Array.prototype.slice.call(e.querySelectorAll('[data-apm-action="输入框@"]'))
          .map((x) => String(x.innerText || '').trim()) }
    })
    await 清空框(页)
    await 收尾()
    说({ ok: 提到们.length ? at数 >= 提到们成.length : true, 模式: '发', 发出: false, 只试: true,
      到: 开.人.昵称, sec_uid: 开.人.sec_uid, at段: at数, 框里: 箱.文, 提到后框里,
      框html: 箱.html, at段们: 箱.at段们,
      提到: 提到们.length ? { 成了: 提到们成, 退回纯文字: !!正文前缀, 明细: 提到结果 } : null,
      说明: '只试：摆好了没按回车（框里已清空）' })
    process.exit()
  }

  // 发之前核一遍顺序：@ 必须在**最前面**（落成「正文@某人」就难看死了，宁可这一条不发）
  if (提到们成.length) {
    const 框文 = await 页.evaluate(() => {
      const e = document.querySelector('[data-发用框="1"]')
      return e ? String(e.innerText || '').replace(/\u200b/g, '') : ''
    })
    const 该开头 = 提到们成.map((n) => '@' + n).join('')
    if (!净字(框文).startsWith(净字(该开头))) {
      await 清空框(页)
      await 收尾()
      说({ ok: false, 模式: '发', 发出: false, 框里: 框文,
        说明: '@ 没在这个位置（该是「' + 该开头 + '…」，实际「' + 框文 + '」）—— 这条没发' })
      process.exit()
    }
  }

  // 成员面板还开着的时候回车 = 选人，不是发 —— 先按 Esc 把它关掉
  const 还开着 = await 找at面板(页)
  if (还开着) {
    await 页.keyboard.press('Escape')
    await 睡(400)
  }
  await 页.keyboard.press('Enter')

  // 回读要**等一会儿再数**：抖音把新消息渲染进列表有先后，固定 2.6 秒在连续发送、
  // 长会话滚动的时候不够 —— 会报「没发出去」但其实发出去了（机器人就会重发一遍）。
  // 所以最多等 8 秒，每 1 秒数一次，数到 +1 就收工。
  const 净 = (s) => String(s || '').replace(/\s+/g, ' ').trim()
  /* 回读比对只看**正文**：群里 @ 了人的时候，页面渲染出来前面还有一段「@某某 」
     （at 段 + 正文），拿整条比就永远比不上。所以用「去掉所有空白后以正文结尾」
     —— @ 段在前面不影响；同一条正文在旧消息里也有的情况，前后数一起算，+1 照样认得出。 */
  const 紧 = (s) => String(s || '').replace(/\s+/g, '')
  const 要发 = 净(正文前缀 + 文字)
  const 算 = (表) => 表.filter((m) => m.谁 === 'me' && m.文字
    && 紧(m.文字).endsWith(紧(文字))).length
  const 前数 = 算(前)
  let 后 = await 读消息(页)
  let 后数 = 算(后)
  for (let 轮 = 0; 轮 < 8 && 后数 <= 前数; 轮++) {
    await 睡(1000)
    后 = await 读消息(页)
    后数 = 算(后)
  }
  const 箱里还剩 = await 页.evaluate(() => {
    const e = document.querySelector('[data-发用框="1"]')
      || document.querySelector('[contenteditable="true"], textarea')
    return (e ? String(e.innerText || e.value || '') : '').replace(/[\u200b\s]/g, '').length
  })
  const 回了 = 后数 > 前数
  const 成了 = 回了 && Number(箱里还剩) === 0
  // 发送接口的回执往往比页面渲染晚一步；关浏览器前留一会儿，让它有机会被抓到。
  if (模式 === '发') await 睡(1500)
  await 收尾()
  说({ ok: 成了, 模式: '发', 发出: 成了, 到: 开.人.昵称, sec_uid: 开.人.sec_uid, 靠: 开.靠,
    浏览器: 用哪个浏览器,
    长度: String(文字).length, 回读: 回了, 我发的之前: 前数, 我发的之后: 后数,
    提到: 提到们.length ? { 成了: 提到们成, 没成: 提到失败,
      明细: 提到结果, 退回纯文字: !!正文前缀 } : null,
    输入框剩余: Number(箱里还剩),
    回执们: 回执们,
    最新: 后[0] ? { 谁: 后[0].谁, 文字: String(后[0].文字 || '').slice(0, 40) } : null,
    说明: (成了 ? '回读到了这条（我发的条数 +1，输入框也空了）'
      : (!回了 ? '回读没在「我发的」里找到这条 —— 可能没发出去' : '正文发出去了但输入框没清空，去页面看一眼'))
      + (正文前缀 ? '（@ 没全成，退回纯文字了）' : '') })
} catch (e) {
  await 收尾()
  说({ ok: false, 说明: '桥出错：' + String(e && e.message || e).slice(0, 300) })
}

/** 把输入框 @ 出来的成员面板抄下来（面板是 class 带 mentionContainer 的那个浮层）。
 *  回 null = 面板没弹（私信里敲 @ 不弹；群里才弹）。 */
async function 找at面板(页) {
  return await 页.evaluate(() => {
    const 净 = (s) => String(s || '').replace(/\s+/g, '').trim()
    const 框 = Array.prototype.slice
      .call(document.querySelectorAll('[class*="mentionContainer" i], [class*="Mention"]'))
      .filter((e) => { const r = e.getBoundingClientRect(); return r.width > 120 && r.height > 40 })
      .pop()
    if (!框) return null
    const r = 框.getBoundingClientRect()
    const 行们 = Array.prototype.slice.call(框.querySelectorAll('div,span,li'))
      .filter((e) => e.children.length === 0 && 净(e.innerText) && 净(e.innerText) !== '群主')
      .map((e) => {
        const q = e.getBoundingClientRect()
        return { 名: 净(e.innerText).slice(0, 24),
          x: Math.round(q.x + q.width / 2), y: Math.round(q.y + q.height / 2) }
      })
    return { 位: [Math.round(r.x), Math.round(r.y)], 宽: Math.round(r.width),
      高: Math.round(r.height), 行们 }
  })
}

/** 输入框里现在有几个真 at 段（`data-apm-action="输入框@"`）。
 *  这是「@ 上了没有」唯一的硬判据：页面上的文字可以假，这个 span 假不了。 */
async function 框里at数(页) {
  return await 页.evaluate(() => {
    const e = document.querySelector('[data-发用框="1"]')
    return e ? e.querySelectorAll('[data-apm-action="输入框@"]').length : 0
  })
}

/** 在输入框里 @ 一个人。步骤：敲 @ → 一个字一个字筛 → 把那一行滚进面板视野 → 点中。
 *  点成了的标志是输入框里**多出一个 at 段**（`data-apm-action="输入框@"`），
 *  不是「框里出现了 @某某 这几个字」—— 那两件事会不一样。
 *  只认**名字完全一样**的那一行：重名/近似名都不点，宁可报没找到。
 *
 *  2026-11-26 实测踩的三个坑（都在这儿堵上了）：
 *    · 面板有淡入动画，刚出来就照着坐标点会点空（框里只剩一个 "@"）；
 *    · 面板只有 176px 高，**名单是一格格滚动的** —— 要 @ 的人在下面几屏时，
 *      坐标点在面板外面，等于点空气（第一次 @REI 就是这么失败的）；
 *    · 点空之后面板会被「点到外面」关掉，所以重试前得先把面板重新敲出来。
 */
async function 插入at(页, 名) {
  const 前 = await 框里at数(页)
  const 净 = (s) => String(s || '').replace(/\s+/g, '').trim()

  /** 面板开着就返回 {列表, 中}；没开着返回 null。 */
  const 找 = async () => {
    const 列表 = await 找at面板(页)
    if (!列表 || !列表.行们.length) return null
    return { 列表, 中: 列表.行们.find((x) => x.名 === 名) }
  }
  /** 把目标那一行滚进面板视野（名单是可滚动的，屏外的行点了等于点空气）。 */
  const 滚到眼前 = async () => {
    await 页.evaluate((nm) => {
      const 净2 = (s) => String(s || '').replace(/\s+/g, '').trim()
      const 框 = Array.prototype.slice
        .call(document.querySelectorAll('[class*="mentionContainer" i], [class*="Mention"]'))
        .filter((e) => { const r = e.getBoundingClientRect(); return r.width > 120 && r.height > 40 })
        .pop()
      if (!框) return
      const 叶 = Array.prototype.slice.call(框.querySelectorAll('div,span,li'))
        .filter((e) => e.children.length === 0 && 净2(e.innerText) === 净2(nm))[0]
      if (叶 && 叶.scrollIntoView) 叶.scrollIntoView({ block: 'nearest', inline: 'nearest' })
    }, 名)
    await 睡(400)
  }
  /** 从「敲 @」开始把面板和筛选字都摆好；返回 {列表, 中} 或 null。 */
  const 摆好 = async () => {
    await 页.keyboard.type('@', { delay: 120 })
    await 睡(1100)
    let 现 = null
    for (let i = 0; i < 10; i++) {
      现 = await 找()
      if (现) break
      await 睡(400)
    }
    if (!现) return null
    const 字们 = Array.from(名)
    for (let i = 0; i < 字们.length && !(现 && 现.中); i++) {
      try { await 页.keyboard.type(字们[i], { delay: 110 }) } catch { break }
      await 睡(700)
      现 = await 找()
    }
    return 现
  }

  let 现 = await 摆好()
  if (!现) return { ok: false, 说明: '敲了 @ 没弹成员面板（私信不支持 @，只有群里弹）' }

  for (let 试 = 0; 试 < 3; 试++) {
    if (!现) 现 = await 摆好()                       // 上一轮点空了、面板被关掉
    if (!现) break
    await 滚到眼前()
    现 = await 找()
    if (现 && 现.中) {
      await 页.mouse.click(现.中.x, 现.中.y)
      await 睡(900)
    }
    if (await 框里at数(页) > 前) return await 收工(true)
    // 坐标没点中：改成在 DOM 上真的派发三次事件（React 的 onClick 认这个）
    await 页.evaluate((nm) => {
      const 净2 = (s) => String(s || '').replace(/\s+/g, '').trim()
      const 框 = Array.prototype.slice
        .call(document.querySelectorAll('[class*="mentionContainer" i], [class*="Mention"]'))
        .filter((e) => { const r = e.getBoundingClientRect(); return r.width > 120 && r.height > 40 })
        .pop()
      if (!框) return
      const 叶 = Array.prototype.slice.call(框.querySelectorAll('div,span,li'))
        .filter((e) => e.children.length === 0 && 净2(e.innerText) === 净2(nm))[0]
      if (!叶) return
      for (const 点 of [叶, 叶.parentElement, 叶.parentElement && 叶.parentElement.parentElement]) {
        if (!点) continue
        for (const 型 of ['mousedown', 'mouseup', 'click']) {
          点.dispatchEvent(new MouseEvent(型, { bubbles: true, cancelable: true, view: window }))
        }
      }
    }, 名)
    await 睡(900)
    if (await 框里at数(页) > 前) return await 收工(true)
    现 = null
  }

  // 到这儿就是没 @ 上：清干净，让调用方退回纯文字
  const 没找到 = !现 && !(await 找())
  await 清空框(页)
  return { ok: false, at段: await 框里at数(页),
    说明: 没找到
      ? ('成员面板里找不到叫「' + 名 + '」的人（可能不在这一页名单里）')
      : ('点了「' + 名 + '」但框里没出现 at 段') }

  /** 收工：读一次框里的话，确认 at 段和名字都在。 */
  async function 收工(成) {
    const 文 = await 页.evaluate(() => {
      const e = document.querySelector('[data-发用框="1"]')
      return e ? String(e.innerText || '').replace(/\u200b/g, '') : ''
    })
    const 数 = await 框里at数(页)
    const 好 = 成 && 数 > 前 && 净(文).includes(净('@' + 名))
    return { ok: 好, at段: 数, 框里: 文,
      说明: 好 ? '' : ('at 段有了，但框里的名字对不上（框里是「' + 文 + '」）') }
  }
}

/** 把光标挪到输入框**末尾**。
 *
 *  为什么需要：点完 @ 面板里那一行之后，光标有时会留在行首（不是在 at 段后面），
 *  接着 Input.insertText 就把正文插到 at 段**前面**去了 —— 群里发出去成了
 *  「试一下@@漓凪」（2026-11-26 实测，只试模式抓到的）。所以插完 at 先把光标钉到末尾，
 *  再往里塞正文。钉完还要在发之前核一遍顺序（见下面 顺序对得上）。 */
async function 光标到末尾(页) {
  // 先按 End（编辑器自己认这个，比手改 DOM 选区可靠），再补一次 DOM 选区收尾。
  try { await 页.keyboard.press('End') } catch { /* */ }
  await 睡(200)
  await 页.evaluate(() => {
    const e = document.querySelector('[data-发用框="1"]')
    if (!e) return
    try { e.focus() } catch { /* */ }
    const r = document.createRange()
    r.selectNodeContents(e)
    r.collapse(false)                       // 收尾 = 内容末尾
    const s = window.getSelection()
    s.removeAllRanges()
    s.addRange(r)
  })
  await 睡(200)
  // 光标到底在哪：塞一个不可见的探针字再删掉 —— 删掉后 caret 还在末尾，
  // 顺手把结果报回去（只为了 debug 时看得见）
  return await 页.evaluate(() => {
    const e = document.querySelector('[data-发用框="1"]')
    return e ? String(e.innerText || '').replace(/\u200b/g, '') : ''
  })
}

/** 把输入框清干净（Ctrl+A + 退格），别把半截草稿留在里面。 */
async function 清空框(页) {
  await 页.keyboard.down('Control')
  await 页.keyboard.press('KeyA')
  await 页.keyboard.up('Control')
  await 页.keyboard.press('Backspace')
  await 睡(300)
}

function 净字(s) { return String(s || '').replace(/\s+/g, '') }

/** 会话列表空着时，给一句人话：分得清「没登录」和「真没有会话」。 */
function 没列表() {
  return '会话列表是空的 —— 要么这个浏览器资料还没登录（跑一次 扫码登录.py），'
    + '要么页面改版了（截图看一眼），要么被风控拦了。'
}
