import { randomBytes, scryptSync, timingSafeEqual } from 'node:crypto';
import type { AuthSession, AuthStatus } from '../shared/config';
import type { IpcResult } from '../shared/ipc';

export const MIN_PASSWORD_LENGTH = 6;
export const MAX_FAILED_ATTEMPTS = 3;
/** 连续输错后的锁定时长：第一次 5 分钟、第二次 10 分钟、第三次及以后 15 分钟 */
export const LOCK_DURATION_STEPS_MS = [5 * 60 * 1000, 10 * 60 * 1000, 15 * 60 * 1000] as const;
export const SESSION_TTL_MS = 5 * 60 * 1000;
export const MIN_RECOVERY_QUESTION_LENGTH = 2;
export const MAX_RECOVERY_QUESTION_LENGTH = 100;
export const MIN_RECOVERY_ANSWER_LENGTH = 2;
export const MAX_RECOVERY_ANSWER_LENGTH = 128;

export interface AuthLockoutState {
  failedAttempts: number;
  lockoutCount: number;
  lockedUntil: number | null;
}

export interface AuthRecoveryState {
  question: string;
  answerHash: string;
}

export interface PasswordHashStore {
  getAdminPasswordHash(): string | null;
  setAdminPasswordHash(hash: string): void;
  getAuthRecovery?(): AuthRecoveryState | null;
  setAuthRecovery?(question: string, answerHash: string): void;
  isTrustedDevice?(): boolean;
  setTrustedDevice?(trusted: boolean): void;
  getAuthLockout?(): AuthLockoutState | null;
  setAuthLockout?(state: AuthLockoutState | null): void;
}

export function lockDurationForLockoutCount(lockoutCount: number): number {
  const index = Math.min(Math.max(lockoutCount, 0), LOCK_DURATION_STEPS_MS.length - 1);
  return LOCK_DURATION_STEPS_MS[index];
}

/** 找回答案归一化：忽略大小写、首尾空白与连续空白差异（中文不影响）。 */
export function normalizeRecoveryAnswer(answer: string): string {
  return answer.normalize('NFKC').trim().toLowerCase().replace(/\s+/g, ' ');
}

/**
 * 应用级身份验证：
 * - 打开应用即验证密码，连续输错 3 次锁定；锁定阶梯 5 / 10 / 15 分钟并跨重启持久化；
 * - 验证通过后签发的 session 在本次应用生命周期内持续有效（不因进入设置页或失焦重复验证）；
 * - 受信任设备可选“记住此设备”，标记只写入系统安全存储；下次打开应用自动登录；
 * - 可在设置里配置找回问题与答案，忘记密码时通过回答问题重置密码。
 */
export class AuthManager {
  private readonly sessions = new Set<string>();
  private manuallyLocked = false;
  private state: AuthLockoutState | null;

  constructor(
    private readonly store: PasswordHashStore,
    private readonly now: () => number = () => Date.now(),
  ) {
    const saved = this.readLockout();
    this.state =
      saved && saved.failedAttempts >= 0 && saved.lockoutCount >= 0 ? saved : null;
  }

  private readLockout(): AuthLockoutState | null {
    try {
      return this.store.getAuthLockout?.() ?? null;
    } catch {
      return null;
    }
  }

  private persistLockout(): void {
    try {
      this.store.setAuthLockout?.(this.state);
    } catch {
      // 安全存储不可用时仍保留内存态锁定，避免绕过限次
    }
  }

  private clearLockout(): void {
    if (this.state === null) return;
    this.state = null;
    this.persistLockout();
  }

  private effectiveLockedUntil(): number | null {
    const until = this.state?.lockedUntil ?? null;
    if (until === null) return null;
    if (this.now() >= until) {
      this.state = { ...(this.state as AuthLockoutState), lockedUntil: null };
      this.persistLockout();
      return null;
    }
    return until;
  }

  private remainingLockSeconds(): number {
    const until = this.effectiveLockedUntil();
    if (until === null) return 0;
    return Math.max(1, Math.ceil((until - this.now()) / 1000));
  }

  private recoveryState(): AuthRecoveryState | null {
    try {
      return this.store.getAuthRecovery?.() ?? null;
    } catch {
      return null;
    }
  }

  private trustedDevice(): boolean {
    try {
      return this.store.isTrustedDevice?.() === true;
    } catch {
      return false;
    }
  }

