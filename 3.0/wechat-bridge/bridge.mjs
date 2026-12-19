import http from 'node:http';
import QRCode from 'qrcode';
import { WechatyBuilder } from 'wechaty';

const PORT = Number.parseInt(process.env.WECHAT_BRIDGE_PORT || '8787', 10);
const TOKEN = (process.env.WECHAT_BRIDGE_TOKEN || '').trim();
const BACKEND_URL = (process.env.WECHAT_BACKEND_URL || '').trim().replace(/\/+$/, '');
const BOT_NAME = process.env.WECHATY_NAME || 'xianyu-personal-wechat';
const PUPPET = process.env.WECHATY_PUPPET || 'wechaty-puppet-wechat4u';
const MAX_BODY_BYTES = 64 * 1024;
const MAX_TEXT_CHARS = 4000;
const MAX_CACHE = 1024;
const CACHE_TTL_MS = 10 * 60 * 1000;

let bot = null;
let loggedIn = false;
let ready = false;
let lastError = null;
let qrImage = '';
let qrAt = 0;
let loginRestarting = false;
const sentCache = new Map();

function errorCode(error) {
  const raw =
    error && typeof error === 'object' && 'name' in error ? String(error.name) : 'error';
  const code = raw.toLowerCase().replace(/[^a-z0-9_]/g, '_').slice(0, 40);
  return code || 'error';
}

function sendJson(res, status, payload) {
  if (res.writableEnded) return;
  const body = JSON.stringify(payload);
  res.writeHead(status, {
    'Content-Type': 'application/json; charset=utf-8',
    'Content-Length': Buffer.byteLength(body),
    'Cache-Control': 'no-store',
  });
  res.end(body);
}

function authorized(req) {
  if (!TOKEN) return true;
  return req.headers.authorization === `Bearer ${TOKEN}`;
}

function readJson(req) {
  return new Promise((resolve, reject) => {
    let total = 0;
    const chunks = [];
    req.on('data', (chunk) => {
      total += chunk.length;
      if (total > MAX_BODY_BYTES) {
        reject(Object.assign(new Error('payload_too_large'), { code: 'payload_too_large' }));
        req.resume();
        return;
      }
      chunks.push(chunk);
    });
    req.on('end', () => {
      if (total > MAX_BODY_BYTES) return;
      try {
        resolve(JSON.parse(Buffer.concat(chunks).toString('utf8')));
      } catch {
        reject(Object.assign(new Error('invalid_json'), { code: 'invalid_json' }));
      }
    });
    req.on('error', () =>
      reject(Object.assign(new Error('read_error'), { code: 'read_error' }))
    );
  });
}

function pruneCache() {
  const now = Date.now();
  for (const [key, value] of sentCache) {
    if (now - value >= CACHE_TTL_MS) sentCache.delete(key);
  }
  while (sentCache.size > MAX_CACHE) {
    sentCache.delete(sentCache.keys().next().value);
  }
}

async function resolveTarget(kind, name) {
  if (!bot) return null;
  if (kind === 'room') {
    const rooms = await bot.Room.findAll();
    for (const room of rooms) {
      if (room.id === name) return room;
      let topic = '';
      try {
        topic = await room.topic();
      } catch {
        /* room may have left; continue */
      }
      if (topic === name) return room;
    }
    return null;
  }
  const contacts = await bot.Contact.findAll();
  for (const contact of contacts) {
    if (contact.id === name) return contact;
    let contactName = '';
    let alias = '';
    try {
      contactName = await contact.name();
    } catch {
      /* contact may be unavailable; continue */
    }
    try {
      alias = await contact.alias();
    } catch {
      /* alias is optional */
    }
    if (contactName === name || alias === name) return contact;
  }
  return null;
}

async function safeText(read, fallback = '') {
  try {
    const value = await read();
    return typeof value === 'string' ? value : fallback;
  } catch {
    return fallback;
  }
}

