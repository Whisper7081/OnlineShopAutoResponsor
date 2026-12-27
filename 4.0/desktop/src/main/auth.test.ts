import { describe, expect, it } from 'vitest';
import {
  AuthManager,
  LOCK_DURATION_STEPS_MS,
  MAX_FAILED_ATTEMPTS,
  SESSION_TTL_MS,
  type AuthLockoutState,
  type AuthRecoveryState,
  type PasswordHashStore,
} from './auth';

interface MemoryStore extends PasswordHashStore {
  inspect(): {
    hash: string | null;
    recovery: AuthRecoveryState | null;
    trusted: boolean;
    lockout: AuthLockoutState | null;
  };
}

function createMemoryStore(): MemoryStore {
  let hash: string | null = null;
  let recovery: AuthRecoveryState | null = null;
  let trusted = false;
  let lockout: AuthLockoutState | null = null;
  return {
    getAdminPasswordHash: () => hash,
    setAdminPasswordHash: (value) => {
      hash = value;
    },
    getAuthRecovery: () => recovery,
    setAuthRecovery: (question, answerHash) => {
      recovery = { question, answerHash };
    },
    isTrustedDevice: () => trusted,
    setTrustedDevice: (value) => {
      trusted = value;
    },
    getAuthLockout: () => lockout,
    setAuthLockout: (value) => {
      lockout = value;
    },
    inspect: () => ({ hash, recovery, trusted, lockout }),
  };
}

function setupAuth(
  store: MemoryStore,
  now?: () => number,
): { auth: AuthManager; token: string } {
  const auth = new AuthManager(store, now);
  const result = auth.setup('secret123', '我的第一只宠物叫什么？', 'Milo');
  if (!result.ok) throw new Error('expected setup ok');
  return { auth, token: result.data.token };
}

