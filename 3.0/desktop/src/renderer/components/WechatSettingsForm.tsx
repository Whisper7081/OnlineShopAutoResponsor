import { useState } from 'react';
import type { WechatStatusResponse } from '../../shared/api';
import type { AppConfig, SecretStatus } from '../../shared/config';
import type { WechatBridgeProcessStatus } from '../../shared/ipc';
import { cn } from '../utils/format';
import ConfirmDialog from './ConfirmDialog';

export interface WechatSecretInputs {
  bridgeToken: string;
  notifyTargets: string;
  adminUserIds: string;
}

interface WechatSettingsFormProps {
  config: AppConfig;
  secrets: SecretStatus;
  secretInputs: WechatSecretInputs;
  wechatStatus: WechatStatusResponse | null;
  processStatus: WechatBridgeProcessStatus | null;
  refreshing: boolean;
  openingLogin: boolean;
  startingBridge: boolean;
  stoppingBridge: boolean;
  loggingOut: boolean;
  onConfigChange: (patch: Partial<AppConfig>) => void;
  onSecretInputChange: (patch: Partial<WechatSecretInputs>) => void;
  onRefreshStatus: () => void;
  onOpenLogin: () => void;
  onStartBridge: () => void;
  onStopBridge: () => void;
  onLogout: () => Promise<boolean>;
}

const PROCESS_PHASE_LABELS: Record<WechatBridgeProcessStatus['phase'], string> = {
  stopped: '未启动',
  starting: '启动中',
  running: '运行中',
  failed: '异常',
};

