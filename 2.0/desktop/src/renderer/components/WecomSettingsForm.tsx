import type { WecomStatusResponse } from '../../shared/api';
import type { AppConfig, SecretStatus, WecomNotifyTransportOption } from '../../shared/config';

export interface WecomSecretInputs {
  botSecret: string;
  webhookUrl: string;
  callbackToken: string;
  callbackEncodingAesKey: string;
}

interface WecomSettingsFormProps {
  config: AppConfig;
  secrets: SecretStatus;
  secretInputs: WecomSecretInputs;
  wecomStatus: WecomStatusResponse | null;
  onConfigChange: (patch: Partial<AppConfig>) => void;
  onSecretInputChange: (patch: Partial<WecomSecretInputs>) => void;
}

const TRANSPORT_LABELS: Record<string, string> = {
  websocket: 'WebSocket 长连接',
  callback: 'URL 回调',
  webhook: '仅群机器人 Webhook',
  disabled: '未启用',
};

export default function WecomSettingsForm({
  config,
  secrets,
  secretInputs,
  wecomStatus,
  onConfigChange,
  onSecretInputChange,
}: WecomSettingsFormProps) {
  return (
    <div className="space-y-4">
      <div className="rounded-md border border-amber-200 bg-amber-50 p-3 text-xs text-amber-800">
        仅支持企业微信官方能力（<strong>企业内部群</strong>，不支持外部群与个人微信）。同一 BotID
        同时只能保持一条 WebSocket 长连接，为避免踢掉在线连接，本页不提供临时「测试连接」按钮。
      </div>

      <label className="block text-xs text-slate-600">
        智能机器人 BotID（WECOM_BOT_ID）
        <input
          className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm text-slate-900"
          value={config.wecomBotId}
          onChange={(e) => onConfigChange({ wecomBotId: e.target.value })}
        />
      </label>

      <label className="block text-xs text-slate-600">
        <span>
          智能机器人 Secret（WECOM_BOT_SECRET，状态：
          {secrets.wecomBotSecretConfigured ? '已配置' : '未配置'}）
        </span>
        <input
          type="password"
          autoComplete="off"
          className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm text-slate-900"
          placeholder="留空表示不修改"
          value={secretInputs.botSecret}
          onChange={(e) => onSecretInputChange({ botSecret: e.target.value })}
        />
      </label>

      <label className="block text-xs text-slate-600">
        目标内部群 chatid（WECOM_TARGET_CHAT_ID）
        <input
          className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm text-slate-900"
          value={config.wecomTargetChatId}
          onChange={(e) => onConfigChange({ wecomTargetChatId: e.target.value })}
        />
      </label>

      <label className="flex items-center gap-2 text-sm">
        <input
          type="checkbox"
          checked={config.wecomAllowAllGroupMembers}
          onChange={(e) => onConfigChange({ wecomAllowAllGroupMembers: e.target.checked })}
        />
        <span>允许群内所有成员使用（免白名单，仅建议用于企业内部群）</span>
      </label>

      <label className="block text-xs text-slate-600">
        管理员白名单 userid（WECOM_ADMIN_USER_IDS，逗号分隔）
        <input
          className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm text-slate-900 disabled:bg-slate-50 disabled:text-slate-400"
          disabled={config.wecomAllowAllGroupMembers}
          value={config.wecomAdminUserIds}
          onChange={(e) => onConfigChange({ wecomAdminUserIds: e.target.value })}
        />
      </label>

      <div className="grid grid-cols-1 gap-3 border-t border-slate-100 pt-3 sm:grid-cols-3">
        <label className="block text-xs text-slate-600">
          通知传输方式（WECOM_NOTIFY_TRANSPORT）
          <select
            className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm text-slate-900"
            value={config.wecomNotifyTransport}
            onChange={(e) =>
              onConfigChange({
                wecomNotifyTransport: e.target.value as WecomNotifyTransportOption,
              })
            }
          >
            <option value="auto">auto（优先 webhook）</option>
            <option value="webhook">webhook（仅群机器人）</option>
            <option value="bot">bot（仅智能机器人推送）</option>
          </select>
        </label>
        <label className="block text-xs text-slate-600 sm:col-span-2">
          <span>
            群机器人 Webhook URL（WECOM_WEBHOOK_URL，状态：
            {secrets.wecomWebhookUrlConfigured ? '已配置' : '未配置'}）
          </span>
          <input
            type="password"
            autoComplete="off"
            className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm text-slate-900"
            placeholder="留空表示不修改；URL 含密钥，经系统安全存储加密保存"
            value={secretInputs.webhookUrl}
            onChange={(e) => onSecretInputChange({ webhookUrl: e.target.value })}
          />
        </label>
      </div>

      <div className="grid grid-cols-2 gap-3 pt-1 text-sm">
        <label className="flex items-center gap-2">
          <input
            type="checkbox"
            checked={config.wecomWsEnabled}
            onChange={(e) => onConfigChange({ wecomWsEnabled: e.target.checked })}
          />
          <span>启用 WebSocket 长连接</span>
        </label>
        <label className="flex items-center gap-2">
          <input
            type="checkbox"
            checked={config.wecomNlEnabled}
            onChange={(e) => onConfigChange({ wecomNlEnabled: e.target.checked })}
          />
          <span>启用群自然语言指令</span>
        </label>
        <label className="flex items-center gap-2">
          <input
            type="checkbox"
            checked={config.wecomChatEnabled}
            onChange={(e) => onConfigChange({ wecomChatEnabled: e.target.checked })}
          />
          <span>启用群内答疑</span>
        </label>
        <label className="flex items-center gap-2">
          <input
            type="checkbox"
            checked={config.wecomChatContextEnabled}
            onChange={(e) => onConfigChange({ wecomChatContextEnabled: e.target.checked })}
          />
          <span>群答疑附带买家上下文</span>
        </label>
      </div>

      <details className="rounded-md border border-slate-200 bg-slate-50 p-3">
        <summary className="cursor-pointer text-xs font-medium text-slate-700">
          URL 回调模式（公网回调 / P2，关闭长连接时需完整填写）
        </summary>
        <div className="mt-3 space-y-3">
          <p className="text-[11px] text-slate-500">
            对应后端 <code className="rounded bg-slate-100 px-1">GET/POST /api/wecom/events</code>
            。若将「启用 WebSocket 长连接」关闭，必须同时配置 Token、EncodingAESKey 与目标群
            chatid。
          </p>
          <label className="block text-xs text-slate-600">
            <span>
              回调 Token（WECOM_CALLBACK_TOKEN，状态：
              {secrets.wecomCallbackTokenConfigured ? '已配置' : '未配置'}）
            </span>
            <input
              type="password"
              autoComplete="off"
              className="mt-1 w-full rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm text-slate-900"
              placeholder="留空表示不修改"
              value={secretInputs.callbackToken}
              onChange={(e) => onSecretInputChange({ callbackToken: e.target.value })}
            />
          </label>
          <label className="block text-xs text-slate-600">
            <span>
              EncodingAESKey（WECOM_CALLBACK_ENCODING_AES_KEY，状态：
              {secrets.wecomCallbackEncodingAesKeyConfigured ? '已配置' : '未配置'}）
            </span>
            <input
              type="password"
              autoComplete="off"
              className="mt-1 w-full rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm text-slate-900"
              placeholder="留空表示不修改（43 位 Base64，解码后为 32 字节）"
              value={secretInputs.callbackEncodingAesKey}
              onChange={(e) => onSecretInputChange({ callbackEncodingAesKey: e.target.value })}
            />
          </label>
          <label className="block text-xs text-slate-600">
            Receive ID（WECOM_CALLBACK_RECEIVE_ID，可选，用于校验解密后来源）
            <input
              className="mt-1 w-full rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm text-slate-900"
              placeholder="留空跳过来源 ID 校验"
              value={config.wecomCallbackReceiveId}
              onChange={(e) => onConfigChange({ wecomCallbackReceiveId: e.target.value })}
            />
          </label>
        </div>
      </details>

      <details className="rounded-md border border-slate-200 bg-slate-50 p-3">
        <summary className="cursor-pointer text-xs font-medium text-slate-700">
          高级选项（WS 地址、心跳、重试、超时与限流）
        </summary>
        <div className="mt-3 space-y-3">
          <div className="grid grid-cols-2 gap-3">
            <label className="block text-xs text-slate-600">
              WebSocket 地址（WECOM_WS_URL）
              <input
                className="mt-1 w-full rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs text-slate-900"
                value={config.wecomWsUrl}
                onChange={(e) => onConfigChange({ wecomWsUrl: e.target.value })}
              />
            </label>
            <label className="block text-xs text-slate-600">
              心跳间隔（秒，WECOM_WS_HEARTBEAT_SECONDS）
              <input
                type="number"
                min={5}
                max={300}
                className="mt-1 w-full rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs text-slate-900"
                value={config.wecomWsHeartbeatSeconds}
                onChange={(e) =>
                  onConfigChange({ wecomWsHeartbeatSeconds: Number(e.target.value) || 30 })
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
                value={config.wecomMaxSendAttempts}
                onChange={(e) =>
                  onConfigChange({ wecomMaxSendAttempts: Number(e.target.value) || 3 })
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
                value={config.wecomSendTimeoutSeconds}
                onChange={(e) =>
                  onConfigChange({ wecomSendTimeoutSeconds: Number(e.target.value) || 10 })
                }
              />
            </label>
            <label className="block text-xs text-slate-600">
              通知字数上限
              <input
                type="number"
                min={50}
                max={20480}
                className="mt-1 w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900"
                value={config.wecomNotifyTextLimit}
                onChange={(e) =>
                  onConfigChange({ wecomNotifyTextLimit: Number(e.target.value) || 4000 })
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
                value={config.wecomNlConfirmTtlSeconds}
                onChange={(e) =>
                  onConfigChange({ wecomNlConfirmTtlSeconds: Number(e.target.value) || 120 })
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
                value={config.wecomChatMaxChars}
                onChange={(e) =>
                  onConfigChange({ wecomChatMaxChars: Number(e.target.value) || 300 })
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
                value={config.wecomChatMinIntervalSeconds}
                onChange={(e) =>
                  onConfigChange({ wecomChatMinIntervalSeconds: Number(e.target.value) || 0 })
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
                value={config.wecomChatGroupPerMinute}
                onChange={(e) =>
                  onConfigChange({ wecomChatGroupPerMinute: Number(e.target.value) || 20 })
                }
              />
            </label>
          </div>
        </div>
      </details>

      {wecomStatus && (
        <div className="space-y-1 border-t border-slate-100 pt-3 text-xs text-slate-500">
          <p>
            后端当前状态：{wecomStatus.configured ? '已配置' : '未配置'} · 接入模式{' '}
            {TRANSPORT_LABELS[wecomStatus.transport] ?? wecomStatus.transport} · 白名单{' '}
            {wecomStatus.admin_count} 人 · 群指令{' '}
            {wecomStatus.commands_ready ? '已就绪' : '未就绪'} · WS{' '}
            {wecomStatus.ws_connected ? '已连接' : '未连接'} · URL 回调{' '}
            {wecomStatus.callback_configured ? '已配置' : '未配置'}
          </p>
          {wecomStatus.last_ws_event_at && (
            <p>最近 WS 事件：{wecomStatus.last_ws_event_at}</p>
          )}
          {wecomStatus.last_ws_error && (
            <p className="text-rose-600">最近 WS 异常：{wecomStatus.last_ws_error}</p>
          )}
        </div>
      )}
    </div>
  );
}