describe('AuthManager', () => {
  it('首次设置要求 6 位密码与找回问题/答案，成功后本次运行内持续有效', () => {
    const store = createMemoryStore();
    const auth = new AuthManager(store, () => 1_000_000);
    const before = auth.getStatus();
    expect(before.hasPassword).toBe(false);
    expect(before.hasRecovery).toBe(false);
    expect(before.attemptsRemaining).toBe(MAX_FAILED_ATTEMPTS);

    expect(auth.setup('12345', '问题', '答案')).toEqual({ ok: false, code: 'password_too_short' });
    expect(auth.setup('secret123', '', '答案')).toEqual({ ok: false, code: 'invalid_args' });
    expect(auth.setup('secret123', '问题', '')).toEqual({ ok: false, code: 'invalid_args' });

    const setupRes = auth.setup('secret123', '我的第一只宠物叫什么？', 'Milo');
    expect(setupRes.ok).toBe(true);
    if (!setupRes.ok) return;

    // 不再短时过期：本次运行内一直有效
    expect(setupRes.data.expiresAt).toBeNull();
    expect(SESSION_TTL_MS).toBeGreaterThan(0);
    expect(auth.validateToken(setupRes.data.token)).toBe(true);
    expect(auth.validateToken('not-a-token')).toBe(false);

    const status = auth.getStatus();
    expect(status.hasPassword).toBe(true);
    expect(status.hasRecovery).toBe(true);
    expect(status.recoveryQuestion).toBe('我的第一只宠物叫什么？');
    expect(status.lockoutStage).toBe(0);

    // 密码与找回答案只保存不可逆哈希，明文不落存储
    const stored = store.inspect();
    expect(stored.hash).not.toContain('secret123');
    expect(stored.recovery?.answerHash).not.toContain('Milo');

    // 重复 setup 被拒
    expect(auth.setup('another123', '新问题', '新答案')).toEqual({
      ok: false,
      code: 'password_already_set',
    });
  });

  it('连续输错 3 次后锁定：第 1/2/3 次依次 5/10/15 分钟，并跨重启持久化', () => {
    const store = createMemoryStore();
    let now = 2_000_000;
    const clock = () => now;
    const { auth } = setupAuth(store, clock);

    expect(auth.verify('wrong')).toEqual({
      ok: false,
      code: 'invalid_password',
      attemptsRemaining: 2,
    });
    expect(auth.verify('wrong')).toEqual({
      ok: false,
      code: 'invalid_password',
      attemptsRemaining: 1,
    });
    const firstLock = auth.verify('wrong');
    expect(firstLock.ok).toBe(false);
    if (!firstLock.ok) {
      expect(firstLock.code).toBe('locked');
      expect(firstLock.retryAfterSeconds).toBe(300);
      expect(firstLock.attemptsRemaining).toBe(0);
    }
    expect(auth.getStatus().lockoutStage).toBe(1);
    expect(auth.getStatus().attemptsRemaining).toBe(0);

    // 锁定期间即使输对密码也拒绝
    expect(auth.verify('secret123')).toMatchObject({ ok: false, code: 'locked' });
    expect(auth.getStatus().lockedUntil).toBe(now + LOCK_DURATION_STEPS_MS[0]);

    // 重启后仍然记得锁定状态
    const afterRestart = new AuthManager(store, clock);
    expect(afterRestart.getStatus().retryAfterSeconds).toBe(300);
    expect(afterRestart.validateToken('whatever')).toBe(false);

    now += LOCK_DURATION_STEPS_MS[0] + 1;
    expect(auth.getStatus().retryAfterSeconds).toBe(0);
    expect(auth.getStatus().attemptsRemaining).toBe(3);

    for (let i = 0; i < 3; i += 1) auth.verify('wrong');
    expect(auth.getStatus().retryAfterSeconds).toBe(600);
    expect(auth.getStatus().lockoutStage).toBe(2);

    now += LOCK_DURATION_STEPS_MS[1] + 1;
    for (let i = 0; i < 3; i += 1) auth.verify('wrong');
    expect(auth.getStatus().retryAfterSeconds).toBe(900);
    expect(auth.getStatus().lockoutStage).toBe(3);

    // 第 4 次及以后保持 15 分钟，不会无限升级
    now += LOCK_DURATION_STEPS_MS[2] + 1;
    for (let i = 0; i < 3; i += 1) auth.verify('wrong');
    expect(auth.getStatus().retryAfterSeconds).toBe(900);

    now += LOCK_DURATION_STEPS_MS[2] + 1;
    const ok = auth.verify('secret123');
    expect(ok.ok).toBe(true);
    expect(auth.getStatus().lockoutStage).toBe(0);
    expect(auth.getStatus().attemptsRemaining).toBe(3);
  });

  it('受信任设备可记住登录，忘记设备或改密/找回密码后自动登录失效', () => {
    const store = createMemoryStore();
    const { auth, token } = setupAuth(store);
    expect(auth.autoLogin()).toEqual({ ok: false, code: 'unauthorized' });

    expect(auth.rememberDevice('bad-token')).toEqual({ ok: false, code: 'unauthorized' });
    expect(auth.rememberDevice(token)).toEqual({ ok: true, data: null });
    expect(auth.getStatus().trustedDevice).toBe(true);
    expect(store.inspect().trusted).toBe(true);

    // 模拟重启：新 AuthManager 读取持久化的受信任标记
    const restarted = new AuthManager(store);
    const auto = restarted.autoLogin();
    expect(auto.ok).toBe(true);
    if (auto.ok) {
      expect(auto.data.expiresAt).toBeNull();
      expect(restarted.validateToken(auto.data.token)).toBe(true);
    }
    expect(restarted.forgetDevice(auto.ok ? auto.data.token : '')).toEqual({ ok: true, data: null });
    expect(restarted.getStatus().trustedDevice).toBe(false);
    expect(restarted.autoLogin()).toEqual({ ok: false, code: 'unauthorized' });

    // 改密会清除受信任标记
    const again = restarted.rememberDevice(auto.ok ? auto.data.token : '');
    expect(again.ok).toBe(true);
    expect(restarted.getStatus().trustedDevice).toBe(true);
    expect(restarted.changePassword(auto.ok ? auto.data.token : '', 'secret123', 'newpass2')).toEqual({
      ok: true,
      data: null,
    });
    expect(restarted.getStatus().trustedDevice).toBe(false);
    expect(restarted.autoLogin().ok).toBe(false);
  });

  it('通过找回问题与答案重置密码，错误答案计入尝试次数并触发锁定', () => {
    const store = createMemoryStore();
    let now = 5_000_000;
    const clock = () => now;
    const { auth, token } = setupAuth(store, clock);
    auth.rememberDevice(token);

    expect(auth.recover('Milo', '12345')).toEqual({ ok: false, code: 'password_too_short' });
    expect(auth.recover('Wrong', 'newpass2')).toEqual({
      ok: false,
      code: 'recovery_invalid',
      attemptsRemaining: 2,
    });
    expect(auth.recover('Wrong', 'newpass2')).toEqual({
      ok: false,
      code: 'recovery_invalid',
      attemptsRemaining: 1,
    });
    expect(auth.recover('Wrong', 'newpass2')).toMatchObject({ ok: false, code: 'locked' });
    expect(auth.getStatus().retryAfterSeconds).toBe(300);

    now += LOCK_DURATION_STEPS_MS[0] + 1;
    // 归一化：忽略大小写与首尾空白
    const recovered = auth.recover('  milo  ', 'newpass2');
    expect(recovered.ok).toBe(true);
    if (!recovered.ok) return;
    expect(recovered.data.expiresAt).toBeNull();
    expect(auth.validateToken(token)).toBe(false);
    expect(auth.getStatus().trustedDevice).toBe(false);
    expect(auth.getStatus().lockoutStage).toBe(0);

    expect(auth.verify('secret123')).toMatchObject({ ok: false, code: 'invalid_password' });
    expect(auth.verify('newpass2').ok).toBe(true);
  });

  it('未设置找回问题时明确返回 recovery_not_set', () => {
    const store = createMemoryStore();
    const auth = new AuthManager(store);
    // 模拟旧版本只设置了密码、没有找回问题
    store.setAdminPasswordHash('deadbeef:not-a-real-hash');
    expect(auth.getStatus().hasRecovery).toBe(false);
    expect(auth.recover('Milo', 'newpass2')).toEqual({ ok: false, code: 'recovery_not_set' });
  });

  it('登录后可设置/更新找回问题；修改密码需有效 token 与旧密码，logout 后 token 失效', () => {
    const store = createMemoryStore();
    const { auth, token } = setupAuth(store);

    expect(auth.setRecovery('bad-token', '问题', '答案')).toEqual({
      ok: false,
      code: 'unauthorized',
    });
    expect(auth.setRecovery(token, '新问题', '新答案')).toEqual({ ok: true, data: null });
    expect(auth.getStatus().recoveryQuestion).toBe('新问题');

    expect(auth.changePassword('bad-token', 'secret123', 'newpass2')).toEqual({
      ok: false,
      code: 'unauthorized',
    });
    expect(auth.changePassword(token, 'wrong', 'newpass2')).toEqual({
      ok: false,
      code: 'invalid_password',
    });
    expect(auth.changePassword(token, 'secret123', 'newpass2')).toEqual({ ok: true, data: null });
    // 当前会话保持有效，新密码可验证
    expect(auth.validateToken(token)).toBe(true);
    expect(auth.verify('newpass2').ok).toBe(true);

    auth.logout(token);
    expect(auth.validateToken(token)).toBe(false);
  });
});
