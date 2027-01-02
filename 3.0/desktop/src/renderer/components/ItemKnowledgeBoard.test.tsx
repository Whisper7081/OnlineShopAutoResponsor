import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import * as rulesApi from '../api/rules';
import { useToastStore } from '../stores/toastStore';
import ItemKnowledgeBoard from './ItemKnowledgeBoard';
import Toaster from './Toaster';

vi.mock('../api/rules', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../api/rules')>();
  return {
    ...actual,
    listItemKnowledge: vi.fn(),
    getItemKnowledge: vi.fn(),
    syncItemSnapshot: vi.fn(),
    syncSellerItems: vi.fn(),
    saveItemKnowledge: vi.fn(),
    uploadItemImage: vi.fn(),
    deleteItemImage: vi.fn(),
  };
});

function renderBoard() {
  return render(
    <>
      <ItemKnowledgeBoard />
      <Toaster />
    </>,
  );
}

describe('ItemKnowledgeBoard', () => {
  beforeEach(() => {
    useToastStore.setState({ toasts: [] });
    vi.mocked(rulesApi.listItemKnowledge).mockResolvedValue({
      count: 1,
      items: [
        {
          item_id: 'item-1',
          title: '定制立牌',
          price: '39.9',
          has_notes: true,
          aliases: ['立牌'],
          image_count: 1,
          updated_at: '2026-12-15T10:00:00+00:00',
        },
      ],
    });
    vi.mocked(rulesApi.getItemKnowledge).mockResolvedValue({
      item_id: 'item-1',
      title: '定制立牌',
      description: '双面高清印刷',
      price: '39.9',
      condition: '全新',
      attributes: {},
      source_image_urls: [],
      notes: '厚度 5mm',
      aliases: ['立牌'],
      images: [
        {
          image_id: 'img_01',
          filename: 'img_01.png',
          mime_type: 'image/png',
          send_note: '买家问尺寸时发送',
          public_url: '',
          created_at: '2026-12-15T10:00:00+00:00',
        },
      ],
      updated_at: '2026-12-15T10:00:00+00:00',
    });
  });

  it('批量同步刷新快照时保留未保存的补充文字', async () => {
    vi.mocked(rulesApi.syncSellerItems).mockResolvedValue({ count: 1 });
    renderBoard();
    await userEvent.click(await screen.findByText('定制立牌'));
    const notes = await screen.findByLabelText(/补充文字资料/);
    await userEvent.type(notes, '草稿');
    await userEvent.click(screen.getByRole('button', { name: '一键同步闲鱼在售商品' }));
    expect(await screen.findByText('已同步 1 件在售商品')).toBeInTheDocument();
    expect(rulesApi.getItemKnowledge).toHaveBeenCalledTimes(2);
    expect(notes).toHaveValue('厚度 5mm草稿');
  });

  it('批量同步后刷新列表', async () => {
    vi.mocked(rulesApi.syncSellerItems).mockResolvedValue({ count: 3 });
    renderBoard();
    await userEvent.click(await screen.findByRole('button', { name: '一键同步闲鱼在售商品' }));
    expect(await screen.findByText('已同步 3 件在售商品')).toBeInTheDocument();
    expect(rulesApi.listItemKnowledge).toHaveBeenCalledTimes(2);
  });

  it('展示已抓取商品清单、详情编辑与图片发送说明，并支持二次确认保存', async () => {
    vi.mocked(rulesApi.saveItemKnowledge).mockResolvedValue({
      item_id: 'item-1',
      title: '定制立牌',
      description: '双面高清印刷',
      price: '39.9',
      condition: '全新',
      attributes: {},
      source_image_urls: [],
      notes: '厚度 5mm，支持来图',
      aliases: ['立牌', 'A款'],
      images: [],
      updated_at: '2026-12-15T10:05:00+00:00',
    });

    renderBoard();
    await userEvent.click(await screen.findByText('定制立牌'));
    expect(await screen.findByText('买家问尺寸时发送')).toBeInTheDocument();

    const notesBox = screen.getByLabelText(/补充文字资料/);
    await userEvent.clear(notesBox);
    await userEvent.type(notesBox, '厚度 5mm，支持来图');
    await userEvent.click(screen.getByRole('button', { name: '保存商品资料' }));
    expect(rulesApi.saveItemKnowledge).not.toHaveBeenCalled();

    const dialog = screen.getByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: '确认保存' }));
    expect(rulesApi.saveItemKnowledge).toHaveBeenCalledWith(
      'item-1',
      expect.objectContaining({ notes: '厚度 5mm，支持来图' }),
    );
  });
});
