import { describe, expect, it } from 'vitest';
import {
  AuthManager,
  LOCK_DURATION_MS,
  MAX_FAILED_ATTEMPTS,
  SESSION_TTL_MS,
  type PasswordHashStore,
} from './auth';

function createMemoryStore(): PasswordHashStore {
  let hash: string | null = null;
  return {
    getAdminPasswordHash: () => hash,
    setAdminPasswordHash: (value) => {
      hash = value;
    },
  };
}

describe('AuthManager', () => {
  it('首次设置要求至少 6 位，成功后签发 5 分钟有效 token', () => {
    let now = 1_000_000;
    const auth = new AuthManager(createMemoryStore(), () => now);
    expect(auth.getStatus().hasPassword).toBe(false);

    expect(auth.setup('12345')).toEqual({ ok: false, code: 'password_too_short' });
    const setupRes = auth.setup('secret123');
    expect(setupRes.ok).toBe(true);
    if (!setupRes.ok) return;

    expect(auth.validateToken(setupRes.data.token)).toBe(true);
    expect(setupRes.data.expiresAt).toBe(now + SESSION_TTL_MS);

    // 重复 setup 被拒
    expect(auth.setup('another123')).toEqual({ ok: false, code: 'password_already_set' });

    // 5 分钟后 token 自动失效
    now += SESSION_TTL_MS;
    expect(auth.validateToken(setupRes.data.token)).toBe(false);
  });

  it('连续输错 5 次锁定 5 分钟，解锁后恢复验证', () => {
    let now = 2_000_000;
    const auth = new AuthManager(createMemoryStore(), () => now);
    auth.setup('correct99');

    for (let i = 0; i < MAX_FAILED_ATTEMPTS - 1; i += 1) {
      expect(auth.verify('wrong')).toEqual({ ok: false, code: 'invalid_password' });
    }
    const fifth = auth.verify('wrong');
    expect(fifth.ok).toBe(false);
    if (!fifth.ok) {
      expect(fifth.code).toBe('locked');
      expect(fifth.retryAfterSeconds).toBe(300);
    }

    // 锁定期间即使输对密码也拒绝
    const duringLock = auth.verify('correct99');
    expect(duringLock.ok).toBe(false);
    if (!duringLock.ok) expect(duringLock.code).toBe('locked');

    // 5 分钟后解锁
    now += LOCK_DURATION_MS + 1;
    expect(auth.verify('correct99').ok).toBe(true);
  });

  it('修改密码需有效 token 与旧密码校验，logout 后 token 失效', () => {
    const auth = new AuthManager(createMemoryStore());
    const res = auth.setup('oldpass1');
    if (!res.ok) throw new Error('expected ok');
    const token = res.data.token;

    expect(auth.changePassword('bad-token', 'oldpass1', 'newpass2')).toEqual({
      ok: false,
      code: 'unauthorized',
    });
    expect(auth.changePassword(token, 'wrong', 'newpass2')).toEqual({
      ok: false,
      code: 'invalid_password',
    });
    expect(auth.changePassword(token, 'oldpass1', 'newpass2')).toEqual({ ok: true, data: null });
    expect(auth.verify('newpass2').ok).toBe(true);

    auth.logout(token);
    expect(auth.validateToken(token)).toBe(false);
  });
});