  getStatus(): AuthStatus {
    const retryAfterSeconds = this.remainingLockSeconds();
    const recovery = this.recoveryState();
    return {
      hasPassword: this.store.getAdminPasswordHash() !== null,
      hasRecovery: recovery !== null,
      recoveryQuestion: recovery?.question ?? null,
      lockedUntil: retryAfterSeconds > 0 ? (this.state?.lockedUntil ?? null) : null,
      retryAfterSeconds,
      attemptsRemaining:
        retryAfterSeconds > 0 ? 0 : Math.max(0, MAX_FAILED_ATTEMPTS - (this.state?.failedAttempts ?? 0)),
      lockoutStage: this.state?.lockoutCount ?? 0,
      trustedDevice: this.trustedDevice(),
    };
  }

  private validateRecoveryInput(
    question: string,
    answer: string,
  ): { ok: false; code: 'invalid_args' } | null {
    const q = question.trim();
    const a = normalizeRecoveryAnswer(answer);
    if (
      q.length < MIN_RECOVERY_QUESTION_LENGTH ||
      q.length > MAX_RECOVERY_QUESTION_LENGTH ||
      a.length < MIN_RECOVERY_ANSWER_LENGTH ||
      a.length > MAX_RECOVERY_ANSWER_LENGTH
    ) {
      return { ok: false, code: 'invalid_args' };
    }
    return null;
  }

  private rejectWrongAttempt(
    wrongCode: 'invalid_password' | 'recovery_invalid' = 'invalid_password',
  ): IpcResult<AuthSession> {
    const failedAttempts = (this.state?.failedAttempts ?? 0) + 1;
    const lockoutCount = this.state?.lockoutCount ?? 0;
    if (failedAttempts >= MAX_FAILED_ATTEMPTS) {
      const duration = lockDurationForLockoutCount(lockoutCount);
      this.state = {
        failedAttempts: 0,
        lockoutCount: lockoutCount + 1,
        lockedUntil: this.now() + duration,
      };
      this.persistLockout();
      return {
        ok: false,
        code: 'locked',
        retryAfterSeconds: Math.ceil(duration / 1000),
        attemptsRemaining: 0,
      };
    }
    this.state = {
      failedAttempts,
      lockoutCount,
      lockedUntil: null,
    };
    this.persistLockout();
    return {
      ok: false,
      code: wrongCode,
      attemptsRemaining: MAX_FAILED_ATTEMPTS - failedAttempts,
    };
  }

  setup(
    password: string,
    recoveryQuestion: string,
    recoveryAnswer: string,
  ): IpcResult<AuthSession> {
    if (this.store.getAdminPasswordHash() !== null) {
      return { ok: false, code: 'password_already_set' };
    }
    if (password.length < MIN_PASSWORD_LENGTH) {
      return { ok: false, code: 'password_too_short' };
    }
    const invalidRecovery = this.validateRecoveryInput(recoveryQuestion, recoveryAnswer);
    if (invalidRecovery) return invalidRecovery;
    this.store.setAdminPasswordHash(hashPassword(password));
    this.store.setAuthRecovery?.(
      recoveryQuestion.trim(),
      hashPassword(normalizeRecoveryAnswer(recoveryAnswer)),
    );
    this.store.setTrustedDevice?.(false);
    this.clearLockout();
    return { ok: true, data: this.issueSession() };
  }

  verify(password: string): IpcResult<AuthSession> {
    const retryAfterSeconds = this.remainingLockSeconds();
    if (retryAfterSeconds > 0) {
      return {
        ok: false,
        code: 'locked',
        retryAfterSeconds,
        attemptsRemaining: 0,
      };
    }
    const storedHash = this.store.getAdminPasswordHash();
    if (!storedHash) {
      return { ok: false, code: 'password_not_set' };
    }
    if (!verifyPassword(password, storedHash)) {
      return this.rejectWrongAttempt();
    }
    this.clearLockout();
    return { ok: true, data: this.issueSession() };
  }

  autoLogin(): IpcResult<AuthSession> {
    if (this.manuallyLocked) return { ok: false, code: 'unauthorized' };
    if (this.store.getAdminPasswordHash() === null) {
      return { ok: false, code: 'password_not_set' };
    }
    const retryAfterSeconds = this.remainingLockSeconds();
    if (retryAfterSeconds > 0) {
      return { ok: false, code: 'locked', retryAfterSeconds, attemptsRemaining: 0 };
    }
    if (!this.trustedDevice()) {
      return { ok: false, code: 'unauthorized' };
    }
    return { ok: true, data: this.issueSession() };
  }

