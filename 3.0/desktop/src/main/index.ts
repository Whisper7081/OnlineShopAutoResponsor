import { existsSync } from 'node:fs';
import { randomBytes } from 'node:crypto';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import { app, BrowserWindow, ipcMain, net, protocol, safeStorage, shell } from 'electron';
import type { XianyuLoginResponse } from '../shared/api';
import type { FetchProviderModelsRequest } from '../shared/config';
import { IPC_CHANNELS, type BackendStatus, type IpcResult } from '../shared/ipc';
import { saveAdapterField } from './adapterFieldSave';
import { AuthManager } from './auth';
import { BackendManager, DEFAULT_BACKEND_OPTIONS } from './backend';
import { ConfigStore } from './configStore';
import { makeTrustedSenderCheck, registerIpcHandlers } from './ipc';
import { createNodeBackendDeps } from './nodeProcess';
import { backendUrl, canForwardBackend, isBackendPath, resolveRendererFile, withApiToken } from './protocol';
import { testQqConnection } from './qqTest';
import { fetchProviderModels } from './providerModels';
import { ensurePackagedDataPaths, resolveBackendLaunchSpec } from './runtimePaths';
import { captureXianyuCookieString } from './xianyuCookies';

//: 本地 API token：默认每次应用启动随机生成；外部后端模式可由主进程环境变量注入同一 token。
const localApiToken = process.env.LOCAL_API_TOKEN?.trim() || randomBytes(32).toString('hex');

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