async function forwardInbound(message) {
  if (!BACKEND_URL || message.self()) return;
  const room = message.room();
  const talker = message.talker();
  if (!talker) return;
  const raw = String(message.text() || '').trim();
  if (!raw) return;
  let mentioned = false;
  if (room) {
    try {
      mentioned = await message.mentionSelf();
    } catch {
      mentioned = false;
    }
  }
  const text = mentioned ? raw.replace(/^(?:@\S+\s*)+/, '').trim() : raw;
  if (!text) return;
  const senderName = await safeText(() => talker.name());
  const senderAlias = await safeText(() => talker.alias());
  const conversationName = room ? await safeText(() => room.topic()) : senderName;
  const headers = { 'Content-Type': 'application/json' };
  if (TOKEN) headers.Authorization = `Bearer ${TOKEN}`;
  const payload = {
    event_id: message.id,
    conversation_kind: room ? 'room' : 'contact',
    conversation_id: room ? room.id : talker.id,
    conversation_name: conversationName,
    conversation_alias: room ? '' : senderAlias,
    sender_id: talker.id,
    sender_name: senderName,
    text,
    mentioned_self: mentioned,
    msg_type: 'text',
  };
  const response = await fetch(`${BACKEND_URL}/api/wechat/events`, {
    method: 'POST',
    headers,
    body: JSON.stringify(payload),
    signal: AbortSignal.timeout(10000),
  });
  if (!response.ok) {
    console.error(`[wechat-bridge] inbound forward failed: http_${response.status}`);
    return;
  }
  let result = null;
  try {
    result = await response.json();
  } catch {
    return;
  }
  if (result && typeof result.reply === 'string' && result.reply.trim()) {
    const target = room || talker;
    try {
      await target.say(result.reply);
    } catch (error) {
      console.error(`[wechat-bridge] reply send failed: ${errorCode(error)}`);
    }
  }
}

async function handleSend(req, res) {
  if (!authorized(req)) {
    return sendJson(res, 401, { ok: false, error: 'unauthorized' });
  }
  if (!loggedIn || !ready) {
    return sendJson(res, 503, { ok: false, error: 'bridge_not_ready' });
  }
  let body;
  try {
    body = await readJson(req);
  } catch (error) {
    const code = error && error.code === 'payload_too_large'
      ? 'payload_too_large'
      : 'invalid_request';
    return sendJson(res, code === 'payload_too_large' ? 413 : 400, {
      ok: false,
      error: code,
    });
  }
  if (!body || typeof body !== 'object') {
    return sendJson(res, 400, { ok: false, error: 'invalid_request' });
  }
  const kind = body.target_kind;
  const target = typeof body.target === 'string' ? body.target.trim() : '';
  const text = typeof body.text === 'string' ? body.text : '';
  const requestId = typeof body.request_id === 'string' ? body.request_id.trim() : '';
  if (
    (kind !== 'room' && kind !== 'contact') ||
    !target ||
    target.length > 128 ||
    !requestId ||
    requestId.length > 128 ||
    !text.trim() ||
    text.length > MAX_TEXT_CHARS
  ) {
    return sendJson(res, 400, { ok: false, error: 'invalid_request' });
  }
  pruneCache();
  if (sentCache.has(requestId)) {
    return sendJson(res, 200, { ok: true, request_id: requestId, deduplicated: true });
  }
  let peer;
  try {
    peer = await resolveTarget(kind, target);
  } catch (error) {
    console.error(`[wechat-bridge] target lookup failed: ${errorCode(error)}`);
    return sendJson(res, 502, { ok: false, error: 'target_lookup_failed' });
  }
  if (!peer) {
    return sendJson(res, 404, { ok: false, error: 'target_not_found' });
  }
  try {
    await peer.say(text);
  } catch (error) {
    console.error(`[wechat-bridge] send failed: ${errorCode(error)}`);
    return sendJson(res, 502, { ok: false, error: 'send_failed' });
  }
  sentCache.set(requestId, Date.now());
  return sendJson(res, 200, { ok: true, request_id: requestId, deduplicated: false });
}

async function restartLoginFlow() {
  if (!bot || loginRestarting) return;
  loginRestarting = true;
  try {
    await bot.stop();
    await bot.start();
  } catch (error) {
    lastError = errorCode(error);
    console.error(`[wechat-bridge] login restart failed: ${lastError}`);
  } finally {
    loginRestarting = false;
  }
}

async function handleLogout(req, res) {
  if (!authorized(req)) {
    return sendJson(res, 401, { ok: false, error: 'unauthorized' });
  }
  const wasLoggedIn = loggedIn;
  if (bot && wasLoggedIn) {
    try {
      await bot.logout();
    } catch (error) {
      console.error(`[wechat-bridge] logout failed: ${errorCode(error)}`);
      return sendJson(res, 502, { ok: false, error: 'logout_failed' });
    }
  }
  loggedIn = false;
  ready = false;
  qrImage = '';
  qrAt = 0;
  lastError = null;
  if (bot && wasLoggedIn) {
    // 退出后重新进入扫码流程，用户无需重启整个桥接进程即可再次登录。
    void restartLoginFlow();
  }
  return sendJson(res, 200, { ok: true, logged_in: false });
}