  rememberDevice(token: string): IpcResult<null> {
    if (!this.validateToken(token)) return { ok: false, code: 'unauthorized' };
    if (!this.trustedDevice()) this.store.setTrustedDevice?.(true);
    return { ok: true, data: null };
  }

  forgetDevice(token: string): IpcResult<null> {
    if (!this.validateToken(token)) return { ok: false, code: 'unauthorized' };
    if (this.trustedDevice()) this.store.setTrustedDevice?.(false);
    return { ok: true, data: null };
  }

  setRecovery(
    token: string,
    recoveryQuestion: string,
    recoveryAnswer: string,
  ): IpcResult<null> {
    if (!this.validateToken(token)) return { ok: false, code: 'unauthorized' };
    const invalidRecovery = this.validateRecoveryInput(recoveryQuestion, recoveryAnswer);
    if (invalidRecovery) return invalidRecovery;
    this.store.setAuthRecovery?.(
      recoveryQuestion.trim(),
      hashPassword(normalizeRecoveryAnswer(recoveryAnswer)),
    );
    return { ok: true, data: null };
  }

  recover(answer: string, newPassword: string): IpcResult<AuthSession> {
    const recovery = this.recoveryState();
    if (!recovery) return { ok: false, code: 'recovery_not_set' };
    const retryAfterSeconds = this.remainingLockSeconds();
    if (retryAfterSeconds > 0) {
      return { ok: false, code: 'locked', retryAfterSeconds, attemptsRemaining: 0 };
    }
    if (newPassword.length < MIN_PASSWORD_LENGTH) {
      return { ok: false, code: 'password_too_short' };
    }
    if (!verifyPassword(normalizeRecoveryAnswer(answer), recovery.answerHash)) {
      return this.rejectWrongAttempt('recovery_invalid');
    }
    this.store.setAdminPasswordHash(hashPassword(newPassword));
    this.store.setTrustedDevice?.(false);
    this.clearLockout();
    this.sessions.clear();
    return { ok: true, data: this.issueSession() };
  }

  changePassword(
    token: string,
    currentPassword: string,
    newPassword: string,
  ): IpcResult<null> {
    if (!this.validateToken(token)) {
      return { ok: false, code: 'unauthorized' };
    }
    const storedHash = this.store.getAdminPasswordHash();
    if (!storedHash) {
      return { ok: false, code: 'password_not_set' };
    }
    if (!verifyPassword(currentPassword, storedHash)) {
      return { ok: false, code: 'invalid_password' };
    }
    if (newPassword.length < MIN_PASSWORD_LENGTH) {
      return { ok: false, code: 'password_too_short' };
    }
    this.store.setAdminPasswordHash(hashPassword(newPassword));
    // 改密后要求下次启动重新验证；当前会话保持有效
    if (this.trustedDevice()) this.store.setTrustedDevice?.(false);
    this.clearLockout();
    return { ok: true, data: null };
  }

  logout(token: string): void {
    if (this.sessions.has(token)) {
      this.sessions.clear();
      this.manuallyLocked = true;
    }
  }

  isUnlocked(): boolean {
    return this.sessions.size > 0;
  }

  /** 本次应用生命周期内有效；只有显式锁定时才需要重新验证。 */
  validateToken(token: string): boolean {
    if (!token) return false;
    return this.sessions.has(token);
  }

  private issueSession(): AuthSession {
    this.manuallyLocked = false;
    const token = randomBytes(32).toString('hex');
    this.sessions.add(token);
    return { token, expiresAt: null };
  }
}

export function hashPassword(password: string): string {
  const salt = randomBytes(16).toString('hex');
  const derived = scryptSync(password, salt, 32).toString('hex');
  return `${salt}:${derived}`;
}

export function verifyPassword(password: string, stored: string): boolean {
  const parts = stored.split(':');
  if (parts.length !== 2) return false;
  const [salt, expectedHex] = parts;
  if (!salt || !expectedHex) return false;
  let expected: Buffer;
  try {
    expected = Buffer.from(expectedHex, 'hex');
  } catch {
    return false;
  }
  if (expected.length !== 32) return false;
  const actual = scryptSync(password, salt, 32);
  if (actual.length !== expected.length) return false;
  return timingSafeEqual(actual, expected);
}
