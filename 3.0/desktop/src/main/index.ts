import { existsSync } from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import { app, BrowserWindow, ipcMain, net, protocol, safeStorage, shell } from 'electron';
import type { XianyuLoginResponse } from '../shared/api';
import { IPC_CHANNELS, type BackendStatus, type IpcResult } from '../shared/ipc';
import { AuthManager } from './auth';
import { BackendManager, DEFAULT_BACKEND_OPTIONS } from './backend';
import { ConfigStore } from './configStore';
import { makeTrustedSenderCheck, registerIpcHandlers } from './ipc';
import { createNodeBackendDeps } from './nodeProcess';
import { backendUrl, isBackendPath, resolveRendererFile } from './protocol';
import { testQqConnection } from './qqTest';
import { ensurePackagedDataPaths, resolveBackendLaunchSpec } from './runtimePaths';
import {
  resolveWechatBridgeDir,
  resolveWechatBridgeLaunch,
} from './wechatBridgeLaunch';
import { WechatBridgeManager } from './wechatBridgeManager';
import { createNodeWechatBridgeDeps } from './wechatBridgeNode';
import { buildWechatLoginUrl } from './wechatLogin';
import { extractXianyuCookieString } from './xianyuCookies';

const devServerUrl = process.env.ELECTRON_RENDERER_URL;
const isTrustedSender = makeTrustedSenderCheck(devServerUrl);

protocol.registerSchemesAsPrivileged([
  { scheme: 'app', privileges: { standard: true, secure: true, supportFetchAPI: true } },
]);

function resolvePort(): number {
  const port = Number(process.env.BACKEND_PORT ?? '10086');
  return Number.isInteger(port) && port > 0 && port < 65536 ? port : 10086;
}

function resolveServiceDir(): string {
  return process.env.XIANYU_SERVICE_DIR ?? path.resolve(app.getAppPath(), '..', 'service');
}

const port = resolvePort();
let mainWindow: BrowserWindow | null = null;
let backend: BackendManager | null = null;
let wechatBridge: WechatBridgeManager | null = null;
let logFile = '';

