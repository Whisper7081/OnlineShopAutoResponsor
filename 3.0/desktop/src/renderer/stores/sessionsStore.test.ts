import { beforeEach, describe, expect, it } from 'vitest';
import type { SessionListItem } from '../../shared/api';
import { dedupeSessions, useSessionsStore } from './sessionsStore';

function item(buyer_id: string, overrides: Partial<SessionListItem> = {}): SessionListItem {
  return {
    buyer_id,
    state: 'auto',
    pause_reason: null,
    updated_at: '2026-12-14T10:00:00+00:00',
    message_count: 1,
    last_message: 'hi',
    ...overrides,
  };
}

describe('sessionsStore', () => {
  beforeEach(() => {
    useSessionsStore.setState({
      filter: 'all',
      items: [],
      total: 0,
      loaded: false,
      selectedId: null,
    });
  });

  it('按 buyer_id 去重并保留首次出现', () => {
    const result = dedupeSessions([item('a', { message_count: 2 }), item('b'), item('a')]);
    expect(result.map((x) => x.buyer_id)).toEqual(['a', 'b']);
    expect(result[0].message_count).toBe(2);
  });

  it('相同快照不触发更新（避免重渲染）', () => {
    const snapshot = { count: 1, sessions: [item('a')] };
    expect(useSessionsStore.getState().applySnapshot(snapshot)).toBe(true);
    const before = useSessionsStore.getState().items;
    expect(useSessionsStore.getState().applySnapshot({ count: 1, sessions: [item('a')] })).toBe(
      false,
    );
    expect(useSessionsStore.getState().items).toBe(before);
  });

  it('状态变化会更新缓存', () => {
    useSessionsStore.getState().applySnapshot({ count: 1, sessions: [item('a')] });
    const changed = useSessionsStore
      .getState()
      .applySnapshot({ count: 1, sessions: [item('a', { state: 'paused' })] });
    expect(changed).toBe(true);
    expect(useSessionsStore.getState().items[0].state).toBe('paused');
  });

  it('仅昵称、商品关联或图片数变化也会更新缓存', () => {
    useSessionsStore
      .getState()
      .applySnapshot({
        count: 1,
        sessions: [item('a', { buyer_nick: '旧昵称', item_ids: ['i-1'], image_count: 1 })],
      });

    const renamed = useSessionsStore.getState().applySnapshot({
      count: 1,
      sessions: [item('a', { buyer_nick: '新昵称', item_ids: ['i-1'], image_count: 1 })],
    });
    expect(renamed).toBe(true);
    expect(useSessionsStore.getState().items[0].buyer_nick).toBe('新昵称');

    const linked = useSessionsStore.getState().applySnapshot({
      count: 1,
      sessions: [item('a', { buyer_nick: '新昵称', item_ids: ['i-2'], image_count: 1 })],
    });
    expect(linked).toBe(true);
    expect(useSessionsStore.getState().items[0].item_ids).toEqual(['i-2']);

    const images = useSessionsStore.getState().applySnapshot({
      count: 1,
      sessions: [item('a', { buyer_nick: '新昵称', item_ids: ['i-2'], image_count: 2 })],
    });
    expect(images).toBe(true);
    expect(useSessionsStore.getState().items[0].image_count).toBe(2);
  });

  it('切换筛选清空缓存', () => {
    useSessionsStore.getState().applySnapshot({ count: 1, sessions: [item('a')] });
    useSessionsStore.getState().setFilter('paused');
    const state = useSessionsStore.getState();
    expect(state.filter).toBe('paused');
    expect(state.items).toEqual([]);
    expect(state.loaded).toBe(false);
  });
});
