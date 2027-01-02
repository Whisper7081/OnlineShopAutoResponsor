import { useCallback, useEffect, useState, type FormEvent } from 'react';
import type {
  QqStatusResponse,
  WechatStatusResponse,
  WecomStatusResponse,
} from '../../shared/api';
import {
  DEFAULT_APP_CONFIG,
  type AppConfig,
  type FetchProviderModelsRequest,
  type ProviderModelsResult,
  type SecretStatus,
  type SessionBackendOption,
  type XianyuBackendOption,
} from '../../shared/config';
import { getDesktopAPI } from '../api/desktop';
import { ipcErrorMessage, toUserMessage } from '../api/errors';
import { useAuth } from '../auth/AuthProvider';
import {
  getQqStatus,
  getWechatStatus,
  getWecomStatus,
} from '../api/settings';
import AdapterSchemaPanel from '../components/AdapterSchemaPanel';
import AgentExtensionsPanel from '../components/AgentExtensionsPanel';
import ConfirmDialog from '../components/ConfirmDialog';
import LlmProvidersEditor from '../components/LlmProvidersEditor';
import LlmRuntimePanel from '../components/LlmRuntimePanel';
import McpServersEditor from '../components/McpServersEditor';
import PersonasEditor from '../components/PersonasEditor';
import WechatSettingsForm, { type WechatSecretInputs } from '../components/WechatSettingsForm';
import WecomSettingsForm, { type WecomSecretInputs } from '../components/WecomSettingsForm';
import Button from '../components/ui/Button';
import Icon, { type IconName } from '../components/ui/Icon';
import PageHeader from '../components/ui/PageHeader';
import { toast } from '../stores/toastStore';
import { cn } from '../utils/format';

type SettingsTab =
  | 'llm'
  | 'agent'
  | 'qq'
  | 'wecom'
  | 'wechat'
  | 'adapters'
  | 'general'
  | 'security';
type SaveMode = 'save' | 'save-and-restart' | null;

const TABS: Array<{ id: SettingsTab; label: string }> = [
  { id: 'llm', label: 'LLM 配置' },
  { id: 'agent', label: 'Agent 与扩展' },
  { id: 'qq', label: 'QQ Bot 配置' },
  { id: 'wecom', label: '企业微信 Bot 配置' },
  { id: 'wechat', label: '个人微信配置' },
  { id: 'adapters', label: '通用接入' },
  { id: 'general', label: '通用配置' },
  { id: 'security', label: '安全' },
];

const TAB_ICONS: Record<SettingsTab, IconName> = {
  llm: 'spark',
  agent: 'activity',
  qq: 'qq',
  wecom: 'wecom',
  wechat: 'wechat',
  adapters: 'database',
  general: 'sliders',
  security: 'shieldLock',
};

const TAB_ICON_COLORS: Record<SettingsTab, { idle: string; active: string }> = {
  llm: { idle: 'text-violet-500', active: 'text-violet-600' },
  agent: { idle: 'text-fuchsia-500', active: 'text-fuchsia-600' },
  qq: { idle: 'text-sky-500', active: 'text-sky-600' },
  wecom: { idle: 'text-blue-500', active: 'text-blue-600' },
  wechat: { idle: 'text-emerald-500', active: 'text-emerald-600' },
  adapters: { idle: 'text-teal-500', active: 'text-teal-600' },
  general: { idle: 'text-amber-500', active: 'text-amber-600' },
  security: { idle: 'text-rose-500', active: 'text-rose-600' },
};

const EMPTY_WECOM_SECRET_INPUTS: WecomSecretInputs = {
  botSecret: '',
  webhookUrl: '',
  callbackToken: '',
  callbackEncodingAesKey: '',
};

const EMPTY_WECHAT_SECRET_INPUTS: WechatSecretInputs = {
  notifyTargets: '',
  adminUserIds: '',
};

function declaredEnvNames(raw: string, field: 'api_key_env' | 'auth_header_env'): Set<string> {
  if (!raw.trim()) return new Set<string>();
  try {
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) return new Set<string>();
    const names = new Set<string>();
    for (const item of parsed) {
      if (typeof item !== 'object' || item === null) continue;
      const envName = (item as Record<string, unknown>)[field];
      if (typeof envName === 'string' && envName.trim()) names.add(envName.trim());
    }
    return names;
  } catch {
    return new Set<string>();
  }
}

