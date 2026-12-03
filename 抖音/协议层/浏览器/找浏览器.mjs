#!/usr/bin/env node
/**
 * 找浏览器.mjs —— 抖音这几步（扫码登录 / 发私信 / 认人）该用哪个浏览器
 *
 * 用户的话（2026-11-26）：「你有病啊，一直开谷歌浏览器，有系统浏览器不用用谷歌浏览器」
 *
 * 说得对。之前两份脚本都直接 `puppeteer.launch()`，而那等于**让 puppeteer 去下载并起动
 * 它自己那份 Chromium**（`~/.cache/puppeteer/chrome/…`）—— 机器上明明已经有系统浏览器
 * （deepin 自带的 `org.deepin.browser`，Chromium 147），却还要多开一个「谷歌浏览器」的窗口，
 * 既多一份几百兆的东西，指纹也跟用户平时上网那台不一样。
 *
 * 所以规矩定成：**先用系统浏览器，找不到才退到 puppeteer 自带那份**，
 * 而且退的时候在返回里说清楚用的是哪个 —— 不闷着换掉。
 *
 * 这台机器上系统浏览器是 linglong（玲珑）装的，真实路径在
 * `/var/lib/linglong/layers/<哈希>/files/share/browser/browser`，
 * `/opt/apps/org.deepin.browser/…` 只是它沙箱里的视图（宿主机上没有这个目录）。
 * 玲珑层是按版本分开的哈希目录，所以这里按 mtime 挑最新那个 —— 升级之后不用改代码。
 */

import { existsSync, readdirSync, statSync } from 'node:fs'
import { join } from 'node:path'

/** 玲珑装的那几个版本里挑最新的一份。 */
function 玲珑的浏览器() {
  const 根 = '/var/lib/linglong/layers'
  let 层们 = []
  try {
    层们 = readdirSync(根).map((n) => join(根, n)).filter((p) => {
      try { return statSync(p).isDirectory() } catch { return false }
    })
  } catch { return [] }
  const 有浏览器的 = []
  for (const 层 of 层们) {
    const 可执行 = join(层, 'files/share/browser/browser')
    if (!existsSync(可执行)) continue
    let 时 = 0
    try { 时 = statSync(可执行).mtimeMs } catch { 时 = 0 }
    有浏览器的.push({ 可执行, 时 })
  }
  有浏览器的.sort((a, b) => b.时 - a.时)
  return 有浏览器的.map((x) => x.可执行)
}

/** 系统里所有「能当浏览器用」的可执行文件，按优先级排。 */
export function 候选们() {
  return [
    // deepin 自带（玲珑装的，先挑最新的那一层）
    ...玲珑的浏览器(),
    // 非玲珑装的 deepin/browser 包
    '/opt/apps/org.deepin.browser/files/share/browser/browser',
    // 常见 Chromium 系
    '/usr/bin/deepin-browser',
    '/usr/bin/google-chrome',
    '/usr/bin/google-chrome-stable',
    '/usr/bin/chromium',
    '/usr/bin/chromium-browser',
    '/usr/bin/microsoft-edge',
    '/usr/bin/microsoft-edge-stable',
    '/usr/bin/brave-browser',
    '/opt/google/chrome/chrome',
    '/snap/bin/chromium',
  ]
}

/**
 * 挑一个浏览器。返回 `{ 路径, 说明 }`：
 *   · 路径 空串 = 没有系统浏览器，交给 puppeteer 用它自带那份（说明里会写出来）
 *   · 环境变量 `DOUYIN_BROWSER` 优先级最高（人想指定别的就设它）
 */
export function 找浏览器() {
  const 指定 = String(process.env.DOUYIN_BROWSER || '').trim()
  if (指定) {
    return existsSync(指定)
      ? { 路径: 指定, 说明: '按 DOUYIN_BROWSER 指定的' }
      : { 路径: '', 说明: 'DOUYIN_BROWSER 指的路径不存在：' + 指定 + '（退回 puppeteer 自带那份）' }
  }
  for (const 路 of 候选们()) {
    try {
      if (existsSync(路) && statSync(路).isFile()) {
        return { 路径: 路, 说明: '系统浏览器' }
      }
    } catch { /* 下一个 */ }
  }
  return { 路径: '', 说明: '没找到系统浏览器，退回 puppeteer 自带那份' }
}

/**
 * 起浏览器时要塞给 puppeteer 的那几格。`headless` 由调用方决定
 * （扫码那一次要能看见窗口，发私信/认人不需要）。
 *
 * 为什么带 `--no-sandbox`：玲珑装的那份浏览器在沙箱外面跑时，它自带的
 * `browser-sandbox` 常常起不来（报 setuid/SuidSandbox 一类），加这个就稳。
 * 这是**本机自己用、跑的是自己的 profile**，不是容器里跑别人的网页，风险可接受。
 */
export function 启动选项({ headless, 资料目录, 宽 = 1440, 高 = 900 }) {
  const 挑了 = 找浏览器()
  const 参 = {
    headless: !!headless,
    defaultViewport: headless ? { width: 宽, height: 高 } : null,
    userDataDir: 资料目录,
    args: ['--no-first-run', '--no-default-browser-check',
      '--no-sandbox',
      '--disable-blink-features=AutomationControlled',
      '--disable-dev-shm-usage',
      /* 抖音走 IPv6 会被中途掐断（TLS unexpected eof），IPv4 正常 —— 强制只走 IPv4
         （2026-12-03 抖音扫码「net::ERR_CONNECTION_CLOSED」根因）。 */
      '--disable-ipv6',
      '--enable-features=HappyEyeballsV3'],
  }
  if (!headless) 参.args.unshift('--start-maximized')
  if (挑了.路径) 参.executablePath = 挑了.路径
  return { 参, 挑了 }
}
