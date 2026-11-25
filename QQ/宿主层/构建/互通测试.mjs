// 互通测试：用 SnowLuma 官方 QqHookClient 直连自研载荷
import { QqHookClient } from './qq-hook-client.js';

const pid = Number(process.argv[2]);
if (!pid) { console.error('用法: node 互通测试.mjs <pid>'); process.exit(2); }

const client = new QqHookClient(pid, { ackTimeoutMs: 3000, replyTimeoutMs: 5000 });
client.on('loginState', s => console.log('  [事件] loginState', s));
client.on('packet', p => console.log('  [事件] recvPacket seq=%d cmd=%s uin=%s body=%d字节', p.seq, p.cmd, p.uin, p.body.length));
client.on('error', e => console.log('  [事件] error', e.message));

let pass = 0, fail = 0;
const check = (name, ok, extra = '') => {
  console.log(`${ok ? '✓' : '✗'} ${name}${extra ? '  ' + extra : ''}`);
  ok ? pass++ : fail++;
};

try {
  console.log('— 连接两条通道 —');
  const { control, recv } = await client.connectAll({ recv: true });
  check('control hello', control && control.pid === pid, `pid=${control?.pid}`);
  check('control 标记 recvPipe=false', control?.recvPipe === false);
  check('recv hello', recv && recv.pid === pid);
  check('recv 标记 recvPipe=true', recv?.recvPipe === true);
  check('hello.msg 为管道路径', typeof control?.pipeName === 'string' && control.pipeName.includes(`mojo.${pid}.control`), control?.pipeName);

  console.log('— 登录态 —');
  const st = client.getLoginState();
  check('拿到 loginState', typeof st.loggedIn === 'boolean', JSON.stringify({ loggedIn: st.loggedIn, uin: st.uin }));

  console.log('— 发包（ack + reply 链路）—');
  const t0 = Date.now();
  const reply = await client.send('Test.Cmd', Buffer.from('hello-body'), { wantReply: true });
  const ms = Date.now() - t0;
  check('收到 sendReply', typeof reply === 'object' && 'error' in reply, `error=${reply.error} msg="${reply.message}" 耗时${ms}ms`);
  check('内核未实现时错误码非 0', reply.error !== 0, `error=${reply.error}`);

  console.log('— 不等待回包 —');
  const r2 = await client.sendNoReply('Test.Cmd', Buffer.from('x'));
  check('sendNoReply 返回 requestId', typeof r2.requestId === 'number', `requestId=${r2.requestId}`);

  console.log('— 并发 8 包 —');
  const many = await client.sendMany(Array.from({ length: 8 }, (_, i) => ({ cmd: `Test.Cmd${i}`, body: Buffer.from([i]) })));
  check('sendMany 全部返回', many.length === 8 && many.every(r => 'error' in r));
} catch (e) {
  console.log('✗ 异常：' + e.message);
  fail++;
} finally {
  client.close();
  console.log(`\n结果：通过 ${pass}，失败 ${fail}`);
  process.exit(fail ? 1 : 0);
}
