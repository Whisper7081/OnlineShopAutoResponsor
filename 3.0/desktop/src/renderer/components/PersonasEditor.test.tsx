import { fireEvent, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import { describe, expect, it } from 'vitest';
import PersonasEditor from './PersonasEditor';

const INITIAL = JSON.stringify([
  {
    persona_id: 'wholesale',
    name: '批发顾问',
    umo_prefixes: ['xianyu_default:buyer:'],
    prompt_appendix: '先确认采购数量。',
  },
]);

function Harness({ initial = INITIAL }: { initial?: string }) {
  const [value, setValue] = useState(initial);
  return (
    <>
      <PersonasEditor value={value} onChange={setValue} />
      <output data-testid="raw-json">{value}</output>
    </>
  );
}

describe('PersonasEditor', () => {
  it('shows the non-bypass warning and edits persona fields and prefixes', async () => {
    const user = userEvent.setup();
    render(<Harness />);

    expect(screen.getByText(/所有场景人设仅作为附加段叠加在/)).toHaveTextContent(
      '所有场景人设仅作为附加段叠加在 reply-rules.md 之后，不绕过护栏。',
    );
    expect(screen.getByLabelText('人设 ID（persona_id，唯一标识）')).toHaveValue('wholesale');
    expect(screen.getByLabelText('显示名称（name）')).toHaveValue('批发顾问');

    await user.clear(screen.getByLabelText('显示名称（name）'));
    await user.type(screen.getByLabelText('显示名称（name）'), '批发方案顾问');
    fireEvent.change(screen.getByLabelText(/UMO 前缀/), {
      target: {
        value: 'xianyu_default:buyer:\nqq_default:group:\nxianyu_default:buyer:',
      },
    });
    fireEvent.change(screen.getByLabelText(/附加人设文本/), {
      target: { value: '先确认采购数量，再说明交期边界。' },
    });

    const edited = JSON.parse(screen.getByTestId('raw-json').textContent ?? '') as Array<
      Record<string, unknown>
    >;
    expect(edited[0].name).toBe('批发方案顾问');
    expect(edited[0].umo_prefixes).toEqual([
      'xianyu_default:buyer:',
      'qq_default:group:',
    ]);
    expect(edited[0].prompt_appendix).toBe('先确认采购数量，再说明交期边界。');
  });

  it('adds and deletes personas with required field validation', async () => {
    const user = userEvent.setup();
    render(<Harness />);

    await user.click(screen.getByRole('button', { name: '新增场景人设' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('name 不能为空');
    const newCard = screen.getByRole('region', { name: '场景人设 persona-2' });
    await user.type(within(newCard).getByLabelText('显示名称（name）'), '售后安抚顾问');

    let edited = JSON.parse(screen.getByTestId('raw-json').textContent ?? '') as Array<
      Record<string, unknown>
    >;
    expect(edited.map((item) => item.persona_id)).toEqual(['wholesale', 'persona-2']);
    expect(edited[1].name).toBe('售后安抚顾问');

    await user.click(
      within(screen.getByRole('region', { name: '场景人设 售后安抚顾问' })).getByRole('button', {
        name: '删除场景人设 售后安抚顾问',
      }),
    );
    edited = JSON.parse(screen.getByTestId('raw-json').textContent ?? '') as Array<
      Record<string, unknown>
    >;
    expect(edited).toHaveLength(1);
  });

  it('syncs raw JSON to cards and locks cards while raw JSON is invalid', async () => {
    render(<Harness initial="" />);
    const raw = screen.getByLabelText('场景人设原始 JSON');

    fireEvent.change(raw, {
      target: {
        value: JSON.stringify([
          {
            persona_id: 'ops',
            name: '内部运营助手',
            umo_prefixes: ['qq_default:'],
            prompt_appendix: '直接给结论。',
          },
        ]),
      },
    });
    expect(await screen.findByLabelText('人设 ID（persona_id，唯一标识）')).toHaveValue('ops');
    expect(screen.getByLabelText(/UMO 前缀/)).toHaveValue('qq_default:');

    fireEvent.change(raw, { target: { value: '[broken' } });
    expect(await screen.findByRole('alert')).toHaveTextContent('不是合法 JSON');
    expect(screen.getByLabelText('人设 ID（persona_id，唯一标识）')).toBeDisabled();

    fireEvent.change(raw, {
      target: {
        value: JSON.stringify([
          { persona_id: 'support', name: '通用客服', umo_prefixes: [], prompt_appendix: '' },
        ]),
      },
    });
    expect(screen.getByLabelText('人设 ID（persona_id，唯一标识）')).toBeEnabled();
    expect(screen.getByLabelText('人设 ID（persona_id，唯一标识）')).toHaveValue('support');
  });
});