export default function SettingsPage() {
  const api = getDesktopAPI();
  // 应用级身份验证：验证通过后本次运行持续有效，不再因进入/离开设置页重复验证
  const { session, status: authStatus, lock, refreshStatus } = useAuth();
  const [activeTab, setActiveTab] = useState<SettingsTab>('llm');
  const [config, setConfig] = useState<AppConfig>(DEFAULT_APP_CONFIG);
  const [secrets, setSecrets] = useState<SecretStatus>({
    llmApiKeyConfigured: false,
    qqBotSecretConfigured: false,
    wecomBotSecretConfigured: false,
    wecomWebhookUrlConfigured: false,
    wecomCallbackTokenConfigured: false,
    wecomCallbackEncodingAesKeyConfigured: false,
    wechatNotifyTargetsConfigured: false,
    wechatAdminUserIdsConfigured: false,
    embeddingApiKeyConfigured: false,
  });
  // 密钥输入框留空表示不修改，保存成功后立即清空
  const [llmApiKeyInput, setLlmApiKeyInput] = useState('');
  const [llmProviderKeysInput, setLlmProviderKeysInput] = useState<Record<string, string>>({});
  const [embeddingApiKeyInput, setEmbeddingApiKeyInput] = useState('');
  const [mcpAuthHeadersInput, setMcpAuthHeadersInput] = useState<Record<string, string>>({});
  const [qqBotSecretInput, setQqBotSecretInput] = useState('');
  const [wecomSecretInputs, setWecomSecretInputs] =
    useState<WecomSecretInputs>(EMPTY_WECOM_SECRET_INPUTS);
  const [wechatSecretInputs, setWechatSecretInputs] = useState<WechatSecretInputs>(
    EMPTY_WECHAT_SECRET_INPUTS,
  );
  const [loadingConfig, setLoadingConfig] = useState(false);
  const [saveMode, setSaveMode] = useState<SaveMode>(null);
  const [saving, setSaving] = useState(false);
  const [testingQq, setTestingQq] = useState(false);
  const [qqTestMessage, setQqTestMessage] = useState<string | null>(null);
  const [refreshingWechat, setRefreshingWechat] = useState(false);

  // 后端运行态信息（只读）
  const [qqStatus, setQqStatus] = useState<QqStatusResponse | null>(null);
  const [wecomStatus, setWecomStatus] = useState<WecomStatusResponse | null>(null);
  const [wechatStatus, setWechatStatus] = useState<WechatStatusResponse | null>(null);

  // 安全 Tab：修改管理密码
  const [currentPwd, setCurrentPwd] = useState('');
  const [newPwd, setNewPwd] = useState('');
  const [confirmPwd, setConfirmPwd] = useState('');
  const [changingPwd, setChangingPwd] = useState(false);

  // 安全 Tab：找回密码问题与受信任设备
  const [recoveryQuestion, setRecoveryQuestion] = useState('');
  const [recoveryAnswer, setRecoveryAnswer] = useState('');
  const [savingRecovery, setSavingRecovery] = useState(false);
  const [togglingDevice, setTogglingDevice] = useState(false);

  useEffect(() => {
    if (authStatus?.recoveryQuestion) setRecoveryQuestion(authStatus.recoveryQuestion);
  }, [authStatus?.recoveryQuestion]);

  const reloadConfigSnapshot = useCallback(async (): Promise<void> => {
    if (!api || !session) return;
    const result = await api.config.read(session.token);
    if (result.ok) {
      setConfig(result.data.config);
      setSecrets(result.data.secrets);
    } else if (result.code === 'unauthorized') {
      void lock();
    }
  }, [api, session, lock]);

  const handleFetchProviderModels = useCallback(
    async (request: FetchProviderModelsRequest): Promise<ProviderModelsResult> => {
      if (!api || !session) {
        return { ok: false, models: [], message: '登录会话不可用，请重新验证身份' };
      }
      const result = await api.config.fetchProviderModels(session.token, request);
      if (result.ok) return result.data;
      if (result.code === 'unauthorized') {
        void lock();
        return { ok: false, models: [], message: '登录已失效，请重新验证身份' };
      }
      return { ok: false, models: [], message: ipcErrorMessage(result.code) };
    },
    [api, session, lock],
  );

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
        void lock();
      } else {
        toast.error(ipcErrorMessage(result.code));
      }
      setLoadingConfig(false);
    });

    const controller = new AbortController();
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
    return () => {
      active = false;
      controller.abort();
    };
  }, [session, api, lock]);

  const handleSave = async (): Promise<void> => {
    if (!api || !saveMode || !session) return;
    const shouldRestart = saveMode === 'save-and-restart';
    setSaving(true);
    try {
      const providerEnvNames = declaredEnvNames(config.llmProvidersJson, 'api_key_env');
      const mcpEnvNames = declaredEnvNames(config.mcpServersJson, 'auth_header_env');
      const llmProviderKeys = Object.fromEntries(
        Object.entries(llmProviderKeysInput).filter(
          ([envName, value]) => value.trim() !== '' && providerEnvNames.has(envName),
        ),
      );
      const mcpAuthHeaders = Object.fromEntries(
        Object.entries(mcpAuthHeadersInput).filter(
          ([envName, value]) => value.trim() !== '' && mcpEnvNames.has(envName),
        ),
      );
      const result = await api.config.save(session.token, {
        config,
        secrets: {
          llmApiKey: llmApiKeyInput || undefined,
          llmProviderKeys,
          embeddingApiKey: embeddingApiKeyInput || undefined,
          mcpAuthHeaders,
          qqBotSecret: qqBotSecretInput || undefined,
          wecomBotSecret: wecomSecretInputs.botSecret || undefined,
          wecomWebhookUrl: wecomSecretInputs.webhookUrl || undefined,
          wecomCallbackToken: wecomSecretInputs.callbackToken || undefined,
          wecomCallbackEncodingAesKey: wecomSecretInputs.callbackEncodingAesKey || undefined,
          wechatNotifyTargets: wechatSecretInputs.notifyTargets || undefined,
          wechatAdminUserIds: wechatSecretInputs.adminUserIds || undefined,
        },
      });
      if (!result.ok) {
        if (result.code === 'unauthorized') void lock();
        else toast.error(ipcErrorMessage(result.code));
        return;
      }
      setConfig(result.data.config);
      setSecrets(result.data.secrets);
      setLlmApiKeyInput('');
      setLlmProviderKeysInput({});
      setEmbeddingApiKeyInput('');
      setMcpAuthHeadersInput({});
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
    if (!api || !session) return;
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
        void lock();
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

  const handleChangePassword = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault();
    if (!api || !session) return;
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
        void refreshStatus();
      } else if (result.code === 'unauthorized') {
        void lock();
      } else {
        toast.error(ipcErrorMessage(result.code));
      }
    } finally {
      setChangingPwd(false);
    }
  };

  const handleSaveRecovery = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault();
    if (!api || !session) return;
    if (recoveryQuestion.trim().length < 2) {
      toast.error('请填写找回密码的问题（至少 2 个字）');
      return;
    }
    if (recoveryAnswer.trim().length < 2) {
      toast.error('请填写找回密码的答案（至少 2 个字）');
      return;
    }
    setSavingRecovery(true);
    try {
      const result = await api.auth.setRecovery(
        session.token,
        recoveryQuestion.trim(),
        recoveryAnswer,
      );
      setRecoveryAnswer('');
      if (result.ok) {
        toast.success('找回密码的问题与答案已更新');
        await refreshStatus();
      } else if (result.code === 'unauthorized') {
        void lock();
      } else {
        toast.error(ipcErrorMessage(result.code));
      }
    } finally {
      setSavingRecovery(false);
    }
  };

  const handleToggleTrustedDevice = async (): Promise<void> => {
    if (!api || !session || !authStatus) return;
    setTogglingDevice(true);
    try {
      const result = authStatus.trustedDevice
        ? await api.auth.forgetDevice(session.token)
        : await api.auth.rememberDevice(session.token);
      if (result.ok) {
        toast.success(
          authStatus.trustedDevice ? '已关闭自动登录，下次打开需输入密码' : '已记住此设备，下次打开将自动登录',
        );
        await refreshStatus();
      } else if (result.code === 'unauthorized') {
        void lock();
      } else {
        toast.error(ipcErrorMessage(result.code));
      }
    } finally {
      setTogglingDevice(false);
    }
  };

  return (
    <div className="page-shell max-w-5xl">
      <PageHeader
        eyebrow="通道与配置"
        title="系统设置"
        description="所有后端环境变量均在此配置，无需手改 .env；密钥经系统安全存储加密保存且不回显。"
        actions={
          <Button
            variant="secondary"
            size="sm"
            icon={<Icon name="lock" size={14} />}
            onClick={() => void lock()}
          >
            立即锁定
          </Button>
        }
      />

      <div
        className="mb-4 flex shrink-0 gap-1 overflow-x-auto rounded-2xl border border-slate-200/80 bg-white/90 p-1.5 shadow-card"
        role="tablist"
        aria-label="设置分组"
      >
        {TABS.map((tab) => {
          const selected = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={selected}
              className={cn(
                'flex shrink-0 items-center gap-2 whitespace-nowrap rounded-xl px-3.5 py-2 text-sm transition-all duration-150',
                selected
                  ? 'bg-accent-50 font-medium text-accent-700 shadow-[inset_0_0_0_1px_rgb(199_210_254/0.8)]'
                  : 'text-slate-600 hover:bg-slate-100/80 hover:text-slate-900',
              )}
              onClick={() => setActiveTab(tab.id)}
            >
              <Icon
                name={TAB_ICONS[tab.id]}
                size={15}
                className={selected ? TAB_ICON_COLORS[tab.id].active : TAB_ICON_COLORS[tab.id].idle}
              />
              {tab.label}
            </button>
          );
        })}
      </div>

      {loadingConfig ? (
        <p className="text-sm text-slate-500">正在加载配置…</p>
      ) : (
        <div className="card mb-6 shrink-0 p-5">
          {activeTab === 'llm' && (
            <div className="space-y-5">
              <label className="block text-xs text-slate-600">
                LLM Base URL（LLM_BASE_URL）
                <input
                  className="input mt-1"
                  placeholder="例如 https://api.deepseek.com/v1"
                  value={config.llmBaseUrl}
                  onChange={(e) => setConfig({ ...config, llmBaseUrl: e.target.value })}
                />
              </label>
              <label className="block text-xs text-slate-600">
                LLM Model（LLM_MODEL）
                <input
                  className="input mt-1"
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
                  className="input mt-1"
                  placeholder="留空表示不修改"
                  value={llmApiKeyInput}
                  onChange={(e) => setLlmApiKeyInput(e.target.value)}
                />
              </label>

              <div className="border-t border-slate-100 pt-4">
                <LlmProvidersEditor
                  value={config.llmProvidersJson}
                  onChange={(value) =>
                    setConfig((prev) => ({ ...prev, llmProvidersJson: value }))
                  }
                  providerKeysInput={llmProviderKeysInput}
                  onProviderKeyChange={(envName, value) =>
                    setLlmProviderKeysInput((prev) => ({ ...prev, [envName]: value }))
                  }
                  configuredKeys={secrets.llmProviderKeysConfigured}
                  onFetchModels={handleFetchProviderModels}
                />
              </div>

              <details className="rounded-lg border border-slate-100 bg-slate-50/60 p-3">
                <summary className="cursor-pointer text-xs font-medium text-slate-700">
                  高级选项（单供应商默认值、超时与附加参数）
                </summary>
                <div className="mt-3 space-y-3">
                  <div className="grid grid-cols-2 gap-3">
                    <label className="block text-xs text-slate-600">
                      请求超时（秒，LLM_TIMEOUT_SECONDS）
                      <input
                        type="number"
                        min={1}
                        max={300}
                        className="input mt-1"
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
                        className="input mt-1"
                        placeholder="留空按 priority 顺序选用"
                        value={config.llmProvider}
                        onChange={(e) => setConfig({ ...config, llmProvider: e.target.value })}
                      />
                    </label>
                  </div>
                  <label className="block text-xs text-slate-600">
                    厂商附加请求参数 JSON（LLM_EXTRA_BODY）
                    <input
                      className="input mt-1 font-mono text-xs"
                      placeholder='{"thinking": {"type": "disabled"}}'
                      value={config.llmExtraBody}
                      onChange={(e) => setConfig({ ...config, llmExtraBody: e.target.value })}
                    />
                  </label>
                </div>
              </details>

              <div className="border-t border-slate-100 pt-4">
                <LlmRuntimePanel />
              </div>
            </div>
          )}

          {activeTab === 'agent' && (
            <div className="space-y-5">
              <section className="space-y-3">
                <div>
                  <h3 className="text-sm font-semibold text-slate-900">核心能力开关</h3>
                  <p className="mt-0.5 text-xs text-slate-500">
                    保存后需要重启后端生效；受控 Tool-Calling 始终使用白名单工具与最大步数上限。
                  </p>
                </div>
                <div className="grid gap-3 md:grid-cols-2">
                  <label className="flex items-center gap-2 rounded-lg border border-slate-200 px-3 py-2.5 text-xs text-slate-700">
                    <input
                      type="checkbox"
                      checked={config.agentToolCallingEnabled}
                      onChange={(e) =>
                        setConfig({ ...config, agentToolCallingEnabled: e.target.checked })
                      }
                    />
                    <span>启用受控 Tool-Calling Agent（AGENT_TOOL_CALLING_ENABLED）</span>
                  </label>
                  <label className="flex items-center gap-2 rounded-lg border border-slate-200 px-3 py-2.5 text-xs text-slate-700">
                    <input
                      type="checkbox"
                      checked={config.visionUnderstandingEnabled}
                      onChange={(e) =>
                        setConfig({ ...config, visionUnderstandingEnabled: e.target.checked })
                      }
                    />
                    <span>启用多模态识图（VISION_UNDERSTANDING_ENABLED）</span>
                  </label>
                  <label className="flex items-center gap-2 rounded-lg border border-slate-200 px-3 py-2.5 text-xs text-slate-700">
                    <input
                      type="checkbox"
                      checked={config.humanlikeSplitReplyEnabled}
                      onChange={(e) =>
                        setConfig({ ...config, humanlikeSplitReplyEnabled: e.target.checked })
                      }
                    />
                    <span>启用拟人分段回复（HUMANLIKE_SPLIT_REPLY_ENABLED）</span>
                  </label>
                  <label className="block text-xs text-slate-600">
                    Tool-Calling 最大步数（1-12，AGENT_TOOL_MAX_STEPS）
                    <input
                      type="number"
                      min={1}
                      max={12}
                      className="input input-sm mt-1"
                      value={config.agentToolMaxSteps}
                      onChange={(e) =>
                        setConfig({
                          ...config,
                          agentToolMaxSteps: Number(e.target.value) || 4,
                        })
                      }
                    />
                  </label>
                </div>
              </section>

              <section className="space-y-3 rounded-xl border border-slate-200 bg-slate-50/50 p-3.5">
                <div>
                  <h3 className="text-sm font-semibold text-slate-900">RAG Embedding</h3>
                  <p className="mt-0.5 text-[11px] leading-relaxed text-slate-500">
                    留空 Base URL / Model 时沿用单供应商默认值或纯中文 BM25；API Key
                    仅通过系统安全存储加密保存，不回显。
                  </p>
                </div>
                <div className="grid gap-3 md:grid-cols-2">
                  <label className="block text-xs text-slate-600">
                    Embedding Base URL（EMBEDDING_BASE_URL）
                    <input
                      className="input input-sm mt-1"
                      placeholder="https://api.example.com/v1"
                      value={config.embeddingBaseUrl}
                      onChange={(e) =>
                        setConfig({ ...config, embeddingBaseUrl: e.target.value })
                      }
                    />
                  </label>
                  <label className="block text-xs text-slate-600">
                    Embedding Model（EMBEDDING_MODEL）
                    <input
                      className="input input-sm mt-1"
                      placeholder="留空使用 BM25"
                      value={config.embeddingModel}
                      onChange={(e) => setConfig({ ...config, embeddingModel: e.target.value })}
                    />
                  </label>
                </div>
                <label className="block text-xs text-slate-600">
                  Embedding API Key（状态：
                  {secrets.embeddingApiKeyConfigured ? '已配置' : '未配置'}）
                  <input
                    type="password"
                    autoComplete="off"
                    className="input input-sm mt-1"
                    placeholder="留空表示不修改"
                    value={embeddingApiKeyInput}
                    onChange={(e) => setEmbeddingApiKeyInput(e.target.value)}
                  />
                </label>
              </section>

              <section className="border-t border-slate-100 pt-4">
                <McpServersEditor
                  value={config.mcpServersJson}
                  onChange={(value) => setConfig((prev) => ({ ...prev, mcpServersJson: value }))}
                  authHeadersInput={mcpAuthHeadersInput}
                  onAuthHeaderChange={(envName, value) =>
                    setMcpAuthHeadersInput((prev) => ({ ...prev, [envName]: value }))
                  }
                  configuredHeaders={secrets.mcpAuthHeadersConfigured}
                />
              </section>

              <section className="border-t border-slate-100 pt-4">
                <PersonasEditor
                  value={config.agentPersonasJson}
                  onChange={(value) =>
                    setConfig((prev) => ({ ...prev, agentPersonasJson: value }))
                  }
                />
              </section>
            </div>
          )}

          {activeTab === 'qq' && (
            <div className="space-y-4">
              <label className="block text-xs text-slate-600">
                QQ Bot AppID（QQ_BOT_APPID）
                <input
                  className="input mt-1"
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
                  className="input mt-1"
                  placeholder="留空表示不修改；AppSecret 同时用于取 access_token 与回调签名"
                  value={qqBotSecretInput}
                  onChange={(e) => setQqBotSecretInput(e.target.value)}
                />
              </label>
              <label className="block text-xs text-slate-600">
                QQ 目标群 openid（QQ_TARGET_GROUP_OPENID）
                <input
                  className="input mt-1"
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
                  className="input mt-1 disabled:bg-slate-50 disabled:text-slate-400"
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

              <details className="rounded-lg border border-slate-100 bg-slate-50/60 p-3">
                <summary className="cursor-pointer text-xs font-medium text-slate-700">
                  高级选项（接口地址、WS 参数与限流）
                </summary>
                <div className="mt-3 space-y-3">
                  <div className="grid grid-cols-2 gap-3">
                    <label className="block text-xs text-slate-600">
                      QQ API 域名（QQ_API_BASE）
                      <input
                        className="input input-sm mt-1"
                        value={config.qqApiBase}
                        onChange={(e) => setConfig({ ...config, qqApiBase: e.target.value })}
                      />
                    </label>
                    <label className="block text-xs text-slate-600">
                      QQ 鉴权地址（QQ_TOKEN_URL）
                      <input
                        className="input input-sm mt-1"
                        value={config.qqTokenUrl}
                        onChange={(e) => setConfig({ ...config, qqTokenUrl: e.target.value })}
                      />
                    </label>
                  </div>
                  <div className="grid grid-cols-2 gap-3">
                    <label className="block text-xs text-slate-600">
                      WebSocket 网关地址（QQ_WS_URL）
                      <input
                        className="input input-sm mt-1"
                        value={config.qqWsUrl}
                        onChange={(e) => setConfig({ ...config, qqWsUrl: e.target.value })}
                      />
                    </label>
                    <label className="block text-xs text-slate-600">
                      WS 订阅 Intents（QQ_WS_INTENTS）
                      <input
                        type="number"
                        className="input input-sm mt-1"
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
                        className="input input-sm mt-1"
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
                        className="input input-sm mt-1"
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
                        className="input input-sm mt-1"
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
                        className="input input-sm mt-1"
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
                        className="input input-sm mt-1"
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
                        className="input input-sm mt-1"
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
                        className="input input-sm mt-1"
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
                  className="btn btn-secondary"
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
              refreshing={refreshingWechat}
              onConfigChange={(patch) => setConfig((prev) => ({ ...prev, ...patch }))}
              onSecretInputChange={(patch) =>
                setWechatSecretInputs((prev) => ({ ...prev, ...patch }))
              }
              onRefreshStatus={() => void handleRefreshWechatStatus()}
            />
          )}

          {activeTab === 'adapters' && (
        <div className="space-y-4">
          <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-card">
            <AdapterSchemaPanel onPersisted={reloadConfigSnapshot} />
          </section>
          <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-card">
            <AgentExtensionsPanel />
          </section>
        </div>
      )}

      {activeTab === 'general' && (
            <div className="space-y-4">
              <div className="grid grid-cols-2 gap-4">
                <label className="block text-xs text-slate-600">
                  闲鱼通道（XIANYU_BACKEND）
                  <select
                    className="input mt-1"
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
                    className="input mt-1"
                    value={config.sessionBackend}
                    onChange={(e) =>
                      setConfig({
                        ...config,
                        sessionBackend: e.target.value as SessionBackendOption,
                      })
                    }
                  >
                    <option value="sqlite">sqlite（本地持久化，推荐）</option>
                    <option value="memory">memory（仅开发测试，重启丢失状态）</option>
                    <option value="redis">redis（Redis）</option>
                  </select>
                </label>
              </div>

              <label className="block text-xs text-slate-600">
                Redis URL（REDIS_URL，选择 redis 时生效）
                <input
                  className="input mt-1 disabled:bg-slate-50 disabled:text-slate-400"
                  disabled={config.sessionBackend !== 'redis'}
                  value={config.redisUrl}
                  onChange={(e) => setConfig({ ...config, redisUrl: e.target.value })}
                />
              </label>

              <div className="grid grid-cols-2 gap-4">
                <label className="block text-xs text-slate-600">
                  每日总结触发时间（HH:MM，DAILY_SUMMARY_AT）
                  <input
                    className="input mt-1"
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
                    className="input mt-1"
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

              <details className="rounded-lg border border-slate-100 bg-slate-50/60 p-3">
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
                        className="input input-sm mt-1"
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
                        className="input input-sm mt-1"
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
                        className="input input-sm mt-1"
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
                        className="input input-sm mt-1"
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
                        className="input input-sm mt-1"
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
                        className="input input-sm mt-1"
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
                      className="input input-sm mt-1"
                      placeholder="留空自动使用默认路径"
                      value={config.replyRulesPath}
                      onChange={(e) => setConfig({ ...config, replyRulesPath: e.target.value })}
                    />
                  </label>
                  <label className="block text-xs text-slate-600">
                    审计日志路径（AUDIT_LOG_PATH，留空使用默认）
                    <input
                      className="input input-sm mt-1"
                      placeholder="留空自动使用默认路径"
                      value={config.auditLogPath}
                      onChange={(e) => setConfig({ ...config, auditLogPath: e.target.value })}
                    />
                  </label>
                  <label className="block text-xs text-slate-600">
                    学习数据目录（LEARNING_DATA_DIR，留空使用默认）
                    <input
                      className="input input-sm mt-1"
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
                      className="input input-sm mt-1"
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

              <div className="space-y-2 rounded-lg border border-slate-100 bg-slate-50/60 p-3">
                <div className="text-xs font-medium text-slate-700">
                  鱼小铺看板抓取（P3 · @experimental · 只读）
                </div>
                <label className="flex items-center gap-2 text-xs text-slate-600">
                  <input
                    type="checkbox"
                    checked={config.dashboardEnabled}
                    onChange={(e) => setConfig({ ...config, dashboardEnabled: e.target.checked })}
                  />
                  <span>启用看板抓取（DASHBOARD_ENABLED）</span>
                </label>
                <label className="block text-xs text-slate-600">
                  看板地址（DASHBOARD_URL）
                  <input
                    className="input input-sm mt-1"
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
                      className="input input-sm mt-1"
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
                  独立进程运行，优先使用系统 Edge/Chrome；数值为抓取值，不是闲鱼官方 API
                  数据，也不驱动自动决策。
                </p>
              </div>

              <label className="block text-xs text-slate-600">
                跨渠道回复汇报聚合窗口（秒，0 = 逐条汇报）
                <input
                  type="number"
                  min={0}
                  max={3600}
                  className="input mt-1"
                  value={config.replyReportWindowSeconds}
                  onChange={(e) =>
                    setConfig({
                      ...config,
                      replyReportWindowSeconds: Number(e.target.value) || 0,
                    })
                  }
                />
                <span className="mt-1 block text-[11px] text-slate-400">
                  窗口内的人工回复合并成一条 QQ 群汇报，避免占用机器人主动消息额度；0
                  表示每条单独汇报。
                </span>
              </label>

              <label className="block text-xs text-slate-600">
                自动回复频率上限（条/分钟，0 = 不限制）
                <input
                  type="number"
                  min={0}
                  max={600}
                  className="input mt-1"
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
            <div className="space-y-6">
              <section className="flex flex-wrap items-start justify-between gap-4">
                <div className="max-w-xl">
                  <h3 className="text-sm font-semibold text-slate-900">受信任设备</h3>
                  <p className="mt-1 text-xs leading-relaxed text-slate-500">
                    开启后，下次打开应用将在这台设备上自动登录，无需再次输入密码。标记保存在本机系统安全存储中，不会写入明文配置；修改或找回密码后会自动关闭。
                  </p>
                  <p className="mt-2 text-xs text-slate-600">
                    当前状态：
                    <span
                      className={
                        authStatus?.trustedDevice
                          ? 'font-medium text-emerald-700'
                          : 'font-medium text-slate-500'
                      }
                    >
                      {authStatus?.trustedDevice ? '已记住此设备' : '未记住此设备'}
                    </span>
                  </p>
                </div>
                <Button
                  size="sm"
                  variant={authStatus?.trustedDevice ? 'secondary' : 'primary'}
                  loading={togglingDevice}
                  onClick={() => void handleToggleTrustedDevice()}
                >
                  {authStatus?.trustedDevice ? '关闭自动登录' : '记住此设备'}
                </Button>
              </section>

              <section className="border-t border-slate-100 pt-5">
                <h3 className="text-sm font-semibold text-slate-900">修改管理密码</h3>
                <p className="mt-1 text-xs text-slate-500">
                  修改后当前运行中的会话保持有效，下次启动需要重新输入新密码。
                </p>
                <form
                  className="mt-3 grid gap-3 sm:grid-cols-3"
                  onSubmit={(e) => void handleChangePassword(e)}
                >
                  <label className="block text-xs text-slate-600">
                    当前管理密码
                    <input
                      type="password"
                      autoComplete="current-password"
                      className="input mt-1"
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
                      className="input mt-1"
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
                      className="input mt-1"
                      value={confirmPwd}
                      disabled={changingPwd}
                      onChange={(e) => setConfirmPwd(e.target.value)}
                    />
                  </label>
                  <div className="sm:col-span-3">
                    <button type="submit" className="btn btn-primary" disabled={changingPwd}>
                      {changingPwd ? '保存中…' : '更新管理密码'}
                    </button>
                  </div>
                </form>
              </section>

              <section className="border-t border-slate-100 pt-5">
                <h3 className="text-sm font-semibold text-slate-900">找回密码问题和答案</h3>
                <p className="mt-1 text-xs leading-relaxed text-slate-500">
                  忘记密码时可通过回答问题重置密码。答案只保存不可逆哈希，不会回显。
                  <span className="ml-1 font-medium text-slate-600">
                    状态：{authStatus?.hasRecovery ? '已设置' : '未设置'}
                  </span>
                </p>
                <form className="mt-3 grid gap-3 sm:grid-cols-2" onSubmit={(e) => void handleSaveRecovery(e)}>
                  <label className="block text-xs text-slate-600">
                    找回密码的问题
                    <input
                      className="input mt-1"
                      maxLength={100}
                      placeholder="例如：我的第一只宠物叫什么？"
                      value={recoveryQuestion}
                      disabled={savingRecovery}
                      onChange={(e) => setRecoveryQuestion(e.target.value)}
                    />
                  </label>
                  <label className="block text-xs text-slate-600">
                    {authStatus?.hasRecovery ? '新的找回答案（至少 2 个字，不会回显）' : '找回答案'}
                    <input
                      type="password"
                      autoComplete="off"
                      className="input mt-1"
                      maxLength={128}
                      value={recoveryAnswer}
                      disabled={savingRecovery}
                      onChange={(e) => setRecoveryAnswer(e.target.value)}
                    />
                  </label>
                  <div className="sm:col-span-2">
                    <button type="submit" className="btn btn-secondary" disabled={savingRecovery}>
                      {savingRecovery ? '保存中…' : '保存找回问题'}
                    </button>
                  </div>
                </form>
              </section>
            </div>
          )}

          {activeTab !== 'security' && (
            <div className="mt-6 flex justify-end gap-2 border-t border-slate-100 pt-4">
              <button
                type="button"
                className="btn btn-secondary"
                disabled={saving}
                onClick={() => setSaveMode('save')}
              >
                {saving ? '保存中…' : '保存配置'}
              </button>
              <button
                type="button"
                className="btn btn-primary"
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