export default function WechatSettingsForm({
  config,
  secrets,
  secretInputs,
  wechatStatus,
  processStatus,
  refreshing,
  openingLogin,
  startingBridge,
  stoppingBridge,
  loggingOut,
  onConfigChange,
  onSecretInputChange,
  onRefreshStatus,
  onOpenLogin,
  onStartBridge,
  onStopBridge,
  onLogout,
}: WechatSettingsFormProps) {
  const [confirmLogout, setConfirmLogout] = useState(false);
  const bridgeBusy = startingBridge || stoppingBridge;
  const bridgeRunning =
    processStatus?.phase === 'running' || processStatus?.phase === 'starting';
  const canStart =
    !bridgeBusy &&
    !bridgeRunning &&
    Boolean(config.wechatBridgeUrl.trim()) &&
    secrets.wechatBridgeTokenConfigured;
  const canStop =
    !bridgeBusy && Boolean(processStatus?.managed) && processStatus?.phase !== 'stopped';

  return (
    <div className="space-y-4">
      <div className="rounded-md border border-amber-200 bg-amber-50 p-3 text-xs leading-5 text-amber-800">
        个人微信号 / 个人微信群由独立 Wechaty 桥接进程连接，社区协议可能随平台升级失效，请先在测试账号与测试群验证。
        只允许向下方发送白名单内的群/联系人发送通知或回传指令结果；二维码只在系统浏览器的本机桥接页面显示，不经过渲染进程或仓库。
      </div>

      <label className="block text-xs text-slate-600">
        桥接地址（WECHAT_BRIDGE_URL）
        <input
          className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm text-slate-900"
          placeholder="例如 http://127.0.0.1:8787"
          value={config.wechatBridgeUrl}
          onChange={(e) => onConfigChange({ wechatBridgeUrl: e.target.value })}
        />
        <span className="mt-1 block text-[11px] text-slate-400">
          仅打开本机 loopback 地址的扫码页；扫码页使用已保存的地址，修改后请先保存并重启后端。
        </span>
      </label>

      <label className="block text-xs text-slate-600">
        <span>
          桥接口令（WECHAT_BRIDGE_TOKEN，状态：
          {secrets.wechatBridgeTokenConfigured ? '已配置' : '未配置'}）
        </span>
        <input
          type="password"
          autoComplete="off"
          className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm text-slate-900"
          placeholder="留空表示不修改；须与桥接进程的 WECHAT_BRIDGE_TOKEN 一致"
          value={secretInputs.bridgeToken}
          onChange={(e) => onSecretInputChange({ bridgeToken: e.target.value })}
        />
      </label>

      <label className="block text-xs text-slate-600">
        <span>
          发送白名单 / 允许的会话（WECHAT_NOTIFY_TARGETS，状态：
          {secrets.wechatNotifyTargetsConfigured ? '已配置' : '未配置'}）
        </span>
        <textarea
          rows={2}
          className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 font-mono text-xs text-slate-900"
          placeholder="留空表示不修改；例如 room:测试群,contact:测试联系人"
          value={secretInputs.notifyTargets}
          onChange={(e) => onSecretInputChange({ notifyTargets: e.target.value })}
        />
        <span className="mt-1 block text-[11px] text-slate-400">
          逗号分隔，支持 room:、group:（群别名）与 contact:，填群名 / 联系人昵称、别名或 ID。
          桥接发送前会再次校验此白名单；名单外目标不发通知、不代发闲鱼，也不接受其入站指令。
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
          className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 font-mono text-xs text-slate-900 disabled:bg-slate-50 disabled:text-slate-400"
          placeholder="留空表示不修改；微信 sender ID，逗号分隔"
          value={secretInputs.adminUserIds}
          onChange={(e) => onSecretInputChange({ adminUserIds: e.target.value })}
        />
        <span className="mt-1 block text-[11px] text-slate-400">
          白名单为空且未允许全员时，所有入站指令都会被拒绝。管理员标识属于个人信息，仅加密保存且不回显。
        </span>
      </label>

      <section className="space-y-2 rounded-md border border-slate-200 bg-slate-50 p-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-xs font-medium text-slate-700">个人微信桥接与登录控制</h3>
          <span className="text-[11px] text-slate-500">
            桌面托管进程：
            {processStatus ? PROCESS_PHASE_LABELS[processStatus.phase] : '读取中'}
            {processStatus?.port ? ` · 端口 ${processStatus.port}` : ''}
            {processStatus?.managed ? ' · 由桌面管理' : ''}
          </span>
        </div>
        <p className="text-[11px] text-slate-500">
          启动使用已保存的桥接地址、口令和当前后端端口；登录页与二维码由桥接进程提供。
          停止仅结束由当前桌面端启动的桥接进程。
        </p>
        {processStatus?.message && (
          <p
            className={cn(
              'text-[11px]',
              processStatus.phase === 'failed' ? 'text-rose-600' : 'text-slate-500',
            )}
          >
            {processStatus.message}
          </p>
        )}
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs hover:bg-slate-100 disabled:opacity-50"
            disabled={!canStart}
            onClick={onStartBridge}
          >
            {startingBridge ? '启动中…' : '启动桥接'}
          </button>
          <button
            type="button"
            className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs hover:bg-slate-100 disabled:opacity-50"
            disabled={!canStop}
            onClick={onStopBridge}
          >
            {stoppingBridge ? '停止中…' : '停止桥接'}
          </button>
          <button
            type="button"
            className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs hover:bg-slate-100 disabled:opacity-50"
            disabled={openingLogin || !config.wechatBridgeUrl.trim() || bridgeBusy}
            onClick={onOpenLogin}
          >
            {openingLogin ? '正在打开…' : '打开扫码登录页'}
          </button>
          <button
            type="button"
            className="rounded-md border border-rose-300 bg-white px-3 py-1.5 text-xs text-rose-700 hover:bg-rose-50 disabled:opacity-50"
            disabled={loggingOut || !wechatStatus?.logged_in}
            onClick={() => setConfirmLogout(true)}
          >
            {loggingOut ? '退出中…' : '退出登录'}
          </button>
        </div>
      </section>

      <details className="rounded-md border border-slate-200 bg-slate-50 p-3">
        <summary className="cursor-pointer text-xs font-medium text-slate-700">
          高级选项（通知长度、桥接超时与重试）
        </summary>
        <div className="mt-3 grid grid-cols-3 gap-3">
          <label className="block text-xs text-slate-600">
            通知字数上限（50-4000）
            <input
              type="number"
              min={50}
              max={4000}
              className="mt-1 w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900"
              value={config.wechatNotifyTextLimit}
              onChange={(e) =>
                onConfigChange({
                  wechatNotifyTextLimit: Number(e.target.value) || 2000,
                })
              }
            />
          </label>
          <label className="block text-xs text-slate-600">
            桥接超时（秒，1-120）
            <input
              type="number"
              min={1}
              max={120}
              className="mt-1 w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900"
              value={config.wechatBridgeTimeoutSeconds}
              onChange={(e) =>
                onConfigChange({
                  wechatBridgeTimeoutSeconds: Number(e.target.value) || 10,
                })
              }
            />
          </label>
          <label className="block text-xs text-slate-600">
            发送重试上限（1-3）
            <input
              type="number"
              min={1}
              max={3}
              className="mt-1 w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900"
              value={config.wechatBridgeMaxAttempts}
              onChange={(e) =>
                onConfigChange({
                  wechatBridgeMaxAttempts: Number(e.target.value) || 3,
                })
              }
            />
          </label>
        </div>
      </details>

      <div className="flex flex-wrap items-center gap-2 border-t border-slate-100 pt-3">
        <button
          type="button"
          className="rounded-md border border-slate-300 px-3 py-1.5 text-sm hover:bg-slate-50 disabled:opacity-50"
          disabled={refreshing}
          onClick={onRefreshStatus}
        >
          {refreshing ? '刷新中…' : '刷新桥接状态'}
        </button>
        <span className="text-[11px] text-slate-400">
          登录页在系统浏览器打开；扫码完成后回到本页刷新状态。
        </span>
      </div>

      {wechatStatus && (
        <div className="space-y-1 border-t border-slate-100 pt-3 text-xs text-slate-500">
          <p>
            后端当前状态：{wechatStatus.configured ? '已启用' : '未启用'} · 发送白名单{' '}
            {wechatStatus.notify_target_count} 个 · 登录{' '}
            {wechatStatus.logged_in ? '已登录' : '未登录'} · 发送就绪{' '}
            {wechatStatus.ready ? '是' : '否'} · 指令{' '}
            {wechatStatus.commands_ready ? '已就绪' : '未就绪'} · 管理员{' '}
            {wechatStatus.admin_count} 人
          </p>
          {wechatStatus.last_error && (
            <p className="text-rose-600">最近桥接异常：{wechatStatus.last_error}</p>
          )}
        </div>
      )}
      <ConfirmDialog
        open={confirmLogout}
        title="退出个人微信登录？"
        confirmLabel="确认退出登录"
        loading={loggingOut}
        onConfirm={() => {
          void onLogout().finally(() => setConfirmLogout(false));
        }}
        onCancel={() => setConfirmLogout(false)}
      >
        退出后桥接会停止当前登录态并重新进入扫码流程；已保存的配置与白名单不会删除。
      </ConfirmDialog>
    </div>
  );
}
