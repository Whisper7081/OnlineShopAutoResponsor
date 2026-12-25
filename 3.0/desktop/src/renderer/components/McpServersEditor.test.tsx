import { fireEvent, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import { describe, expect, it } from 'vitest';
import McpServersEditor from './McpServersEditor';

const INITIAL = JSON.stringify([
  {
    name: 'express',
    transport: 'http',
    url: 'https://mcp.example.test/rpc',
    enabled: true,
    timeout_seconds: 10,
    allowed_tools: ['query_express'],
    write_tools: ['save_note'],
    auth_header_env: 'MCP_LOOKUP_AUTH',
  },
]);

function Harness({ initial = INITIAL }: { initial?: string }) {
  const [value, setValue] = useState(initial);
  const [headers, setHeaders] = useState<Record<string, string>>({});
  return (
    <>
      <McpServersEditor
        value={value}
        onChange={setValue}
        authHeadersInput={headers}
        onAuthHeaderChange={(envName, next) =>
          setHeaders((prev) => ({ ...prev, [envName]: next }))
        }
        configuredHeaders={{ MCP_LOOKUP_AUTH: true }}
      />
      <output data-testid="raw-json">{value}</output>
      <output data-testid="header-draft">{headers.MCP_LOOKUP_AUTH ?? ''}</output>
    </>
  );
}

describe('McpServersEditor', () => {
  it('renders MCP cards, edits lists, and keeps auth header input separate from plaintext config', async () => {
    const user = userEvent.setup();
    render(<Harness />);

    expect(screen.getByText('express')).toBeInTheDocument();
    expect(screen.getByLabelText('传输（transport）')).toHaveValue('http');
    expect(screen.getByLabelText(/MCP_LOOKUP_AUTH 鉴权头值（状态：已配置）/)).toHaveAttribute(
      'type',
      'password',
    );
    expect(screen.getByLabelText(/allowed_tools/)).toHaveValue('query_express');
    expect(screen.getByLabelText(/write_tools/)).toHaveValue('save_note');

    fireEvent.change(screen.getByLabelText(/allowed_tools/), {
      target: { value: 'query_express\nquery_order' },
    });
    fireEvent.change(screen.getByLabelText(/write_tools/), {
      target: { value: 'save_note, create_ticket' },
    });
    const raw = screen.getByTestId('raw-json').textContent ?? '';
    const edited = JSON.parse(raw) as Array<Record<string, unknown>>;
    expect(edited[0].allowed_tools).toEqual(['query_express', 'query_order']);
    expect(edited[0].write_tools).toEqual(['save_note', 'create_ticket']);

    await user.type(screen.getByLabelText(/MCP_LOOKUP_AUTH 鉴权头值/), 'Bearer mcp-secret');
    expect(screen.getByTestId('header-draft')).toHaveTextContent('Bearer mcp-secret');
    expect(screen.getByTestId('raw-json')).not.toHaveTextContent('mcp-secret');
  });

  it('switches an HTTP server to stdio command array and validates transport fields', async () => {
    const user = userEvent.setup();
    render(<Harness />);

    await user.selectOptions(screen.getByLabelText('传输（transport）'), 'stdio');
    expect(await screen.findByRole('alert')).toHaveTextContent('stdio 传输必须填写 command');
    const command = screen.getByLabelText(/stdio 命令数组/);
    fireEvent.change(command, {
      target: { value: 'npx\n-y\n@modelcontextprotocol/server-filesystem' },
    });

    const edited = JSON.parse(screen.getByTestId('raw-json').textContent ?? '') as Array<
      Record<string, unknown>
    >;
    expect(edited[0].transport).toBe('stdio');
    expect(edited[0].command).toEqual(['npx', '-y', '@modelcontextprotocol/server-filesystem']);
    expect(edited[0]).not.toHaveProperty('url');
    expect(edited[0].auth_header_env).toBe('MCP_LOOKUP_AUTH');
  });

  it('adds and deletes cards, syncs raw JSON, and locks cards while raw JSON is broken', async () => {
    const user = userEvent.setup();
    render(<Harness />);

    await user.click(screen.getByRole('button', { name: '新增 MCP Server' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('http 传输必须填写 url');
    const newCard = screen.getByRole('region', { name: 'MCP Server mcp-2' });
    await user.type(
      within(newCard).getByLabelText(/HTTP URL/),
      'https://backup-mcp.example.test/rpc',
    );
    let edited = JSON.parse(screen.getByTestId('raw-json').textContent ?? '') as Array<
      Record<string, unknown>
    >;
    expect(edited.map((item) => item.name)).toEqual(['express', 'mcp-2']);
    await user.click(
      within(screen.getByRole('region', { name: 'MCP Server mcp-2' })).getByRole('button', {
        name: '删除 MCP Server mcp-2',
      }),
    );
    edited = JSON.parse(screen.getByTestId('raw-json').textContent ?? '') as Array<
      Record<string, unknown>
    >;
    expect(edited).toHaveLength(1);

    const raw = screen.getByLabelText('MCP Server 配置 JSON 数组');
    fireEvent.change(raw, { target: { value: '{}' } });
    expect(await screen.findByRole('alert')).toHaveTextContent('必须是 JSON 数组');
    expect(screen.getByLabelText('名称（name）')).toBeDisabled();

    fireEvent.change(raw, {
      target: {
        value: JSON.stringify([
          {
            name: 'filesystem',
            transport: 'http',
            url: 'https://fs.example.test/rpc',
          },
        ]),
      },
    });
    expect(screen.getByLabelText('名称（name）')).toBeEnabled();
    expect(screen.getByLabelText('名称（name）')).toHaveValue('filesystem');
  });
});
