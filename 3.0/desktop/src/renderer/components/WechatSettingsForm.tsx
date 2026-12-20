import type { WechatStatusResponse } from '../../shared/api';
import type { AppConfig, SecretStatus } from '../../shared/config';

export interface WechatSecretInputs {
  notifyTargets: string;
  adminUserIds: string;
}

interface WechatSettingsFormProps {
  config: AppConfig;
  secrets: SecretStatus;
  secretInputs: WechatSecretInputs;
  wechatStatus: WechatStatusResponse | null;
  refreshing: boolean;
  onConfigChange: (patch: Partial<AppConfig>) => void;
  onSecretInputChange: (patch: Partial<WechatSecretInputs>) => void;
  onRefreshStatus: () => void;
}

export default function WechatSettingsForm({
  config,
  secrets,
  secretInputs,
  wechatStatus,
  refreshing,
  onConfigChange,
  onSecretInputChange,
  onRefreshStatus,
}: WechatSettingsFormProps) {
  return (
    <div className="space-y-4">
      <div className="rounded-md border border-amber-200 bg-amber-50 p-3 text-xs leading-5 text-amber-800">
        个人微信走本机 4.x 客户端（读本地库、UI 发送），不再使用网页版协议。
        后端需要与已登录的微信处于同一 Windows
        会话；发送要求桌面解锁。只允许向下方白名单内的群/联系人发送通知或回传指令结果。
      </div>

      <label className="block text-xs text-slate-600">
        <span>
          发送白名单 / 允许的会话（WECHAT_NOTIFY_TARGETS，状态：
          {secrets.wechatNotifyTargetsConfigured ? '已配置' : '未配置'}）
        </span>
        <textarea
          rows={2}
          className="input mt-1 font-mono text-xs"
          placeholder="留空表示不修改；例如 room:测试群,contact:测试联系人"
          value={secretInputs.notifyTargets}
          onChange={(e) => onSecretInputChange({ notifyTargets: e.target.value })}
        />
        <span className="mt-1 block text-[11px] text-slate-400">
          逗号分隔，支持 room:、group:（群别名）与 contact:，填群名 / 联系人昵称、别名或 ID。
          发送前会再次校验此白名单；名单外目标不发通知、不代发闲鱼，也不接受其入站指令。
          该字段含个人标识，只加密保存且不回显。
        </span>
      </label>

      <label className="flex items-center gap-2 text-sm">
        <input
          type="checkbox"
          checked={config.wechatAllowAllMembers}
          onChange={(e) => onConfigChange({ wechatAllowAllMembers: e.target.checked })}
        />
        <span>允许目标会话内所有成员执行指令（免白名单，仅建议用于测试群）</span>
      </label>

      <label className="block text-xs text-slate-600">
        <span>
          指令管理员（WECHAT_ADMIN_USER_IDS，状态：
          {secrets.wechatAdminUserIdsConfigured ? '已配置' : '未配置'}）
        </span>
        <textarea
          rows={2}
          disabled={config.wechatAllowAllMembers}
          className="input mt-1 font-mono text-xs disabled:bg-slate-50 disabled:text-slate-400"
          placeholder="留空表示不修改；微信 sender ID，逗号分隔"
          value={secretInputs.adminUserIds}
          onChange={(e) => onSecretInputChange({ adminUserIds: e.target.value })}
        />
        <span className="mt-1 block text-[11px] text-slate-400">
          白名单为空且未允许全员时，所有入站指令都会被拒绝。管理员标识属于个人信息，仅加密保存且不回显。
        </span>
      </label>

      <details className="rounded-lg border border-slate-100 bg-slate-50/60 p-3">
        <summary className="cursor-pointer text-xs font-medium text-slate-700">
          高级选项（通知长度）
        </summary>
        <div className="mt-3 grid grid-cols-2 gap-3">
          <label className="block text-xs text-slate-600">
            通知字数上限（50-4000）
            <input
              type="number"
              min={50}
              max={4000}
              className="input input-sm mt-1"
              value={config.wechatNotifyTextLimit}
              onChange={(e) =>
                onConfigChange({
                  wechatNotifyTextLimit: Number(e.target.value) || 2000,
                })
              }
            />
          </label>
          <label className="block text-xs text-slate-600">
            自然语言确认有效期（秒，10-3600）
            <input
              type="number"
              min={10}
              max={3600}
              className="input input-sm mt-1"
              value={config.wechatNlConfirmTtlSeconds}
              onChange={(e) =>
                onConfigChange({
                  wechatNlConfirmTtlSeconds: Number(e.target.value) || 120,
                })
              }
            />
          </label>
        </div>
        <label className="mt-3 flex items-start gap-2 text-xs text-slate-600">
          <input
            type="checkbox"
            className="mt-0.5"
            checked={config.wechatNlEnabled}
            onChange={(e) => onConfigChange({ wechatNlEnabled: e.target.checked })}
          />
          <span>
            启用自然语言指令：群里 @机器人 说人话即可，由 LLM 识别意图；
            写操作仍会回显并等待本人确认后执行。
          </span>
        </label>
      </details>

      <div className="flex flex-wrap items-center gap-2 border-t border-slate-100 pt-3">
        <button
          type="button"
          className="btn btn-secondary"
          disabled={refreshing}
          onClick={onRefreshStatus}
        >
          {refreshing ? '刷新中…' : '刷新客户端状态'}
        </button>
        <span className="text-[11px] text-slate-400">
          状态来自后端对已登录微信客户端的探测；不需要扫码登录或启动桥接进程。
        </span>
      </div>

      {wechatStatus && (
        <div className="space-y-1 border-t border-slate-100 pt-3 text-xs text-slate-500">
          <p>
            后端当前状态：{wechatStatus.configured ? '已启用' : '未启用'} · 发送白名单{' '}
            {wechatStatus.notify_target_count} 个 · 登录{' '}
            {wechatStatus.logged_in ? '已登录' : '未登录'} · 发送就绪{' '}
            {wechatStatus.ready ? '是' : '否'} · 指令{' '}
            {wechatStatus.commands_ready ? '已就绪' : '未就绪'} · 管理员 {wechatStatus.admin_count}{' '}
            人
          </p>
          {wechatStatus.last_error && (
            <p className="text-rose-600">最近异常：{wechatStatus.last_error}</p>
          )}
        </div>
      )}
    </div>
  );
}