function createWindow(): BrowserWindow {
  const iconPath = path.join(app.getAppPath(), 'build', 'icon.png');
  const win = new BrowserWindow({
    width: 1280,
    height: 820,
    minWidth: 960,
    minHeight: 600,
    title: '闲鱼客服助手',
    icon: existsSync(iconPath) ? iconPath : undefined,
    show: false,
    webPreferences: {
      preload: path.join(__dirname, '../preload/index.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      webSecurity: true,
    },
  });
  win.once('ready-to-show', () => win.show());
  // 禁止打开新窗口、禁止导航到外部页面
  win.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
  win.webContents.on('will-navigate', (event, url) => {
    if (!isTrustedSender(url)) event.preventDefault();
  });
  if (devServerUrl) {
    void win.loadURL(devServerUrl);
  } else {
    void win.loadURL('app://desktop/index.html');
  }
  return win;
}

function registerAppProtocol(): void {
  const rendererRoot = path.join(__dirname, '../renderer');
  protocol.handle('app', async (request) => {
    const url = new URL(request.url);
    if (url.host !== 'desktop') return new Response(null, { status: 404 });
    if (isBackendPath(url.pathname)) {
      // 生产态：/api 与 /healthz 转发到本机后端，渲染进程始终同源请求
      const init: RequestInit & { duplex?: 'half' } = {
        method: request.method,
        headers: request.headers,
      };
      if (request.method !== 'GET' && request.method !== 'HEAD') {
        init.body = request.body;
        init.duplex = 'half';
      }
      try {
        return await net.fetch(backendUrl(port, url.pathname, url.search), init);
      } catch {
        return new Response(null, { status: 502 });
      }
    }
    const file = resolveRendererFile(rendererRoot, url.pathname);
    if (!file || !existsSync(file)) return new Response(null, { status: 404 });
    return net.fetch(pathToFileURL(file).toString());
  });
}

function broadcast(status: BackendStatus): void {
  mainWindow?.webContents.send(IPC_CHANNELS.backendStatusChanged, status);
}

/**
 * 弹出独立闲鱼网页登录窗口（内存临时 partition）：用户扫码后自动提取 unb + _m_h5_tk，
 * 直接由主进程 POST 给本地后端 `/api/xianyu/login` 校验并写入系统钥匙串，Cookie 绝不经过渲染进程。
 */
function openXianyuLoginWindow(): Promise<IpcResult<XianyuLoginResponse>> {
  return new Promise((resolve) => {
    let settled = false;
    let checking = false;
    let lastSubmittedCookie = '';
    const finish = (result: IpcResult<XianyuLoginResponse>): void => {
      if (settled) return;
      settled = true;
      clearInterval(timer);
      if (!loginWin.isDestroyed()) loginWin.close();
      resolve(result);
    };

    const loginWin = new BrowserWindow({
      width: 1020,
      height: 760,
      parent: mainWindow ?? undefined,
      title: '闲鱼网页版登录（扫码成功后将自动关闭并保存）',
      autoHideMenuBar: true,
      webPreferences: {
        partition: `xianyu-login-${Date.now()}`,
        contextIsolation: true,
        nodeIntegration: false,
        sandbox: true,
      },
    });

    const tryCapture = async (): Promise<void> => {
      if (settled || checking || loginWin.isDestroyed()) return;
      checking = true;
      try {
        // 直接按发往闲鱼 mtop 接口的 URL 取 Cookie，避免被 .taobao.com 同名 _m_h5_tk 污染
        const cookies = await loginWin.webContents.session.cookies.get({
          url: 'https://h5api.m.goofish.com/',
        });
        const cookieString = extractXianyuCookieString(cookies);
        if (!cookieString || cookieString === lastSubmittedCookie) return;
        lastSubmittedCookie = cookieString;

        if (!loginWin.isDestroyed()) {
          loginWin.setTitle('已检测到闲鱼登录态，正在校验并写入钥匙串…');
        }
        const response = await net.fetch(backendUrl(port, '/api/xianyu/login', ''), {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ cookie: cookieString }),
        });
        if (!response.ok) {
          if (!loginWin.isDestroyed()) {
            loginWin.setTitle('本地后端校验异常，请刷新页面重试或手动粘贴 Cookie');
          }
          return;
        }
        const data = (await response.json()) as XianyuLoginResponse;
        if (data.ok) {
          finish({ ok: true, data });
        } else if (!loginWin.isDestroyed()) {
          loginWin.setTitle(
            `校验未通过：${data.message || '请刷新或点开「消息」页后重试'}`,
          );
        }
      } catch {
        // 登录未完成或后端暂不可达时继续等待用户操作
      } finally {
        checking = false;
      }
    };

    const timer = setInterval(() => void tryCapture(), 1500);
    loginWin.webContents.on('did-finish-load', () => void tryCapture());
    loginWin.on('closed', () => {
      if (!settled) finish({ ok: false, code: 'login_cancelled' });
    });

    // 直接打开闲鱼消息页，扫码登录后会立即触发 h5api.m.goofish.com 下发有效 _m_h5_tk
    void loginWin.loadURL('https://www.goofish.com/im');
  });
}

