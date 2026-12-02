import { createRequire } from 'node:module'
import { 启动选项 } from '../协议层/找浏览器.mjs'
const 排=()=>{for(const c of [process.env.DOUYIN_PUPPETEER, process.env.HOME+'/.local/share/布局自检/node_modules/puppeteer'].filter(Boolean)){try{return createRequire(import.meta.url)(c)}catch{}}}
const p=排(); const 睡=(ms)=>new Promise(r=>setTimeout(r,ms))
const {参,挑了}=启动选项({headless:true, 资料目录:"/home/Rinagi/Downloads/Bot/连接/账号/抖音/3911427406435783/浏览器资料"})
const b=await p.launch(参); const 页=(await b.pages())[0]||await b.newPage()
await 页.setUserAgent?.('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36')
await 页.goto('https://www.douyin.com/', {waitUntil:'domcontentloaded', timeout:60000}); await 睡(4000)
const Q='device_platform=webapp&aid=6383&channel=channel_pc_web&pc_client_type=1&version_code=190500&version_name=19.5.0&cookie_enabled=true&screen_width=1920&screen_height=1080&browser_language=zh-CN&browser_platform=Win32&browser_name=Chrome&browser_version=130.0.0.0&engine_name=Blink&engine_version=130.0.0.0&os_name=Windows&os_version=10&platform=PC'
const a=await 页.evaluate(async(q)=>{try{const r=await fetch('/aweme/v1/web/user/profile/self/?'+q,{credentials:'include'});const j=await r.json();return {status_code:j.status_code,昵称:j.user&&j.user.nickname,uid:j.user&&j.user.uid}}catch(e){return {错:String(e).slice(0,100)}}},Q)
const ck=await b.cookies('https://www.douyin.com/')
console.log(JSON.stringify({浏览器:挑了.说明, 带参:a, sessionid在:ck.some(c=>c.name==='sessionid')},null,1))
await b.close()
