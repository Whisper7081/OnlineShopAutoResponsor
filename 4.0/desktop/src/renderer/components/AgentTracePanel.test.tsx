import { render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import AgentTracePanel from './AgentTracePanel';

describe('AgentTracePanel', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('displays matched rules, tool steps, guard reason, and clears old traces when switching umo', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation((input) => {
      const url = String(input);
      if (url.includes('buyer-1')) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              umo: 'xianyu_default:buyer:buyer-1',
              count: 1,
              traces: [
                {
                  ts: '2026-12-25T05:00:00+00:00',
                  umo: 'xianyu_default:buyer:buyer-1',
                  event_id: 'evt-1',
                  matched_rules: ['实价不议价'],
                  steps: [
                    {
                      step: 1,
                      kind: 'tool_call',
                      tool_name: 'get_item_knowledge',
                      access: 'read',
                      summary: '查商品知识库',
                      ok: true,
                      duration_ms: 12,
                    },
                  ],
                  guard_blocked: true,
                  guard_reasons: ['价格或让价承诺'],
                  escalated: true,
                  escalation_reason: 'guard_blocked',
                  total_ms: 25,
                },
              ],
            }),
          ),
        );
      }
      return Promise.resolve(
        new Response(
          JSON.stringify({
            umo: 'xianyu_default:buyer:buyer-2',
            count: 0,
            traces: [],
          }),
        ),
      );
    });

    const { rerender } = render(<AgentTracePanel umo="xianyu_default:buyer:buyer-1" />);
    expect(await screen.findByText('实价不议价')).toBeInTheDocument();
    expect(screen.getByText('get_item_knowledge')).toBeInTheDocument();
    expect(screen.getByText(/拦截原因：价格或让价承诺/)).toBeInTheDocument();

    rerender(<AgentTracePanel umo="xianyu_default:buyer:buyer-2" />);
    await waitFor(() => {
      expect(screen.queryByText('实价不议价')).not.toBeInTheDocument();
      expect(screen.getByText(/暂无运行轨迹/)).toBeInTheDocument();
    });
  });
});
