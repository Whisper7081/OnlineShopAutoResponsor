import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react';
import type {
  ProvidersResponse,
  QqStatusResponse,
  WechatStatusResponse,
  WecomStatusResponse,
} from '../../shared/api';
import {
  DEFAULT_APP_CONFIG,
  type AppConfig,
  type AuthSession,
  type SecretStatus,
  type SessionBackendOption,
  type XianyuBackendOption,
} from '../../shared/config';
import type { WechatBridgeProcessStatus } from '../../shared/ipc';
import { getDesktopAPI } from '../api/desktop';
import { ipcErrorMessage, toUserMessage } from '../api/errors';
import {
  getLlmProviders,
  getQqStatus,
  getWechatStatus,
  getWecomStatus,
  logoutWechat,
  switchLlmProvider,
} from '../api/settings';
import ConfirmDialog from '../components/ConfirmDialog';
import PasswordGate from '../components/PasswordGate';
import WechatSettingsForm, { type WechatSecretInputs } from '../components/WechatSettingsForm';
import WecomSettingsForm, { type WecomSecretInputs } from '../components/WecomSettingsForm';
import { toast } from '../stores/toastStore';
import { cn } from '../utils/format';

type SettingsTab = 'llm' | 'qq' | 'wecom' | 'wechat' | 'general' | 'security';
type SaveMode = 'save' | 'save-and-restart' | null;

const TABS: Array<{ id: SettingsTab; label: string }> = [
  { id: 'llm', label: 'LLM 配置' },
  { id: 'qq', label: 'QQ Bot 配置' },
  { id: 'wecom', label: '企业微信 Bot 配置' },
  { id: 'wechat', label: '个人微信配置' },
  { id: 'general', label: '通用配置' },
  { id: 'security', label: '安全' },
];

const EMPTY_WECOM_SECRET_INPUTS: WecomSecretInputs = {
  botSecret: '',
  webhookUrl: '',
  callbackToken: '',
  callbackEncodingAesKey: '',
};

const EMPTY_WECHAT_SECRET_INPUTS: WechatSecretInputs = {
  bridgeToken: '',
  notifyTargets: '',
  adminUserIds: '',
};

type ProviderKeyField = { name: string; envName: string; model: string };

function parseProviderKeyFields(raw: string): ProviderKeyField[] {
  if (!raw.trim()) return [];
  try {
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    const seen = new Set<string>();
    const fields: ProviderKeyField[] = [];
    for (const item of parsed) {
      if (typeof item !== 'object' || item === null) continue;
      const record = item as Record<string, unknown>;
      const name = typeof record.name === 'string' ? record.name.trim() : '';
      const envName = typeof record.api_key_env === 'string' ? record.api_key_env.trim() : '';
      const model = typeof record.model === 'string' ? record.model.trim() : '';
      if (!name || !envName || seen.has(envName)) continue;
      seen.add(envName);
      fields.push({ name, envName, model });
    }
    return fields;
  } catch {
    return [];
  }
}

/** 窗口失焦超过 10 分钟清空 token 回到密码门（AGENTS.md §11.6） */
export const BLUR_LOCK_MS = 10 * 60 * 1000;