function loginPage() {
  return `<!doctype html>
<html lang="zh-CN">
<head><meta charset="utf-8"><title>个人微信登录</title></head>
<body style="font-family: sans-serif; padding: 24px; max-width: 420px; margin: auto">
  <h1>个人微信登录</h1>
  <p id="status">正在等待桥接状态…</p>
  <img id="qr" alt="微信登录二维码" style="width: 320px; height: 320px; display: none" />
  <p style="color: #666; font-size: 13px">二维码仅在本机页面显示，不写入日志或仓库。扫码后在手机微信确认登录。</p>
  <script>
    const statusEl = document.getElementById('status');
    const qrEl = document.getElementById('qr');
    async function poll() {
      try {
        const status = await (await fetch('/status')).json();
        if (status.logged_in) {
          statusEl.textContent = '已登录，可以使用个人微信通知。';
          qrEl.style.display = 'none';
          return;
        }
        const qr = await (await fetch('/login/qr')).json();
        if (qr.available) {
          qrEl.src = qr.image;
          qrEl.style.display = 'block';
          statusEl.textContent = '请用手机微信扫描二维码登录。';
        } else {
          qrEl.style.display = 'none';
          statusEl.textContent = '等待二维码或桥接错误：' + (status.error || '无');
        }
      } catch (error) {
        statusEl.textContent = '暂时无法连接桥接进程。';
      }
      setTimeout(poll, 2000);
    }
    poll();
  </script>
</body>
</html>`;
}

async function handleRequest(req, res) {
  const url = new URL(req.url || '/', 'http://127.0.0.1');
  if (req.method === 'GET' && url.pathname === '/status') {
    return sendJson(res, 200, {
      ok: true,
      logged_in: loggedIn,
      ready: ready && loggedIn,
      error: lastError,
      qr_available: Boolean(qrImage) && Date.now() - qrAt < 5 * 60 * 1000,
    });
  }
  if (req.method === 'GET' && url.pathname === '/login') {
    res.writeHead(200, {
      'Content-Type': 'text/html; charset=utf-8',
      'Cache-Control': 'no-store',
    });
    res.end(loginPage());
    return;
  }
  if (req.method === 'GET' && url.pathname === '/login/qr') {
    if (loggedIn || !qrImage || Date.now() - qrAt >= 5 * 60 * 1000) {
      return sendJson(res, 200, { available: false, logged_in: loggedIn });
    }
    return sendJson(res, 200, { available: true, image: qrImage });
  }
  if (req.method === 'POST' && url.pathname === '/send') {
    return handleSend(req, res);
  }
  if (req.method === 'POST' && url.pathname === '/logout') {
    return handleLogout(req, res);
  }
  return sendJson(res, 404, { ok: false, error: 'not_found' });
}

const server = http.createServer((req, res) => {
  void handleRequest(req, res).catch((error) => {
    console.error(`[wechat-bridge] request failed: ${errorCode(error)}`);
    if (!res.headersSent) sendJson(res, 500, { ok: false, error: 'internal_error' });
    else if (!res.writableEnded) res.end();
  });
});

async function startBot() {
  try {
    bot = WechatyBuilder.build({
      name: BOT_NAME,
      puppet: PUPPET,
      puppetOptions: { uos: true },
    });
    bot.on('scan', (qrcode) => {
      void QRCode.toDataURL(qrcode, { width: 360, margin: 2 })
        .then((image) => {
          qrImage = image;
          qrAt = Date.now();
          lastError = null;
        })
        .catch(() => {
          qrImage = '';
          lastError = 'qr_render_failed';
        });
    });
    bot.on('login', () => {
      loggedIn = true;
      ready = true;
      qrImage = '';
      qrAt = 0;
      lastError = null;
      console.log('[wechat-bridge] logged in');
    });
    bot.on('logout', () => {
      loggedIn = false;
      ready = false;
      console.log('[wechat-bridge] logged out');
    });
    bot.on('error', (error) => {
      lastError = errorCode(error);
      console.error(`[wechat-bridge] bot error: ${lastError}`);
    });
    bot.on('message', (message) => {
      void forwardInbound(message).catch((error) => {
        console.error(`[wechat-bridge] inbound error: ${errorCode(error)}`);
      });
    });
    await bot.start();
  } catch (error) {
    lastError = errorCode(error);
    ready = false;
    console.error(`[wechat-bridge] bot start failed: ${lastError}`);
  }
}

if (!Number.isInteger(PORT) || PORT < 1 || PORT > 65535) {
  console.error('[wechat-bridge] WECHAT_BRIDGE_PORT is invalid');
  process.exit(1);
}

server.listen(PORT, '127.0.0.1', () => {
  console.log(`[wechat-bridge] listening on http://127.0.0.1:${PORT}`);
  void startBot();
});

async function shutdown() {
  try {
    if (bot) await bot.stop();
  } catch {
    /* best effort */
  }
  server.close(() => process.exit(0));
  setTimeout(() => process.exit(0), 3000).unref();
}

process.once('SIGINT', () => void shutdown());
process.once('SIGTERM', () => void shutdown());
