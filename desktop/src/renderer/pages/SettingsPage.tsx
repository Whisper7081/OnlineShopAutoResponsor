import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react';
import type { ProvidersResponse, QqStatusResponse } from '../../shared/api';
import {
  DEFAULT_APP_CONFIG,
  type AppConfig,
  type AuthSession,
  type SecretStatus,
  type SessionBackendOption,
  type XianyuBackendOption,
} from '../../shared/config';
import { getDesktopAPI } from '../api/desktop';
import { ipcErrorMessage, toUserMessage } from '../api/errors';
import { getLlmProviders, getQqStatus, switchLlmProvider } from '../api/settings';
import ConfirmDialog from '../components/ConfirmDialog';
import PasswordGate from '../components/PasswordGate';
import { toast } from '../stores/toastStore';
import { cn } from '../utils/format';

type SettingsTab = 'llm' | 'qq' | 'general' | 'security';

const TABS: Array<{ id: SettingsTab; label: string }> = [
  { id: 'llm', label: 'LLM 配置' },
  { id: 'qq', label: 'QQ Bot 配置' },
  { id: 'general', label: '通用配置' },
  { id: 'security', label: '安全' },
];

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
  });
  // 密钥输入框留空表示不修改，保存成功后立即清空
  const [llmApiKeyInput, setLlmApiKeyInput] = useState('');
  const [qqBotSecretInput, setQqBotSecretInput] = useState('');
  const [loadingConfig, setLoadingConfig] = useState(false);
  const [confirmSave, setConfirmSave] = useState(false);
  const [saving, setSaving] = useState(false);
  const [testingQq, setTestingQq] = useState(false);
  const [qqTestMessage, setQqTestMessage] = useState<string | null>(null);

  // 后端运行态信息（只读 + 供应商切换）
  const [providers, setProviders] = useState<ProvidersResponse | null>(null);
  const [qqStatus, setQqStatus] = useState<QqStatusResponse | null>(null);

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
      setQqBotSecretInput('');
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

    return () => {
      active = false;
      controller.abort();
    };
  }, [session, api, lockOut]);

  if (!session) {
    return <PasswordGate onUnlocked={setSession} />;
  }

  const handleSave = async (): Promise<void> => {
    if (!api) return;
    setSaving(true);
    try {
      const result = await api.config.save(session.token, {
        config,
        secrets: {
          llmApiKey: llmApiKeyInput || undefined,
          qqBotSecret: qqBotSecretInput || undefined,
        },
      });
      if (result.ok) {
        setConfig(result.data.config);
        setSecrets(result.data.secrets);
        setLlmApiKeyInput('');
        setQqBotSecretInput('');
        toast.success('配置已保存，重启后端后生效');
      } else if (result.code === 'unauthorized') {
        lockOut(ipcErrorMessage(result.code));
      } else {
        toast.error(ipcErrorMessage(result.code));
      }
    } finally {
      setSaving(false);
      setConfirmSave(false);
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

  return (
    <div className="mx-auto max-w-3xl">
      <header className="mb-4 flex items-center justify-between">
        <div>
          <h1 className="text-lg font-semibold">系统设置</h1>
          <p className="text-xs text-slate-500">
            敏感密钥经系统安全存储加密保存，不在界面回显明文。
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
                LLM Base URL
                <input
                  className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm text-slate-900"
                  placeholder="例如 https://api.deepseek.com/v1"
                  value={config.llmBaseUrl}
                  onChange={(e) => setConfig({ ...config, llmBaseUrl: e.target.value })}
                />
              </label>
              <label className="block text-xs text-slate-600">
                LLM Model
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
                QQ Bot AppID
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
                QQ 目标群 openid
                <input
                  className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm text-slate-900"
                  value={config.qqTargetGroupOpenid}
                  onChange={(e) => setConfig({ ...config, qqTargetGroupOpenid: e.target.value })}
                />
              </label>
              <label className="block text-xs text-slate-600">
                管理员白名单（成员 openid，英文逗号分隔；留空表示拒绝所有指令）
                <input
                  className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm text-slate-900"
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
                <p className="text-xs text-slate-500">
                  后端当前状态：{qqStatus.configured ? '已配置' : '未配置'} · 白名单{' '}
                  {qqStatus.admin_count} 人 · WS {qqStatus.ws_connected ? '已连接' : '未连接'}
                </p>
              )}
            </div>
          )}

          {activeTab === 'general' && (
            <div className="space-y-4">
              <div className="grid grid-cols-2 gap-4">
                <label className="block text-xs text-slate-600">
                  闲鱼通道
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
                  会话存储后端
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
                Redis URL（选择 redis 时生效）
                <input
                  className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm text-slate-900"
                  value={config.redisUrl}
                  onChange={(e) => setConfig({ ...config, redisUrl: e.target.value })}
                />
              </label>

              <div className="grid grid-cols-2 gap-4">
                <label className="block text-xs text-slate-600">
                  每日总结触发时间（HH:MM）
                  <input
                    className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm text-slate-900"
                    value={config.dailySummaryAt}
                    onChange={(e) => setConfig({ ...config, dailySummaryAt: e.target.value })}
                  />
                </label>
                <label className="block text-xs text-slate-600">
                  回复长度上限（字）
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

              <label className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  checked={config.learningEnabled}
                  onChange={(e) => setConfig({ ...config, learningEnabled: e.target.checked })}
                />
                <span>启用本地学习（每日总结、话术库与客户档案）</span>
              </label>

              <label className="block text-xs text-slate-400">
                自动回复频率上限（分钟/条 · 后端待实现）
                <input
                  type="number"
                  disabled
                  placeholder="后端待实现"
                  className="mt-1 w-full cursor-not-allowed rounded-md border border-slate-200 bg-slate-50 px-3 py-1.5 text-sm text-slate-400"
                />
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
            <div className="mt-6 flex justify-end border-t border-slate-100 pt-4">
              <button
                type="button"
                className="rounded-md bg-slate-900 px-4 py-1.5 text-sm text-white hover:bg-slate-700 disabled:opacity-50"
                disabled={saving}
                onClick={() => setConfirmSave(true)}
              >
                {saving ? '保存中…' : '保存配置'}
              </button>
            </div>
          )}
        </div>
      )}

      <ConfirmDialog
        open={confirmSave}
        title="保存配置？"
        confirmLabel="确认保存"
        loading={saving}
        onConfirm={() => void handleSave()}
        onCancel={() => setConfirmSave(false)}
      >
        非敏感项将写入本地配置，密钥将加密存入系统安全存储；修改后需重启后端生效。
      </ConfirmDialog>
    </div>
  );
}