export default function SettingsPage() {
  const api = getDesktopAPI();
  // session token 仅存 React state，禁止写入 Zustand / localStorage / sessionStorage
  const [session, setSession] = useState<AuthSession | null>(null);
  const [activeTab, setActiveTab] = useState<SettingsTab>('llm');
  const [config, setConfig] = useState<AppConfig>(DEFAULT_APP_CONFIG);
  const [secrets, setSecrets] = useState<SecretStatus>({
    llmApiKeyConfigured: false,
    qqBotSecretConfigured: false,
    wecomBotSecretConfigured: false,
    wecomWebhookUrlConfigured: false,
    wecomCallbackTokenConfigured: false,
    wecomCallbackEncodingAesKeyConfigured: false,
    wechatBridgeTokenConfigured: false,
    wechatNotifyTargetsConfigured: false,
    wechatAdminUserIdsConfigured: false,
  });
  // 密钥输入框留空表示不修改，保存成功后立即清空
  const [llmApiKeyInput, setLlmApiKeyInput] = useState('');
  const [llmProviderKeysInput, setLlmProviderKeysInput] = useState<Record<string, string>>({});
  const [qqBotSecretInput, setQqBotSecretInput] = useState('');
  const [wecomSecretInputs, setWecomSecretInputs] = useState<WecomSecretInputs>(
    EMPTY_WECOM_SECRET_INPUTS,
  );
  const [wechatSecretInputs, setWechatSecretInputs] = useState<WechatSecretInputs>(
    EMPTY_WECHAT_SECRET_INPUTS,
  );
  const [loadingConfig, setLoadingConfig] = useState(false);
  const [saveMode, setSaveMode] = useState<SaveMode>(null);
  const [saving, setSaving] = useState(false);
  const [testingQq, setTestingQq] = useState(false);
  const [qqTestMessage, setQqTestMessage] = useState<string | null>(null);
  const [refreshingWechat, setRefreshingWechat] = useState(false);
  const [openingWechatLogin, setOpeningWechatLogin] = useState(false);
  const [startingWechatBridge, setStartingWechatBridge] = useState(false);
  const [stoppingWechatBridge, setStoppingWechatBridge] = useState(false);
  const [loggingOutWechat, setLoggingOutWechat] = useState(false);

  // 后端运行态信息（只读 + 供应商切换）
  const [providers, setProviders] = useState<ProvidersResponse | null>(null);
  const [qqStatus, setQqStatus] = useState<QqStatusResponse | null>(null);
  const [wecomStatus, setWecomStatus] = useState<WecomStatusResponse | null>(null);
  const [wechatStatus, setWechatStatus] = useState<WechatStatusResponse | null>(null);
  const [wechatProcessStatus, setWechatProcessStatus] =
    useState<WechatBridgeProcessStatus | null>(null);

  // 安全 Tab：修改管理密码
  const [currentPwd, setCurrentPwd] = useState('');
  const [newPwd, setNewPwd] = useState('');
  const [confirmPwd, setConfirmPwd] = useState('');
  const [changingPwd, setChangingPwd] = useState(false);

  const tokenRef = useRef<string | null>(null);
  tokenRef.current = session?.token ?? null;

  const lockOut = useCallback(
    (reason?: string) => {
      const currentToken = tokenRef.current;
      if (currentToken && api) {
        void api.auth.logout(currentToken);
      }
      setSession(null);
      setLlmApiKeyInput('');
      setLlmProviderKeysInput({});
      setQqBotSecretInput('');
      setWecomSecretInputs(EMPTY_WECOM_SECRET_INPUTS);
      setWechatSecretInputs(EMPTY_WECHAT_SECRET_INPUTS);
      setCurrentPwd('');
      setNewPwd('');
      setConfirmPwd('');
      if (reason) toast.info(reason);
    },
    [api],
  );

  // 离开设置页时清空并注销 token（AGENTS.md §11.6）
  useEffect(() => {
    return () => {
      if (tokenRef.current && api) {
        void api.auth.logout(tokenRef.current);
      }
    };
  }, [api]);

  // 窗口失焦超过 10 分钟自动锁定
  useEffect(() => {
    if (!session) return;
    let blurredAt: number | null = null;
    const onBlur = (): void => {
      blurredAt = Date.now();
    };
    const onFocus = (): void => {
      if (blurredAt !== null && Date.now() - blurredAt >= BLUR_LOCK_MS) {
        lockOut('应用失焦超时，已重新锁定设置页');
      }
      blurredAt = null;
    };
    window.addEventListener('blur', onBlur);
    window.addEventListener('focus', onFocus);
    return () => {
      window.removeEventListener('blur', onBlur);
      window.removeEventListener('focus', onFocus);
    };
  }, [session, lockOut]);

  // 解锁后加载配置与后端状态
  useEffect(() => {
    if (!session || !api) return;
    let active = true;
    setLoadingConfig(true);
    void api.config.read(session.token).then((result) => {
      if (!active) return;
      if (result.ok) {
        setConfig(result.data.config);
        setSecrets(result.data.secrets);
      } else if (result.code === 'unauthorized') {
        lockOut(ipcErrorMessage(result.code));
      } else {
        toast.error(ipcErrorMessage(result.code));
      }
      setLoadingConfig(false);
    });

    const controller = new AbortController();
    void getLlmProviders(controller.signal)
      .then((res) => {
        if (active) setProviders(res);
      })
      .catch(() => undefined);
    void getQqStatus(controller.signal)
      .then((res) => {
        if (active) setQqStatus(res);
      })
      .catch(() => undefined);
    void getWecomStatus(controller.signal)
      .then((res) => {
        if (active) setWecomStatus(res);
      })
      .catch(() => undefined);
    void getWechatStatus(controller.signal)
      .then((res) => {
        if (active) setWechatStatus(res);
      })
      .catch(() => undefined);
    void api.wechat
      .bridgeStatus(session.token)
      .then((result) => {
        if (!active) return;
        if (result.ok) {
          setWechatProcessStatus(result.data);
        } else if (result.code === 'unauthorized') {
          lockOut(ipcErrorMessage(result.code));
        }
      })
      .catch(() => undefined);

    return () => {
      active = false;
      controller.abort();
    };
  }, [session, api, lockOut]);

  if (!session) {
    return <PasswordGate onUnlocked={setSession} />;
  }

  const handleSave = async (): Promise<void> => {
    if (!api || !saveMode) return;
    const shouldRestart = saveMode === 'save-and-restart';
    setSaving(true);
    try {
      const result = await api.config.save(session.token, {
        config,
        secrets: {
          llmApiKey: llmApiKeyInput || undefined,
          llmProviderKeys: Object.fromEntries(
            Object.entries(llmProviderKeysInput).filter(([, value]) => value.trim() !== ''),
          ),
          qqBotSecret: qqBotSecretInput || undefined,
          wecomBotSecret: wecomSecretInputs.botSecret || undefined,
          wecomWebhookUrl: wecomSecretInputs.webhookUrl || undefined,
          wecomCallbackToken: wecomSecretInputs.callbackToken || undefined,
          wecomCallbackEncodingAesKey: wecomSecretInputs.callbackEncodingAesKey || undefined,
          wechatBridgeToken: wechatSecretInputs.bridgeToken || undefined,
          wechatNotifyTargets: wechatSecretInputs.notifyTargets || undefined,
          wechatAdminUserIds: wechatSecretInputs.adminUserIds || undefined,
        },
      });
      if (!result.ok) {
        if (result.code === 'unauthorized') lockOut(ipcErrorMessage(result.code));
        else toast.error(ipcErrorMessage(result.code));
        return;
      }
      setConfig(result.data.config);
      setSecrets(result.data.secrets);
      setLlmApiKeyInput('');
      setLlmProviderKeysInput({});
      setQqBotSecretInput('');
      setWecomSecretInputs(EMPTY_WECOM_SECRET_INPUTS);
      setWechatSecretInputs(EMPTY_WECHAT_SECRET_INPUTS);

      if (shouldRestart) {
        const restarted = await api.backend.restart();
        if (!restarted.ok) {
          toast.error(`配置已保存，但重启后端失败：${ipcErrorMessage(restarted.code)}`);
        } else if (restarted.data.phase === 'ready') {
          toast.success('配置已保存，本地服务已重启生效');
          void getWecomStatus()
            .then((res) => setWecomStatus(res))
            .catch(() => undefined);
          void getWechatStatus()
            .then((res) => setWechatStatus(res))
            .catch(() => undefined);
        } else {
          toast.error(`配置已保存，后端未就绪：${restarted.data.message}`);
        }
      } else {
        toast.success('配置已保存，重启后端后生效');
      }
    } finally {
      setSaving(false);
      setSaveMode(null);
    }
  };

  const handleTestQq = async (): Promise<void> => {
    if (!api) return;
    setTestingQq(true);
    setQqTestMessage(null);
    try {
      const result = await api.config.testQq(session.token, {
        appId: config.qqBotAppId || undefined,
        secret: qqBotSecretInput || undefined,
        tokenUrl: config.qqTokenUrl || undefined,
      });
      if (result.ok) {
        setQqTestMessage(result.data.message);
        if (result.data.connected) toast.success(result.data.message);
        else toast.error(result.data.message);
      } else if (result.code === 'unauthorized') {
        lockOut(ipcErrorMessage(result.code));
      } else {
        toast.error(ipcErrorMessage(result.code));
      }
    } finally {
      setTestingQq(false);
    }
  };

  const reloadWechatStatus = async (): Promise<void> => {
    setWechatStatus(await getWechatStatus());
  };

  const handleRefreshWechatStatus = async (): Promise<void> => {
    setRefreshingWechat(true);
    try {
      await reloadWechatStatus();
    } catch (error) {
      toast.error(toUserMessage(error));
    } finally {
      setRefreshingWechat(false);
    }
  };

  const handleOpenWechatLogin = async (): Promise<void> => {
    if (!api) return;
    setOpeningWechatLogin(true);
    try {
      const result = await api.wechat.openLogin(session.token);
      if (result.ok) {
        toast.success('已在本机浏览器打开个人微信扫码登录页');
      } else if (result.code === 'unauthorized') {
        lockOut(ipcErrorMessage(result.code));
      } else {
        toast.error(ipcErrorMessage(result.code));
      }
    } finally {
      setOpeningWechatLogin(false);
    }
  };

  const handleStartWechatBridge = async (): Promise<void> => {
    if (!api) return;
    setStartingWechatBridge(true);
    try {
      const result = await api.wechat.startBridge(session.token);
      if (!result.ok) {
        if (result.code === 'unauthorized') lockOut(ipcErrorMessage(result.code));
        else toast.error(ipcErrorMessage(result.code));
        return;
      }
      setWechatProcessStatus(result.data);
      if (result.data.phase === 'running') toast.success(result.data.message);
      else toast.error(result.data.message);
      try {
        await reloadWechatStatus();
      } catch (error) {
        toast.error(toUserMessage(error));
      }
    } finally {
      setStartingWechatBridge(false);
    }
  };

  const handleStopWechatBridge = async (): Promise<void> => {
    if (!api) return;
    setStoppingWechatBridge(true);
    try {
      const result = await api.wechat.stopBridge(session.token);
      if (!result.ok) {
        if (result.code === 'unauthorized') lockOut(ipcErrorMessage(result.code));
        else toast.error(ipcErrorMessage(result.code));
        return;
      }
      setWechatProcessStatus(result.data);
      toast.info(result.data.message);
      try {
        await reloadWechatStatus();
      } catch (error) {
        toast.error(toUserMessage(error));
      }
    } finally {
      setStoppingWechatBridge(false);
    }
  };

  const handleLogoutWechat = async (): Promise<boolean> => {
    setLoggingOutWechat(true);
    try {
      await logoutWechat();
      toast.success('已退出个人微信登录');
      try {
        await reloadWechatStatus();
      } catch (error) {
        toast.error(toUserMessage(error));
      }
      return true;
    } catch (error) {
      toast.error(toUserMessage(error));
      return false;
    } finally {
      setLoggingOutWechat(false);
    }
  };

  const handleSwitchProvider = async (name: string): Promise<void> => {
    try {
      const updated = await switchLlmProvider(name);
      setProviders(updated);
      toast.success(`已切换默认模型供应商为 ${updated.active}`);
    } catch (error) {
      toast.error(toUserMessage(error));
    }
  };

  const handleChangePassword = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault();
    if (!api) return;
    if (newPwd.length < 6) {
      toast.error('新密码长度不能少于 6 位');
      return;
    }
    if (newPwd !== confirmPwd) {
      toast.error('两次输入的新密码不一致');
      return;
    }
    setChangingPwd(true);
    try {
      const result = await api.auth.changePassword(session.token, currentPwd, newPwd);
      setCurrentPwd('');
      setNewPwd('');
      setConfirmPwd('');
      if (result.ok) {
        toast.success('管理密码已更新');
      } else if (result.code === 'unauthorized') {
        lockOut(ipcErrorMessage(result.code));
      } else {
        toast.error(ipcErrorMessage(result.code));
      }
    } finally {
      setChangingPwd(false);
    }
  };

  const providerKeyFields = parseProviderKeyFields(config.llmProvidersJson);

  return (
    <div className="mx-auto max-w-3xl">
      <header className="mb-4 flex items-center justify-between">
        <div>
          <h1 className="text-lg font-semibold">系统设置</h1>
          <p className="text-xs text-slate-500">
            所有后端环境变量均在此配置，无需手改 .env；密钥经系统安全存储加密保存且不回显。
          </p>
        </div>
        <button
          type="button"
          className="rounded-md border border-slate-300 px-3 py-1.5 text-xs text-slate-700 hover:bg-slate-100"
          onClick={() => lockOut('已锁定设置页')}
        >
          立即锁定
        </button>
      </header>

      <div className="mb-4 flex gap-1 border-b border-slate-200" role="tablist" aria-label="设置分组">
        {TABS.map((tab) => (
          <button
            key={tab.id}
            type="button"
            role="tab"
            aria-selected={activeTab === tab.id}
            className={cn(
              'border-b-2 px-4 py-2 text-sm',
              activeTab === tab.id
                ? 'border-slate-900 font-medium text-slate-900'
                : 'border-transparent text-slate-500 hover:text-slate-800',
            )}
            onClick={() => setActiveTab(tab.id)}
          >
            {tab.label}
          </button>
        ))}
      </div>

      {loadingConfig ? (
        <p className="text-sm text-slate-500">正在加载配置…</p>
      ) : (
        <div className="rounded-lg border border-slate-200 bg-white p-5">
          {activeTab === 'llm' && (
            <div className="space-y-4">
              <label className="block text-xs text-slate-600">
                LLM Base URL（LLM_BASE_URL）
                <input
                  className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm text-slate-900"
                  placeholder="例如 https://api.deepseek.com/v1"
                  value={config.llmBaseUrl}
                  onChange={(e) => setConfig({ ...config, llmBaseUrl: e.target.value })}
                />
              </label>
              <label className="block text-xs text-slate-600">
                LLM Model（LLM_MODEL）
                <input
                  className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm text-slate-900"
                  value={config.llmModel}
                  onChange={(e) => setConfig({ ...config, llmModel: e.target.value })}
                />
              </label>
              <label className="block text-xs text-slate-600">
                <span>
                  LLM API Key（状态：
                  {secrets.llmApiKeyConfigured ? '已配置' : '未配置'}）
                </span>
                <input
                  type="password"
                  autoComplete="off"
                  className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm text-slate-900"
                  placeholder="留空表示不修改"
                  value={llmApiKeyInput}
                  onChange={(e) => setLlmApiKeyInput(e.target.value)}
                />
              </label>

              <details className="rounded-md border border-slate-200 bg-slate-50 p-3">
                <summary className="cursor-pointer text-xs font-medium text-slate-700">
                  高级选项（超时、附加参数与多供应商 JSON）
                </summary>
                <div className="mt-3 space-y-3">
                  <div className="grid grid-cols-2 gap-3">
                    <label className="block text-xs text-slate-600">
                      请求超时（秒，LLM_TIMEOUT_SECONDS）
                      <input
                        type="number"
                        min={1}
                        max={300}
                        className="mt-1 w-full rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm text-slate-900"
                        value={config.llmTimeoutSeconds}
                        onChange={(e) =>
                          setConfig({
                            ...config,
                            llmTimeoutSeconds: Number(e.target.value) || 30,
                          })
                        }
                      />
                    </label>
                    <label className="block text-xs text-slate-600">
                      默认激活供应商（LLM_PROVIDER，多供应商时生效）
                      <input
                        className="mt-1 w-full rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm text-slate-900"
                        placeholder="留空按 priority 顺序选用"
                        value={config.llmProvider}
                        onChange={(e) => setConfig({ ...config, llmProvider: e.target.value })}
                      />
                    </label>
                  </div>
                  <label className="block text-xs text-slate-600">
                    厂商附加请求参数 JSON（LLM_EXTRA_BODY）
                    <input
                      className="mt-1 w-full rounded-md border border-slate-300 bg-white px-3 py-1.5 font-mono text-xs text-slate-900"
                      placeholder='{"thinking": {"type": "disabled"}}'
                      value={config.llmExtraBody}
                      onChange={(e) => setConfig({ ...config, llmExtraBody: e.target.value })}
                    />
                  </label>
                  <label className="block text-xs text-slate-600">
                    多供应商配置 JSON 数组（LLM_PROVIDERS_JSON，留空使用上方单供应商）
                    <textarea
                      rows={3}
                      className="mt-1 w-full rounded-md border border-slate-300 bg-white px-3 py-1.5 font-mono text-xs text-slate-900"
                      placeholder='[{"name":"deepseek","base_url":"...","model":"...","priority":1}]'
                      value={config.llmProvidersJson}
                      onChange={(e) => setConfig({ ...config, llmProvidersJson: e.target.value })}
                    />
                  </label>
                </div>
              </details>

              {providerKeyFields.length > 0 && (
                <div className="rounded-md border border-slate-200 p-3">
                  <div className="mb-1 text-xs font-medium text-slate-700">
                    各供应商独立 API Key
                  </div>
                  <p className="mb-2 text-[11px] text-slate-500">
                    按上方 JSON 中声明的 <code className="rounded bg-slate-100 px-1">api_key_env</code>{' '}
                    分别加密保存，重启后端后作为同名环境变量注入；留空表示不修改。
                  </p>
                  <div className="space-y-2">
                    {providerKeyFields.map((field) => (
                      <label key={field.envName} className="block text-xs text-slate-600">
                        <span>
                          {field.name}
                          {field.model ? `（${field.model}）` : ''} · {field.envName}（状态：
                          {secrets.llmProviderKeysConfigured?.[field.envName]
                            ? '已配置'
                            : '未配置'}
                          ）
                        </span>
                        <input
                          type="password"
                          autoComplete="off"
                          className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm text-slate-900"
                          placeholder="留空表示不修改"
                          value={llmProviderKeysInput[field.envName] ?? ''}
                          onChange={(e) =>
                            setLlmProviderKeysInput((prev) => ({
                              ...prev,
                              [field.envName]: e.target.value,
                            }))
                          }
                        />
                      </label>
                    ))}
                  </div>
                </div>
              )}

              {providers && providers.providers.length > 0 && (
                <div className="border-t border-slate-100 pt-4">
                  <div className="mb-2 text-xs font-medium text-slate-500">
                    当前运行供应商（激活：{providers.active}）
                  </div>
                  <div className="space-y-2">
                    {providers.providers.map((p) => (
                      <div
                        key={p.name}
                        className="flex items-center justify-between rounded border border-slate-200 px-3 py-2 text-sm"
                      >
                        <div>
                          <span className="font-medium">{p.name}</span>
                          <span className="ml-2 text-xs text-slate-500">{p.model}</span>
                          {p.failures > 0 && (
                            <span className="ml-2 text-xs text-rose-600">
                              失败 {p.failures} 次
                            </span>
                          )}
                        </div>
                        <button
                          type="button"
                          className="rounded border border-slate-300 px-2 py-0.5 text-xs hover:bg-slate-50 disabled:opacity-50"
                          disabled={p.active}
                          onClick={() => void handleSwitchProvider(p.name)}
                        >
                          {p.active ? '当前使用' : '切换'}
                        </button>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}

          {activeTab === 'qq' && (
            <div className="space-y-4">
              <label className="block text-xs text-slate-600">
                QQ Bot AppID（QQ_BOT_APPID）
                <input
                  className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm text-slate-900"
                  value={config.qqBotAppId}
                  onChange={(e) => setConfig({ ...config, qqBotAppId: e.target.value })}
                />
              </label>
              <label className="block text-xs text-slate-600">
                <span>
                  QQ Bot AppSecret（状态：
                  {secrets.qqBotSecretConfigured ? '已配置' : '未配置'}）
                </span>
                <input
                  type="password"
                  autoComplete="off"
                  className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm text-slate-900"
                  placeholder="留空表示不修改；AppSecret 同时用于取 access_token 与回调签名"
                  value={qqBotSecretInput}
                  onChange={(e) => setQqBotSecretInput(e.target.value)}
                />
              </label>
              <label className="block text-xs text-slate-600">
                QQ 目标群 openid（QQ_TARGET_GROUP_OPENID）
                <input
                  className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm text-slate-900"
                  value={config.qqTargetGroupOpenid}
                  onChange={(e) => setConfig({ ...config, qqTargetGroupOpenid: e.target.value })}
                />
              </label>
              <label className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  checked={config.qqAllowAllGroupMembers}
                  onChange={(e) =>
                    setConfig({ ...config, qqAllowAllGroupMembers: e.target.checked })
                  }
                />
                <span>允许群内所有成员使用（免白名单，只要 @机器人 即可，仅建议用于内部群）</span>
              </label>
              <label className="block text-xs text-slate-600">
                管理员白名单（QQ_ADMIN_USER_IDS，关闭上方免白名单时生效）
                <input
                  className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm text-slate-900 disabled:bg-slate-50 disabled:text-slate-400"
                  disabled={config.qqAllowAllGroupMembers}
                  value={config.qqAdminUserIds}
                  onChange={(e) => setConfig({ ...config, qqAdminUserIds: e.target.value })}
                />
              </label>

              <div className="grid grid-cols-2 gap-3 pt-1 text-sm">
                <label className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={config.qqWsEnabled}
                    onChange={(e) => setConfig({ ...config, qqWsEnabled: e.target.checked })}
                  />
                  <span>启用 WebSocket 事件网关（推荐）</span>
                </label>
                <label className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={config.qqNlEnabled}
                    onChange={(e) => setConfig({ ...config, qqNlEnabled: e.target.checked })}
                  />
                  <span>启用群自然语言指令</span>
                </label>
                <label className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={config.qqChatEnabled}
                    onChange={(e) => setConfig({ ...config, qqChatEnabled: e.target.checked })}
                  />
                  <span>启用群内答疑</span>
                </label>
                <label className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={config.qqChatContextEnabled}
                    onChange={(e) =>
                      setConfig({ ...config, qqChatContextEnabled: e.target.checked })
                    }
                  />
                  <span>群答疑附带买家上下文</span>
                </label>
              </div>

              <details className="rounded-md border border-slate-200 bg-slate-50 p-3">
                <summary className="cursor-pointer text-xs font-medium text-slate-700">
                  高级选项（接口地址、WS 参数与限流）
                </summary>
                <div className="mt-3 space-y-3">
                  <div className="grid grid-cols-2 gap-3">
                    <label className="block text-xs text-slate-600">
                      QQ API 域名（QQ_API_BASE）
                      <input
                        className="mt-1 w-full rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs text-slate-900"
                        value={config.qqApiBase}
                        onChange={(e) => setConfig({ ...config, qqApiBase: e.target.value })}
                      />
                    </label>
                    <label className="block text-xs text-slate-600">
                      QQ 鉴权地址（QQ_TOKEN_URL）
                      <input
                        className="mt-1 w-full rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs text-slate-900"
                        value={config.qqTokenUrl}
                        onChange={(e) => setConfig({ ...config, qqTokenUrl: e.target.value })}
                      />
                    </label>
                  </div>
                  <div className="grid grid-cols-2 gap-3">
                    <label className="block text-xs text-slate-600">
                      WebSocket 网关地址（QQ_WS_URL）
                      <input
                        className="mt-1 w-full rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs text-slate-900"
                        value={config.qqWsUrl}
                        onChange={(e) => setConfig({ ...config, qqWsUrl: e.target.value })}
                      />
                    </label>
                    <label className="block text-xs text-slate-600">
                      WS 订阅 Intents（QQ_WS_INTENTS）
                      <input
                        type="number"
                        className="mt-1 w-full rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs text-slate-900"
                        value={config.qqWsIntents}
                        onChange={(e) =>
                          setConfig({ ...config, qqWsIntents: Number(e.target.value) || 0 })
                        }
                      />
                    </label>
                  </div>
                  <div className="grid grid-cols-3 gap-3">
                    <label className="block text-xs text-slate-600">
                      发送重试上限（1-3）
                      <input
                        type="number"
                        min={1}
                        max={3}
                        className="mt-1 w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900"
                        value={config.qqMaxSendAttempts}
                        onChange={(e) =>
                          setConfig({
                            ...config,
                            qqMaxSendAttempts: Number(e.target.value) || 3,
                          })
                        }
                      />
                    </label>
                    <label className="block text-xs text-slate-600">
                      发送超时（秒）
                      <input
                        type="number"
                        min={1}
                        max={120}
                        className="mt-1 w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900"
                        value={config.qqSendTimeoutSeconds}
                        onChange={(e) =>
                          setConfig({
                            ...config,
                            qqSendTimeoutSeconds: Number(e.target.value) || 10,
                          })
                        }
                      />
                    </label>
                    <label className="block text-xs text-slate-600">
                      群通知字数上限
                      <input
                        type="number"
                        min={50}
                        max={4000}
                        className="mt-1 w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900"
                        value={config.qqNotifyTextLimit}
                        onChange={(e) =>
                          setConfig({
                            ...config,
                            qqNotifyTextLimit: Number(e.target.value) || 800,
                          })
                        }
                      />
                    </label>
                  </div>
                  <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                    <label className="block text-xs text-slate-600">
                      自然语言确认有效期（秒）
                      <input
                        type="number"
                        min={10}
                        max={3600}
                        className="mt-1 w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900"
                        value={config.qqNlConfirmTtlSeconds}
                        onChange={(e) =>
                          setConfig({
                            ...config,
                            qqNlConfirmTtlSeconds: Number(e.target.value) || 120,
                          })
                        }
                      />
                    </label>
                    <label className="block text-xs text-slate-600">
                      群答疑字数上限
                      <input
                        type="number"
                        min={50}
                        max={2000}
                        className="mt-1 w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900"
                        value={config.qqChatMaxChars}
                        onChange={(e) =>
                          setConfig({
                            ...config,
                            qqChatMaxChars: Number(e.target.value) || 300,
                          })
                        }
                      />
                    </label>
                    <label className="block text-xs text-slate-600">
                      单人提问间隔（秒）
                      <input
                        type="number"
                        min={0}
                        max={300}
                        className="mt-1 w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900"
                        value={config.qqChatMinIntervalSeconds}
                        onChange={(e) =>
                          setConfig({
                            ...config,
                            qqChatMinIntervalSeconds: Number(e.target.value) || 0,
                          })
                        }
                      />
                    </label>
                    <label className="block text-xs text-slate-600">
                      单群每分钟上限
                      <input
                        type="number"
                        min={1}
                        max={300}
                        className="mt-1 w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900"
                        value={config.qqChatGroupPerMinute}
                        onChange={(e) =>
                          setConfig({
                            ...config,
                            qqChatGroupPerMinute: Number(e.target.value) || 20,
                          })
                        }
                      />
                    </label>
                  </div>
                </div>
              </details>

              <div className="flex items-center gap-3 border-t border-slate-100 pt-3">
                <button
                  type="button"
                  className="rounded-md border border-slate-300 px-3 py-1.5 text-sm hover:bg-slate-50 disabled:opacity-50"
                  disabled={testingQq}
                  onClick={() => void handleTestQq()}
                >
                  {testingQq ? '测试中…' : '测试连接'}
                </button>
                {qqTestMessage && <span className="text-xs text-slate-600">{qqTestMessage}</span>}
              </div>

              {qqStatus && (
                <div className="space-y-1 text-xs text-slate-500">
                  <p>
                    后端当前状态：{qqStatus.configured ? '已配置' : '未配置'} · 白名单{' '}
                    {qqStatus.admin_count} 人 · 群指令{' '}
                    {qqStatus.commands_ready ? '已就绪' : '未就绪'} · WS{' '}
                    {qqStatus.ws_connected ? '已连接' : '未连接'}
                  </p>
                  {qqStatus.last_ws_error && (
                    <p className="text-rose-600">最近 WS 异常：{qqStatus.last_ws_error}</p>
                  )}
                </div>
              )}
            </div>
          )}

          {activeTab === 'wecom' && (
            <WecomSettingsForm
              config={config}
              secrets={secrets}
              secretInputs={wecomSecretInputs}
              wecomStatus={wecomStatus}
              onConfigChange={(patch) => setConfig((prev) => ({ ...prev, ...patch }))}
              onSecretInputChange={(patch) =>
                setWecomSecretInputs((prev) => ({ ...prev, ...patch }))
              }
            />
          )}

          {activeTab === 'wechat' && (
            <WechatSettingsForm
              config={config}
              secrets={secrets}
              secretInputs={wechatSecretInputs}
              wechatStatus={wechatStatus}
              processStatus={wechatProcessStatus}
              refreshing={refreshingWechat}
              openingLogin={openingWechatLogin}
              startingBridge={startingWechatBridge}
              stoppingBridge={stoppingWechatBridge}
              loggingOut={loggingOutWechat}
              onConfigChange={(patch) => setConfig((prev) => ({ ...prev, ...patch }))}
              onSecretInputChange={(patch) =>
                setWechatSecretInputs((prev) => ({ ...prev, ...patch }))
              }
              onRefreshStatus={() => void handleRefreshWechatStatus()}
              onOpenLogin={() => void handleOpenWechatLogin()}
              onStartBridge={() => void handleStartWechatBridge()}
              onStopBridge={() => void handleStopWechatBridge()}
              onLogout={handleLogoutWechat}
            />
          )}

          {activeTab === 'general' && (
            <div className="space-y-4">
              <div className="grid grid-cols-2 gap-4">
                <label className="block text-xs text-slate-600">
                  闲鱼通道（XIANYU_BACKEND）
                  <select
                    className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm text-slate-900"
                    value={config.xianyuBackend}
                    onChange={(e) =>
                      setConfig({
                        ...config,
                        xianyuBackend: e.target.value as XianyuBackendOption,
                      })
                    }
                  >
                    <option value="mock">mock（本地模拟）</option>
                    <option value="pyxianyu">pyxianyu（真实通道）</option>
                  </select>
                </label>
                <label className="block text-xs text-slate-600">
                  会话存储后端（SESSION_BACKEND）
                  <select
                    className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm text-slate-900"
                    value={config.sessionBackend}
                    onChange={(e) =>
                      setConfig({
                        ...config,
                        sessionBackend: e.target.value as SessionBackendOption,
                      })
                    }
                  >
                    <option value="memory">memory（内存）</option>
                    <option value="redis">redis（Redis）</option>
                  </select>
                </label>
              </div>

              <label className="block text-xs text-slate-600">
                Redis URL（REDIS_URL，选择 redis 时生效）
                <input
                  className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm text-slate-900 disabled:bg-slate-50 disabled:text-slate-400"
                  disabled={config.sessionBackend !== 'redis'}
                  value={config.redisUrl}
                  onChange={(e) => setConfig({ ...config, redisUrl: e.target.value })}
                />
              </label>

              <div className="grid grid-cols-2 gap-4">
                <label className="block text-xs text-slate-600">
                  每日总结触发时间（HH:MM，DAILY_SUMMARY_AT）
                  <input
                    className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm text-slate-900"
                    value={config.dailySummaryAt}
                    onChange={(e) => setConfig({ ...config, dailySummaryAt: e.target.value })}
                  />
                </label>
                <label className="block text-xs text-slate-600">
                  回复长度上限（字，MAX_REPLY_CHARS）
                  <input
                    type="number"
                    min={20}
                    max={2000}
                    className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm text-slate-900"
                    value={config.maxReplyChars}
                    onChange={(e) =>
                      setConfig({ ...config, maxReplyChars: Number(e.target.value) || 200 })
                    }
                  />
                </label>
              </div>

              <div className="grid grid-cols-2 gap-3 text-sm">
                <label className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={config.learningEnabled}
                    onChange={(e) => setConfig({ ...config, learningEnabled: e.target.checked })}
                  />
                  <span>启用本地学习（每日总结、话术库与客户档案）</span>
                </label>
                <label className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={config.humanlikeTypingEnabled}
                    onChange={(e) =>
                      setConfig({ ...config, humanlikeTypingEnabled: e.target.checked })
                    }
                  />
                  <span>启用拟人化打字延迟</span>
                </label>
              </div>

              <details className="rounded-md border border-slate-200 bg-slate-50 p-3">
                <summary className="cursor-pointer text-xs font-medium text-slate-700">
                  高级选项（上下文、话术库、拟人化节奏与自定义路径）
                </summary>
                <div className="mt-3 space-y-3">
                  <div className="grid grid-cols-3 gap-3">
                    <label className="block text-xs text-slate-600">
                      历史上下文条数
                      <input
                        type="number"
                        min={1}
                        max={100}
                        className="mt-1 w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900"
                        value={config.sessionHistoryLimit}
                        onChange={(e) =>
                          setConfig({
                            ...config,
                            sessionHistoryLimit: Number(e.target.value) || 10,
                          })
                        }
                      />
                    </label>
                    <label className="block text-xs text-slate-600">
                      话术库上限条数
                      <input
                        type="number"
                        min={1}
                        max={500}
                        className="mt-1 w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900"
                        value={config.playbookMaxEntries}
                        onChange={(e) =>
                          setConfig({
                            ...config,
                            playbookMaxEntries: Number(e.target.value) || 60,
                          })
                        }
                      />
                    </label>
                    <label className="block text-xs text-slate-600">
                      话术注入字数上限
                      <input
                        type="number"
                        min={100}
                        max={5000}
                        className="mt-1 w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900"
                        value={config.playbookInjectChars}
                        onChange={(e) =>
                          setConfig({
                            ...config,
                            playbookInjectChars: Number(e.target.value) || 700,
                          })
                        }
                      />
                    </label>
                  </div>
                  <div className="grid grid-cols-3 gap-3">
                    <label className="block text-xs text-slate-600">
                      每字打字耗时（ms）
                      <input
                        type="number"
                        min={0}
                        max={500}
                        className="mt-1 w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900"
                        value={config.humanlikeMsPerChar}
                        onChange={(e) =>
                          setConfig({
                            ...config,
                            humanlikeMsPerChar: Number(e.target.value) || 0,
                          })
                        }
                      />
                    </label>
                    <label className="block text-xs text-slate-600">
                      最小延迟（ms）
                      <input
                        type="number"
                        min={0}
                        max={10000}
                        className="mt-1 w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900"
                        value={config.humanlikeMinDelayMs}
                        onChange={(e) =>
                          setConfig({
                            ...config,
                            humanlikeMinDelayMs: Number(e.target.value) || 0,
                          })
                        }
                      />
                    </label>
                    <label className="block text-xs text-slate-600">
                      最大延迟（ms）
                      <input
                        type="number"
                        min={0}
                        max={30000}
                        className="mt-1 w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900"
                        value={config.humanlikeMaxDelayMs}
                        onChange={(e) =>
                          setConfig({
                            ...config,
                            humanlikeMaxDelayMs: Number(e.target.value) || 0,
                          })
                        }
                      />
                    </label>
                  </div>
                  <label className="block text-xs text-slate-600">
                    回复规则路径（REPLY_RULES_PATH，留空使用默认）
                    <input
                      className="mt-1 w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900"
                      placeholder="留空自动使用默认路径"
                      value={config.replyRulesPath}
                      onChange={(e) => setConfig({ ...config, replyRulesPath: e.target.value })}
                    />
                  </label>
                  <label className="block text-xs text-slate-600">
                    审计日志路径（AUDIT_LOG_PATH，留空使用默认）
                    <input
                      className="mt-1 w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900"
                      placeholder="留空自动使用默认路径"
                      value={config.auditLogPath}
                      onChange={(e) => setConfig({ ...config, auditLogPath: e.target.value })}
                    />
                  </label>
                  <label className="block text-xs text-slate-600">
                    学习数据目录（LEARNING_DATA_DIR，留空使用默认）
                    <input
                      className="mt-1 w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900"
                      placeholder="留空自动使用默认路径"
                      value={config.learningDataDir}
                      onChange={(e) => setConfig({ ...config, learningDataDir: e.target.value })}
                    />
                  </label>
                  <label className="block text-xs text-slate-600">
                    闲鱼登录态预计有效期（小时，XIANYU_COOKIE_TTL_HOURS，仅用于界面估算提示）
                    <input
                      type="number"
                      min={0}
                      max={720}
                      className="mt-1 w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900"
                      value={config.xianyuCookieTtlHours}
                      onChange={(e) =>
                        setConfig({
                          ...config,
                          xianyuCookieTtlHours: Number(e.target.value) || 0,
                        })
                      }
                    />
                  </label>
                </div>
              </details>

              <div className="space-y-2 rounded-md border border-slate-200 bg-slate-50 p-3">
                <div className="text-xs font-medium text-slate-700">
                  鱼小铺看板抓取（P3 · @experimental · 只读）
                </div>
                <label className="flex items-center gap-2 text-xs text-slate-600">
                  <input
                    type="checkbox"
                    checked={config.dashboardEnabled}
                    onChange={(e) =>
                      setConfig({ ...config, dashboardEnabled: e.target.checked })
                    }
                  />
                  <span>启用看板抓取（DASHBOARD_ENABLED）</span>
                </label>
                <label className="block text-xs text-slate-600">
                  看板地址（DASHBOARD_URL）
                  <input
                    className="mt-1 w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900"
                    placeholder="https://... 鱼小铺数据看板地址"
                    value={config.dashboardUrl}
                    onChange={(e) => setConfig({ ...config, dashboardUrl: e.target.value })}
                  />
                </label>
                <div className="grid grid-cols-2 gap-3">
                  <label className="block text-xs text-slate-600">
                    抓取超时（秒）
                    <input
                      type="number"
                      min={5}
                      max={300}
                      className="mt-1 w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900"
                      value={config.dashboardTimeoutSeconds}
                      onChange={(e) =>
                        setConfig({
                          ...config,
                          dashboardTimeoutSeconds: Number(e.target.value) || 45,
                        })
                      }
                    />
                  </label>
                  <label className="flex items-center gap-2 text-xs text-slate-600">
                    <input
                      type="checkbox"
                      checked={config.dashboardHeadless}
                      onChange={(e) =>
                        setConfig({ ...config, dashboardHeadless: e.target.checked })
                      }
                    />
                    <span>无头模式（HEADLESS）</span>
                  </label>
                </div>
                <p className="text-[11px] text-slate-400">
                  独立进程运行，优先使用系统 Edge/Chrome；数值为抓取值，不是闲鱼官方 API 数据，也不驱动自动决策。
                </p>
              </div>

              <label className="block text-xs text-slate-600">
                自动回复频率上限（条/分钟，0 = 不限制）
                <input
                  type="number"
                  min={0}
                  max={600}
                  className="mt-1 w-full rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm text-slate-900"
                  value={config.autoReplyRateLimitPerMinute}
                  onChange={(e) =>
                    setConfig({
                      ...config,
                      autoReplyRateLimitPerMinute: Number(e.target.value) || 0,
                    })
                  }
                />
                <span className="mt-1 block text-[11px] text-slate-400">
                  超过上限的自动回复不发送，只记录消息并写审计，窗口滚动后自动恢复。
                </span>
              </label>
            </div>
          )}

          {activeTab === 'security' && (
            <form className="space-y-4" onSubmit={(e) => void handleChangePassword(e)}>
              <label className="block text-xs text-slate-600">
                当前管理密码
                <input
                  type="password"
                  autoComplete="current-password"
                  className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm text-slate-900"
                  value={currentPwd}
                  disabled={changingPwd}
                  onChange={(e) => setCurrentPwd(e.target.value)}
                />
              </label>
              <label className="block text-xs text-slate-600">
                新管理密码（≥ 6 位）
                <input
                  type="password"
                  autoComplete="new-password"
                  className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm text-slate-900"
                  value={newPwd}
                  disabled={changingPwd}
                  onChange={(e) => setNewPwd(e.target.value)}
                />
              </label>
              <label className="block text-xs text-slate-600">
                确认新管理密码
                <input
                  type="password"
                  autoComplete="new-password"
                  className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm text-slate-900"
                  value={confirmPwd}
                  disabled={changingPwd}
                  onChange={(e) => setConfirmPwd(e.target.value)}
                />
              </label>
              <button
                type="submit"
                className="rounded-md bg-slate-900 px-4 py-1.5 text-sm text-white hover:bg-slate-700 disabled:opacity-50"
                disabled={changingPwd}
              >
                {changingPwd ? '保存中…' : '更新管理密码'}
              </button>
            </form>
          )}

          {activeTab !== 'security' && (
            <div className="mt-6 flex justify-end gap-2 border-t border-slate-100 pt-4">
              <button
                type="button"
                className="rounded-md border border-slate-300 bg-white px-4 py-1.5 text-sm text-slate-800 hover:bg-slate-50 disabled:opacity-50"
                disabled={saving}
                onClick={() => setSaveMode('save')}
              >
                {saving ? '保存中…' : '保存配置'}
              </button>
              <button
                type="button"
                className="rounded-md bg-slate-900 px-4 py-1.5 text-sm text-white hover:bg-slate-700 disabled:opacity-50"
                disabled={saving}
                onClick={() => setSaveMode('save-and-restart')}
              >
                {saving ? '处理中…' : '保存并重启后端'}
              </button>
            </div>
          )}
        </div>
      )}

      <ConfirmDialog
        open={saveMode !== null}
        title={saveMode === 'save-and-restart' ? '保存配置并重启后端？' : '保存配置？'}
        confirmLabel={saveMode === 'save-and-restart' ? '确认保存并重启' : '确认保存'}
        loading={saving}
        onConfirm={() => void handleSave()}
        onCancel={() => setSaveMode(null)}
      >
        {saveMode === 'save-and-restart'
          ? '配置与加密密钥落盘后将立即重启本地后端使新环境变量生效（期间会短暂中断几秒）。'
          : '非敏感项将写入本地配置，密钥将加密存入系统安全存储；修改后需重启后端生效。'}
      </ConfirmDialog>
    </div>
  );
}
