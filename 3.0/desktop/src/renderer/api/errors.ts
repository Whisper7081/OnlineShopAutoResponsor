import type { IpcErrorCode } from '../../shared/ipc';

export type ApiErrorKind = 'network' | 'timeout' | 'http' | 'parse' | 'aborted';

/** 后端稳定错误码（见 service/api_errors.py）；未知响应保持 null。 */
export type ApiErrorCode = string;

/** 统一的请求错误；message 已是面向用户的可读文案（AGENTS.md §11.7） */
export class ApiError extends Error {
  constructor(
    readonly kind: ApiErrorKind,
    readonly status: number | null = null,
    readonly code: ApiErrorCode | null = null,
  ) {
    super(describeApiError(kind, status));
    this.name = 'ApiError';
  }
}

const STATUS_MESSAGES: Record<number, string> = {
  400: '请求内容有误，请检查后重试',
  401: '鉴权失败，请检查凭据或重新验证',
  403: '无权限执行此操作',
  404: '未找到该资源',
  409: '该会话当前状态不允许此操作',
  422: '请求参数不合法，请检查后重试',
  503: '该功能当前不可用，请检查后端配置',
};

/** 后端稳定错误码 → 用户可读文案（见 service/api_errors.py: ErrorCode）。 */
const CODE_MESSAGES: Record<string, string> = {
  session_state_conflict: '该会话当前状态不允许此操作',
  session_closed: '该会话已关闭',
  recovery_job_busy: '该任务仍在执行，请等待结束',
  recovery_not_notice: '仅允许补发未确认的运营通知',
  recovery_retry_exhausted: '通知补偿次数已达上限，请人工处理',
  channel_not_configured: '请先在「登录态管理」扫码并确认通道已连接',
  channel_not_connected: '通道尚未就绪，请稍后重试',
  sync_timeout: '同步超时，已保存的记录会保留，请稍后重试',
  sync_failed: '同步失败，请检查登录态和网络连接',
  mock_only: '仅模拟通道支持此操作',
  feature_disabled: '该功能未启用，请先在设置中开启',
  provider_injected: '当前使用注入的模型客户端，无法执行此操作',
  config_invalid: '配置不合法，请检查后重试',
  login_invalid: '登录数据无效，请检查后重试',
};

const CONNECT_FAILED = '无法连接本地服务，请确认后端已启动';

function describeApiError(kind: ApiErrorKind, status: number | null): string {
  switch (kind) {
    case 'network':
      return CONNECT_FAILED;
    case 'timeout':
      return '请求超时，请稍后重试';
    case 'parse':
      return '本地服务返回了无法识别的数据';
    case 'aborted':
      return '请求已取消';
    case 'http':
      if (status !== null && STATUS_MESSAGES[status]) return STATUS_MESSAGES[status];
      // 502/504 来自代理层：后端没起来或无响应
      if (status === 502 || status === 504) return CONNECT_FAILED;
      if (status !== null && status >= 500) return '本地服务出错，请查看后端日志';
      return '请求失败，请稍后重试';
  }
}

/** 任意错误 → 可读文案；不展示原始错误码、堆栈与路径 */
export function toUserMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.code && CODE_MESSAGES[error.code]) return CODE_MESSAGES[error.code];
    return error.message;
  }
  return '操作失败，请稍后重试';
}

const IPC_MESSAGES: Record<IpcErrorCode, string> = {
  invalid_args: '请求参数不合法',
  forbidden_sender: '当前页面无权执行此操作',
  log_unavailable: '暂无后端日志可打开',
  unauthorized: '会话已过期，请重新验证管理密码',
  invalid_password: '密码错误',
  password_already_set: '管理密码已设置，请直接验证',
  password_not_set: '尚未设置管理密码',
  password_too_short: '密码长度不能少于 6 位',
  recovery_not_set: '尚未设置找回密码的问题，请先用密码登录后在「系统设置 → 安全」中设置',
  recovery_invalid: '回答不正确，请重试',
  locked: '密码错误次数过多，请稍后重试',
  storage_unavailable: '系统安全存储不可用，无法读写敏感配置',
  login_cancelled: '已取消扫码登录',
  backend_unreachable: '无法连接本地服务，请确认后端已启动',
  internal: '操作失败，请稍后重试',
};

export function ipcErrorMessage(code: IpcErrorCode, retryAfterSeconds?: number): string {
  if (code === 'locked' && retryAfterSeconds && retryAfterSeconds > 0) {
    return `已锁定，请 ${retryAfterSeconds} 秒后重试`;
  }
  return IPC_MESSAGES[code];
}

export function syncErrorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.code && CODE_MESSAGES[error.code]) return CODE_MESSAGES[error.code];
    if (error.status === 409) return '请先在「登录态管理」扫码并确认真实闲鱼通道已连接';
    if (error.status === 502) return '同步失败，请检查闲鱼登录态和网络连接';
    if (error.status === 504) return '同步超时，已保存的记录会保留，请稍后重试';
  }
  return toUserMessage(error);
}