function registerAppProtocol(isUnlocked: () => boolean): void {
  const rendererRoot = path.join(__dirname, '../renderer');
  protocol.handle('app', async (request) => {
    const url = new URL(request.url);
    if (url.host !== 'desktop') return new Response(null, { status: 404 });
    if (isBackendPath(url.pathname)) {
      if (!canForwardBackend(url.pathname, isUnlocked())) {
        return new Response(null, { status: 401 });
      }
      // 生产态：/api 与 /healthz 转发到本机后端，渲染进程始终同源请求
      const init: RequestInit & { duplex?: 'half' } = {
        method: request.method,
        headers: request.headers,
        signal: request.signal,
      };
      if (request.method !== 'GET' && request.method !== 'HEAD') {
        init.body = request.body;
        init.duplex = 'half';
      }
      try {
        return await net.fetch(
          backendUrl(port, url.pathname, url.search),
          withApiToken(init, localApiToken),
        );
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
        const cookieString = await captureXianyuCookieString(loginWin.webContents.session.cookies);
        if (settled || loginWin.isDestroyed()) return;
        if (!cookieString || cookieString === lastSubmittedCookie) return;
        lastSubmittedCookie = cookieString;

        if (!loginWin.isDestroyed()) {
          loginWin.setTitle('已检测到闲鱼登录态，正在校验并写入钥匙串…');
        }
        const response = await net.fetch(
          backendUrl(port, '/api/xianyu/login', ''),
          withApiToken(
            {
              method: 'POST',
              redirect: 'error',
              signal: AbortSignal.timeout(25_000),
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ cookie: cookieString }),
            },
            localApiToken,
          ),
        );
        if (settled || loginWin.isDestroyed()) return;
        if (!response.ok) {
          lastSubmittedCookie = '';
          if (!loginWin.isDestroyed()) {
            loginWin.setTitle('本地后端校验异常，请重新打开扫码窗口');
          }
          return;
        }
        const data = (await response.json()) as XianyuLoginResponse;
        if (settled || loginWin.isDestroyed()) return;
        if (data.ok) {
          const { unb_masked, channel_reconnected, saved_at, expires_at } = data;
          finish({
            ok: true,
            data: {
              ok: true,
              message: '扫码登录成功，已保存至系统钥匙串',
              unb_masked,
              channel_reconnected,
              saved_at,
              expires_at,
            },
          });
        } else if (!loginWin.isDestroyed()) {
          loginWin.setTitle(
            `校验未通过：${data.message || '请刷新或点开「消息」页后重试'}`,
          );
        }
      } catch {
        if (!loginWin.isDestroyed()) loginWin.setTitle('暂时无法校验，请稍后重试');
        lastSubmittedCookie = '';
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
  const userDataDir = app.getPath('userData');
  logFile = path.join(userDataDir, 'logs', 'backend.log');

  const configStore = new ConfigStore(userDataDir, safeStorage);
  const auth = new AuthManager(configStore);
  registerAppProtocol(() => auth.isUnlocked());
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
      () => ({
        ...packagedEnv,
        ...configStore.toBackendEnv(),
        LOCAL_API_TOKEN: localApiToken,
        // 开发态走 Vite 代理（未改构建配置注入 token）：仅在 dev 关闭本地 API 鉴权；
        // 打包态始终启用 token 鉴权（app:// 代理负责注入 X-API-Token）。
        ...(devServerUrl ? { LOCAL_API_AUTH_ENABLED: 'false' } : {}),
      }),
    ),
    { port, ...DEFAULT_BACKEND_OPTIONS },
  );
  const manager = backend;
  manager.onChange(broadcast);

  const setAdapterField = async (
    token: string,
    instanceId: string,
    fieldKey: string,
    value: string,
  ) =>
    saveAdapterField(
      {
        store: configStore,
      },
      { authorized: auth.validateToken(token), instanceId, fieldKey, value },
    );

  const fetchModelsForProvider = async (
    token: string,
    request: FetchProviderModelsRequest,
  ) => {
    if (!auth.validateToken(token)) {
      return { ok: false as const, code: 'unauthorized' as const };
    }
    const draftKey = request.apiKey?.trim() ?? '';
    // 已保存的 Key 只能发往已保存配置中的同一 base_url；换了主机必须提供草稿 Key。
    const apiKeyEnv = request.apiKeyEnv ?? '';
    const canUseSaved = configStore.hasProviderKeyFor(apiKeyEnv, request.baseUrl);
    const apiKey = draftKey || (canUseSaved ? configStore.getProviderApiKey(apiKeyEnv) : '');
    if (!apiKey) {
      return {
        ok: true as const,
        data: {
          ok: false,
          models: [],
          message: '该地址与已保存的供应商配置不一致，请先填写 API Key 再获取模型',
        },
      };
    }
    const result = await fetchProviderModels({
      baseUrl: request.baseUrl,
      apiKey,
      apiKeyEnv: request.apiKeyEnv,
    });
    return { ok: true as const, data: result };
  };

  registerIpcHandlers(
    ipcMain,
    {
      [IPC_CHANNELS.backendGetStatus]: async () => ({ ok: true, data: manager.getStatus() }),
      [IPC_CHANNELS.backendRestart]: async () => auth.isUnlocked()
        ? { ok: true, data: await manager.restart() }
        : { ok: false, code: 'unauthorized' },
      [IPC_CHANNELS.backendOpenLog]: async () => {
        if (!auth.isUnlocked()) return { ok: false, code: 'unauthorized' };
        if (!existsSync(logFile)) return { ok: false, code: 'log_unavailable' };
        const error = await shell.openPath(logFile);
        return error ? { ok: false, code: 'log_unavailable' } : { ok: true, data: null };
      },
      [IPC_CHANNELS.authGetStatus]: async () => ({ ok: true, data: auth.getStatus() }),
      [IPC_CHANNELS.authSetup]: async (password, recoveryQuestion, recoveryAnswer) =>
        auth.setup(password, recoveryQuestion, recoveryAnswer),
      [IPC_CHANNELS.authVerify]: async (password) => auth.verify(password),
      [IPC_CHANNELS.authAutoLogin]: async () => auth.autoLogin(),
      [IPC_CHANNELS.authRememberDevice]: async (token) => auth.rememberDevice(token),
      [IPC_CHANNELS.authForgetDevice]: async (token) => auth.forgetDevice(token),
      [IPC_CHANNELS.authRecover]: async (answer, newPassword) => auth.recover(answer, newPassword),
      [IPC_CHANNELS.authSetRecovery]: async (token, recoveryQuestion, recoveryAnswer) =>
        auth.setRecovery(token, recoveryQuestion, recoveryAnswer),
      [IPC_CHANNELS.configSetAdapterField]: async (token, instanceId, fieldKey, value) =>
        setAdapterField(token, instanceId, fieldKey, value),
      [IPC_CHANNELS.configFetchProviderModels]: async (token, request) =>
        fetchModelsForProvider(token, request),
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
        const tokenUrl = request?.tokenUrl?.trim() || saved.qqTokenUrl;
        // 已保存的 QQ Secret 只允许发往已保存的 token URL；换地址必须提供草稿 Secret。
        const urlUnchanged = tokenUrl === saved.qqTokenUrl;
        const secret =
          request?.secret?.trim() || (urlUnchanged ? configStore.getQqBotSecret() : '');
        if (!secret) {
          return {
            ok: true,
            data: {
              connected: false,
              message: '该鉴权地址与已保存的 QQ 配置不一致，请先填写 AppSecret 再测试',
            },
          };
        }
        const result = await testQqConnection({ appId, secret, tokenUrl });
        return { ok: true, data: result };
      },
      [IPC_CHANNELS.xianyuOpenLogin]: async () => auth.isUnlocked()
        ? openXianyuLoginWindow()
        : { ok: false, code: 'unauthorized' },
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
    ]).finally(() => app.quit());
  });
}