async function bootstrap(): Promise<void> {
  registerAppProtocol();
  const userDataDir = app.getPath('userData');
  logFile = path.join(userDataDir, 'logs', 'backend.log');

  const configStore = new ConfigStore(userDataDir, safeStorage);
  const auth = new AuthManager(configStore);
  const wechatBridgeDir = resolveWechatBridgeDir({
    isPackaged: app.isPackaged,
    resourcesPath: process.resourcesPath,
    appPath: app.getAppPath(),
    override: process.env.XIANYU_WECHAT_BRIDGE_DIR,
  });
  const bridgeManager = new WechatBridgeManager(
    createNodeWechatBridgeDeps(() => {
      const cfg = configStore.readConfig();
      const token = configStore.getWechatBridgeToken();
      if (!token) return null;
      return resolveWechatBridgeLaunch({
        bridgeDir: wechatBridgeDir,
        userDataDir,
        execPath: process.execPath,
        bridgeUrl: cfg.wechatBridgeUrl,
        token,
        backendPort: port,
      });
    }, path.join(userDataDir, 'logs', 'wechat-bridge.log')),
  );
  wechatBridge = bridgeManager;
  const packagedEnv = app.isPackaged
    ? ensurePackagedDataPaths({ userDataDir, resourcesPath: process.resourcesPath })
    : {};

  backend = new BackendManager(
    createNodeBackendDeps(
      (targetPort) =>
        resolveBackendLaunchSpec({
          isPackaged: app.isPackaged,
          resourcesPath: process.resourcesPath,
          serviceDir: resolveServiceDir(),
          port: targetPort,
        }),
      logFile,
      () => ({ ...packagedEnv, ...configStore.toBackendEnv() }),
    ),
    { port, ...DEFAULT_BACKEND_OPTIONS },
  );
  const manager = backend;
  manager.onChange(broadcast);

  registerIpcHandlers(
    ipcMain,
    {
      [IPC_CHANNELS.backendGetStatus]: async () => ({ ok: true, data: manager.getStatus() }),
      [IPC_CHANNELS.backendRestart]: async () => ({ ok: true, data: await manager.restart() }),
      [IPC_CHANNELS.backendOpenLog]: async () => {
        if (!existsSync(logFile)) return { ok: false, code: 'log_unavailable' };
        const error = await shell.openPath(logFile);
        return error ? { ok: false, code: 'log_unavailable' } : { ok: true, data: null };
      },
      [IPC_CHANNELS.authGetStatus]: async () => ({ ok: true, data: auth.getStatus() }),
      [IPC_CHANNELS.authSetup]: async (password) => auth.setup(password),
      [IPC_CHANNELS.authVerify]: async (password) => auth.verify(password),
      [IPC_CHANNELS.authChangePassword]: async (token, currentPassword, newPassword) =>
        auth.changePassword(token, currentPassword, newPassword),
      [IPC_CHANNELS.authLogout]: async (token) => {
        auth.logout(token);
        return { ok: true, data: null };
      },
      [IPC_CHANNELS.configRead]: async (token) => {
        if (!auth.validateToken(token)) return { ok: false, code: 'unauthorized' };
        return { ok: true, data: configStore.readSnapshot() };
      },
      [IPC_CHANNELS.configSave]: async (token, payload) => {
        if (!auth.validateToken(token)) return { ok: false, code: 'unauthorized' };
        return { ok: true, data: configStore.save(payload) };
      },
      [IPC_CHANNELS.configTestQq]: async (token, request) => {
        if (!auth.validateToken(token)) return { ok: false, code: 'unauthorized' };
        const saved = configStore.readConfig();
        const appId = request?.appId?.trim() || saved.qqBotAppId;
        const secret = request?.secret?.trim() || configStore.getQqBotSecret();
        const tokenUrl = request?.tokenUrl?.trim() || saved.qqTokenUrl;
        const result = await testQqConnection({ appId, secret, tokenUrl });
        return { ok: true, data: result };
      },
      [IPC_CHANNELS.xianyuOpenLogin]: async () => openXianyuLoginWindow(),
      [IPC_CHANNELS.wechatOpenLogin]: async (token) => {
        if (!auth.validateToken(token)) return { ok: false, code: 'unauthorized' };
        const loginUrl = buildWechatLoginUrl(configStore.readConfig().wechatBridgeUrl);
        if (!loginUrl) return { ok: false, code: 'wechat_bridge_unavailable' };
        await shell.openExternal(loginUrl);
        return { ok: true, data: null };
      },
      [IPC_CHANNELS.wechatBridgeStatus]: async (token) => {
        if (!auth.validateToken(token)) return { ok: false, code: 'unauthorized' };
        return { ok: true, data: bridgeManager.getStatus() };
      },
      [IPC_CHANNELS.wechatBridgeStart]: async (token) => {
        if (!auth.validateToken(token)) return { ok: false, code: 'unauthorized' };
        return { ok: true, data: await bridgeManager.start() };
      },
      [IPC_CHANNELS.wechatBridgeStop]: async (token) => {
        if (!auth.validateToken(token)) return { ok: false, code: 'unauthorized' };
        return { ok: true, data: await bridgeManager.stop() };
      },
    },
    isTrustedSender,
    (channel, error) => console.error(`[ipc] ${channel} 失败`, error),
  );

  mainWindow = createWindow();
  mainWindow.on('closed', () => {
    mainWindow = null;
  });
  void manager.start();
  // 外部模式下定期探活，外部后端退出时及时提示
  setInterval(() => void manager.recheckExternal(), 5000);
}

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on('second-instance', () => {
    if (mainWindow) {
      if (mainWindow.isMinimized()) mainWindow.restore();
      mainWindow.focus();
    }
  });

  void app.whenReady().then(bootstrap);

  app.on('window-all-closed', () => {
    app.quit();
  });

  let quitting = false;
  app.on('before-quit', (event) => {
    if (quitting || !backend) return;
    quitting = true;
    event.preventDefault();
    void Promise.allSettled([
      backend.stop(),
      wechatBridge ? wechatBridge.stop() : Promise.resolve(),
    ]).finally(() => app.quit());
  });
}
