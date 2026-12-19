import { randomBytes, scryptSync, timingSafeEqual } from 'node:crypto';
import type { AuthSession, AuthStatus } from '../shared/config';
import type { IpcResult } from '../shared/ipc';

export const MIN_PASSWORD_LENGTH = 6;
export const MAX_FAILED_ATTEMPTS = 5;
export const LOCK_DURATION_MS = 5 * 60 * 1000;
export const SESSION_TTL_MS = 5 * 60 * 1000;

export interface PasswordHashStore {
  getAdminPasswordHash(): string | null;
  setAdminPasswordHash(hash: string): void;
}

/**
 * 设置页密码门与短期 session token 管理（AGENTS.md §11.6）：
 * - 密码使用 scrypt 加随机盐哈希，经 safeStorage 落盘；
 * - 连续失败 5 次锁定 5 分钟；
 * - 验证通过签发 5 分钟有效、仅存内存的 session token。
 */
export class AuthManager {
  private failedAttempts = 0;
  private lockedUntil: number | null = null;
  private readonly sessions = new Map<string, number>();

  constructor(
    private readonly store: PasswordHashStore,
    private readonly now: () => number = () => Date.now(),
  ) {}

  getStatus(): AuthStatus {
    const retryAfterSeconds = this.remainingLockSeconds();
    return {
      hasPassword: this.store.getAdminPasswordHash() !== null,
      lockedUntil: retryAfterSeconds > 0 ? this.lockedUntil : null,
      retryAfterSeconds,
    };
  }

  setup(password: string): IpcResult<AuthSession> {
    if (this.store.getAdminPasswordHash() !== null) {
      return { ok: false, code: 'password_already_set' };
    }
    if (password.length < MIN_PASSWORD_LENGTH) {
      return { ok: false, code: 'password_too_short' };
    }
    this.store.setAdminPasswordHash(hashPassword(password));
    this.failedAttempts = 0;
    this.lockedUntil = null;
    return { ok: true, data: this.issueSession() };
  }

  verify(password: string): IpcResult<AuthSession> {
    const retryAfterSeconds = this.remainingLockSeconds();
    if (retryAfterSeconds > 0) {
      return { ok: false, code: 'locked', retryAfterSeconds };
    }
    const storedHash = this.store.getAdminPasswordHash();
    if (!storedHash) {
      return { ok: false, code: 'password_not_set' };
    }
    if (!verifyPassword(password, storedHash)) {
      this.failedAttempts += 1;
      if (this.failedAttempts >= MAX_FAILED_ATTEMPTS) {
        this.lockedUntil = this.now() + LOCK_DURATION_MS;
        this.failedAttempts = 0;
        return {
          ok: false,
          code: 'locked',
          retryAfterSeconds: Math.ceil(LOCK_DURATION_MS / 1000),
        };
      }
      return { ok: false, code: 'invalid_password' };
    }
    this.failedAttempts = 0;
    this.lockedUntil = null;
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
    return { ok: true, data: null };
  }

  logout(token: string): void {
    this.sessions.delete(token);
  }

  validateToken(token: string): boolean {
    if (!token) return false;
    const expiresAt = this.sessions.get(token);
    if (expiresAt === undefined) return false;
    if (this.now() >= expiresAt) {
      this.sessions.delete(token);
      return false;
    }
    return true;
  }

  private issueSession(): AuthSession {
    this.pruneExpired();
    const token = randomBytes(32).toString('hex');
    const expiresAt = this.now() + SESSION_TTL_MS;
    this.sessions.set(token, expiresAt);
    return { token, expiresAt };
  }

  private remainingLockSeconds(): number {
    if (this.lockedUntil === null) return 0;
    const diff = this.lockedUntil - this.now();
    if (diff <= 0) {
      this.lockedUntil = null;
      return 0;
    }
    return Math.ceil(diff / 1000);
  }

  private pruneExpired(): void {
    const current = this.now();
    for (const [key, expiresAt] of this.sessions.entries()) {
      if (current >= expiresAt) this.sessions.delete(key);
    }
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
  const actual = scryptSync(password, salt, 32);
  const expected = Buffer.from(expectedHex, 'hex');
  if (actual.length !== expected.length) return false;
  return timingSafeEqual(actual, expected);
}
