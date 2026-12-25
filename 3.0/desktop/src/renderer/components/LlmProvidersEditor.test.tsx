import { fireEvent, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import { describe, expect, it, vi } from 'vitest';
import type {
  FetchProviderModelsRequest,
  ProviderModelsResult,
} from '../../shared/config';
import LlmProvidersEditor from './LlmProvidersEditor';

const INITIAL = JSON.stringify([
  {
    name: 'deepseek',
    base_url: 'https://api.deepseek.com/v1',
    model: 'deepseek-flash',
    priority: 10,
    enabled: true,
    api_key_env: 'DS_KEY',
    extra_body: { thinking: { type: 'disabled' } },
    roles: ['chat_fast'],
  },
]);

function Harness({
  initial = INITIAL,
  onFetchModels,
}: {
  initial?: string;
  onFetchModels?: (request: FetchProviderModelsRequest) => Promise<ProviderModelsResult>;
}) {
  const [value, setValue] = useState(initial);
  const [keys, setKeys] = useState<Record<string, string>>({});
  return (
    <>
      <LlmProvidersEditor
        value={value}
        onChange={setValue}
        providerKeysInput={keys}
        onProviderKeyChange={(envName, next) =>
          setKeys((prev) => ({ ...prev, [envName]: next }))
        }
        configuredKeys={{ DS_KEY: true }}
        onFetchModels={onFetchModels}
      />
      <output data-testid="raw-json">{value}</output>
      <output data-testid="key-draft">{keys.DS_KEY ?? ''}</output>
    </>
  );
}

describe('LlmProvidersEditor', () => {
  it('shows provider cards, edits config and roles, and submits independent encrypted key drafts', async () => {
    const user = userEvent.setup();
    render(<Harness />);

    expect(screen.getByText('deepseek')).toBeInTheDocument();
    expect(screen.getByText('chat_fast')).toBeInTheDocument();
    expect(screen.getByText(/DS_KEY 独立 API Key（状态：已配置）/)).toBeInTheDocument();
    expect(screen.getByLabelText('供应商名称（name，唯一标识）')).toHaveValue('deepseek');

    await user.clear(screen.getByLabelText('供应商名称（name，唯一标识）'));
    await user.type(screen.getByLabelText('供应商名称（name，唯一标识）'), 'deepseek-main');
    await user.clear(screen.getByLabelText('优先级（priority）'));
    await user.type(screen.getByLabelText('优先级（priority）'), '5');
    await user.click(screen.getByLabelText('chat_agent（工具调用）'));

    const edited = JSON.parse(screen.getByTestId('raw-json').textContent ?? '') as Array<
      Record<string, unknown>
    >;
    expect(edited[0].name).toBe('deepseek-main');
    expect(edited[0].priority).toBe(5);
    expect(edited[0].roles).toEqual(['chat_fast', 'chat_agent']);
    expect(edited[0].extra_body).toEqual({ thinking: { type: 'disabled' } });
    expect(edited[0].api_key_env).toBe('DS_KEY');

    const keyInput = screen.getByLabelText(/deepseek-main · DS_KEY 独立 API Key|DS_KEY 独立 API Key/);
    await user.type(keyInput, 'sk-provider-draft');
    expect(screen.getByTestId('key-draft')).toHaveTextContent('sk-provider-draft');
    expect(screen.getByTestId('raw-json')).not.toHaveTextContent('sk-provider-draft');
  });

  it('adds and deletes cards while keeping raw JSON in sync', async () => {
    const user = userEvent.setup();
    render(<Harness />);

    await user.click(screen.getByRole('button', { name: '新增供应商' }));
    expect(await screen.findByText(/base_url 不能为空/)).toBeInTheDocument();
    const newCard = screen.getByRole('region', { name: '供应商 provider-2' });
    await user.type(within(newCard).getByLabelText(/API 地址/), 'https://backup.example.com/v1');
    await user.type(within(newCard).getByLabelText(/模型（model）/), 'backup-model');

    let edited = JSON.parse(screen.getByTestId('raw-json').textContent ?? '') as Array<
      Record<string, unknown>
    >;
    expect(edited.map((item) => item.name)).toEqual(['deepseek', 'provider-2']);
    expect(edited[1].base_url).toBe('https://backup.example.com/v1');
    expect(edited[1].api_key_env).toBe('PROVIDER_2_API_KEY');

    const card = screen.getByRole('region', { name: '供应商 provider-2' });
    await user.click(within(card).getByRole('button', { name: '删除供应商 provider-2' }));
    edited = JSON.parse(screen.getByTestId('raw-json').textContent ?? '') as Array<
      Record<string, unknown>
    >;
    expect(edited).toHaveLength(1);
    expect(screen.queryByRole('region', { name: '供应商 provider-2' })).not.toBeInTheDocument();
  });

  it('syncs raw JSON back into cards, locks cards on invalid JSON, and validates extra_body', async () => {
    render(<Harness initial="" />);
    const raw = screen.getByLabelText('多供应商配置 JSON 数组');

    fireEvent.change(raw, {
      target: {
        value: JSON.stringify([
          {
            name: 'qwen',
            base_url: 'https://dashscope.aliyuncs.com/compatible-mode/v1',
            model: 'qwen-plus',
            priority: 20,
          },
        ]),
      },
    });
    expect(await screen.findByLabelText('供应商名称（name，唯一标识）')).toHaveValue('qwen');

    fireEvent.change(raw, { target: { value: '[broken' } });
    expect(await screen.findByRole('alert')).toHaveTextContent('不是合法 JSON');
    expect(screen.getByLabelText('供应商名称（name，唯一标识）')).toBeDisabled();

    fireEvent.change(raw, {
      target: {
        value: JSON.stringify([
          {
            name: 'qwen',
            base_url: 'https://dashscope.aliyuncs.com/compatible-mode/v1',
            model: 'qwen-plus',
          },
        ]),
      },
    });
    expect(screen.getByLabelText('供应商名称（name，唯一标识）')).toBeEnabled();
    const extraInput = screen.getByLabelText(/extra_body/);
    const before = screen.getByTestId('raw-json').textContent;
    fireEvent.change(extraInput, { target: { value: 'not-json' } });
    expect(await screen.findByRole('alert')).toHaveTextContent('extra_body 不是合法 JSON');
    expect(screen.getByTestId('raw-json').textContent).toBe(before);

    fireEvent.change(extraInput, { target: { value: '{"thinking":{"type":"disabled"}}' } });
    const after = JSON.parse(screen.getByTestId('raw-json').textContent ?? '') as Array<
      Record<string, unknown>
    >;
    expect(after[0].extra_body).toEqual({ thinking: { type: 'disabled' } });
  });

  it('点击获取模型会请求供应商 /models，并从返回列表选择模型回填配置', async () => {
    const onFetchModels = vi.fn<
      (request: FetchProviderModelsRequest) => Promise<ProviderModelsResult>
    >(async () => ({
      ok: true,
      models: ['deepseek-chat', 'deepseek-reasoner'],
      message: '已获取 2 个模型',
    }));
    const user = userEvent.setup();
    render(<Harness onFetchModels={onFetchModels} />);

    const card = screen.getByRole('region', { name: '供应商 deepseek' });
    await user.type(within(card).getByLabelText(/DS_KEY 独立 API Key/), 'sk-draft');
    await user.click(within(card).getByRole('button', { name: '获取模型' }));

    expect(onFetchModels).toHaveBeenCalledWith({
      baseUrl: 'https://api.deepseek.com/v1',
      apiKeyEnv: 'DS_KEY',
      apiKey: 'sk-draft',
    });
    expect(await within(card).findByText(/已获取 2 个模型/)).toBeInTheDocument();
    const select = within(card).getByLabelText('选择 deepseek 的模型');
    expect(select).toHaveValue('');
    expect(within(select).getByRole('option', { name: 'deepseek-reasoner' })).toBeInTheDocument();

    await user.selectOptions(select, 'deepseek-reasoner');
    const edited = JSON.parse(screen.getByTestId('raw-json').textContent ?? '') as Array<
      Record<string, unknown>
    >;
    expect(edited[0].model).toBe('deepseek-reasoner');
    expect(screen.getByTestId('raw-json')).not.toHaveTextContent('sk-draft');
    expect(screen.getByTestId('key-draft')).toHaveTextContent('sk-draft');
  });

  it('新增供应商后未填 API 地址时提示先填写，不发起模型获取请求', async () => {
    const onFetchModels = vi.fn<
      (request: FetchProviderModelsRequest) => Promise<ProviderModelsResult>
    >();
    const user = userEvent.setup();
    render(<Harness initial="" onFetchModels={onFetchModels} />);

    await user.click(screen.getByRole('button', { name: '新增供应商' }));
    const card = await screen.findByRole('region', { name: '供应商 provider-1' });
    await user.click(within(card).getByRole('button', { name: '获取模型' }));
    expect(await within(card).findByRole('alert')).toHaveTextContent('请先填写 API 地址');
    expect(onFetchModels).not.toHaveBeenCalled();
  });

  it('未提供获取模型回调时按钮禁用，不回退到渲染层直连', () => {
    render(<Harness />);
    const card = screen.getByRole('region', { name: '供应商 deepseek' });
    expect(within(card).getByRole('button', { name: '获取模型' })).toBeDisabled();
  });

  it('新供应商自动带出变量名，sk- 密钥应填到独立 API Key 输入框；误填时给出明确提示', async () => {
    const onFetchModels = vi.fn<
      (request: FetchProviderModelsRequest) => Promise<ProviderModelsResult>
    >();
    const user = userEvent.setup();
    render(<Harness initial="" onFetchModels={onFetchModels} />);

    await user.click(screen.getByRole('button', { name: '新增供应商' }));
    const card = await screen.findByRole('region', { name: '供应商 provider-1' });
    const envInput = within(card).getByLabelText(/API Key 变量名（api_key_env/);
    expect(envInput).toHaveValue('PROVIDER_1_API_KEY');
    const keyInput = within(card).getByLabelText(/PROVIDER_1_API_KEY 独立 API Key/);
    expect(keyInput).toHaveAttribute('type', 'password');

    await user.type(within(card).getByLabelText(/API 地址（base_url）/), 'https://api.example.com/v1');
    await user.clear(envInput);
    await user.type(envInput, 'sk-abc123');
    expect(within(card).getByText(/检测到你把 sk- 密钥填到了变量名里/)).toBeInTheDocument();
    await user.click(within(card).getByRole('button', { name: '获取模型' }));
    expect(await within(card).findByRole('alert')).toHaveTextContent(
      '这里填写的是变量名，不是 sk- 密钥',
    );
    expect(onFetchModels).not.toHaveBeenCalled();
  });
});
