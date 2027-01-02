import { create } from 'zustand';
import type { SessionListItem, SessionState, SessionsResponse } from '../../shared/api';

export type SessionFilter = SessionState | 'all';

interface SessionsState {
  filter: SessionFilter;
  /** 后端返回的列表缓存（已去重）；状态字段原样展示，不做推断 */
  items: SessionListItem[];
  /** 过滤后的总数（后端 count） */
  total: number;
  /** 是否已至少收到一次数据 */
  loaded: boolean;
  selectedId: string | null;
  setFilter(filter: SessionFilter): void;
  select(buyerId: string | null): void;
  /** 应用一次轮询快照；内容未变化时不触发更新，返回是否发生变化 */
  applySnapshot(snapshot: SessionsResponse): boolean;
}

/** 按 buyer_id 去重，保留首次出现的条目（后端已按 updated_at 倒序） */
export function dedupeSessions(items: SessionListItem[]): SessionListItem[] {
  const seen = new Set<string>();
  const result: SessionListItem[] = [];
  for (const item of items) {
    if (seen.has(item.buyer_id)) continue;
    seen.add(item.buyer_id);
    result.push(item);
  }
  return result;
}

function sameItem(a: SessionListItem, b: SessionListItem): boolean {
  return (
    a.buyer_id === b.buyer_id &&
    a.buyer_nick === b.buyer_nick &&
    JSON.stringify(a.item_ids ?? []) === JSON.stringify(b.item_ids ?? []) &&
    a.image_count === b.image_count &&
    a.state === b.state &&
    a.updated_at === b.updated_at &&
    a.pause_reason === b.pause_reason &&
    a.message_count === b.message_count &&
    a.last_message === b.last_message
  );
}

function sameList(a: SessionListItem[], b: SessionListItem[]): boolean {
  return a.length === b.length && a.every((item, index) => sameItem(item, b[index]));
}

export const useSessionsStore = create<SessionsState>((set, get) => ({
  filter: 'all',
  items: [],
  total: 0,
  loaded: false,
  selectedId: null,
  setFilter(filter) {
    if (filter === get().filter) return;
    // 切换筛选时清空缓存，避免短暂展示另一筛选条件下的数据
    set({ filter, items: [], total: 0, loaded: false });
  },
  select(buyerId) {
    set({ selectedId: buyerId });
  },
  applySnapshot(snapshot) {
    const items = dedupeSessions(snapshot.sessions);
    const state = get();
    if (state.loaded && state.total === snapshot.count && sameList(state.items, items)) {
      return false;
    }
    set({ items, total: snapshot.count, loaded: true });
    return true;
  },
}));
