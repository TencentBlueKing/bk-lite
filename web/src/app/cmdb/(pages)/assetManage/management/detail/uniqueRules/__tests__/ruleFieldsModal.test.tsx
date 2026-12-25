import React, { createRef } from 'react';
import '@ant-design/v5-patch-for-react-19';
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeAll, expect, it, vi } from 'vitest';
import RuleFieldsModal, { type RuleFieldsModalRef } from '../../ruleFieldsModal';

vi.mock('@/utils/i18n', () => ({ useTranslation: () => ({ t: (key: string) => key }) }));

beforeAll(() => {
  window.matchMedia = vi.fn().mockReturnValue({ matches: false, addListener: vi.fn(), removeListener: vi.fn() });
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

const candidateFields = [
  { attr_id: 'blocked', attr_name: 'Blocked', selectable: false, disabled_reason: 'In use' },
  { attr_id: 'available', attr_name: 'Available', selectable: true, disabled_reason: '' },
];

it.each(['label', 'default'] as const)('%s 搜索模式保留可选顺序、禁用原因和创建提交', async (searchMode) => {
  const ref = createRef<RuleFieldsModalRef>();
  const onSubmit = vi.fn().mockResolvedValue(undefined);
  render(<RuleFieldsModal ref={ref} searchMode={searchMode} onSubmit={onSubmit} />);

  act(() => ref.current?.showModal({ mode: 'create', candidateFields }));
  expect(screen.getByText('Model.addUniqueRule')).toBeTruthy();
  fireEvent.mouseDown(screen.getByRole('combobox'));
  const options = await screen.findAllByRole('option');
  expect(options[0].getAttribute('aria-label')).toBe('Available');
  expect(options[1].getAttribute('aria-label')).toBe('Blocked（In use）');
  expect(screen.getByText('Blocked（In use）').closest('.ant-select-item-option')?.classList.contains('ant-select-item-option-disabled')).toBe(true);
  fireEvent.click(screen.getByText('Available'));
  fireEvent.click(screen.getByText('common.confirm'));
  await waitFor(() => expect(onSubmit).toHaveBeenCalledWith(['available'], undefined));
});

it('编辑预填字段并传回规则 ID，取消后可重新打开', async () => {
  const ref = createRef<RuleFieldsModalRef>();
  const onSubmit = vi.fn().mockResolvedValue(undefined);
  render(<RuleFieldsModal ref={ref} searchMode="label" onSubmit={onSubmit} />);
  const rule = { rule_id: 'rule-1', field_ids: ['available'] };

  act(() => ref.current?.showModal({ mode: 'edit', rule, candidateFields }));
  expect(screen.getByText('Model.editUniqueRule')).toBeTruthy();
  expect(screen.getByText('Available')).toBeTruthy();
  fireEvent.click(screen.getByText('common.cancel'));
  act(() => ref.current?.showModal({ mode: 'edit', rule, candidateFields }));
  fireEvent.click(screen.getByText('common.confirm'));
  await waitFor(() => expect(onSubmit).toHaveBeenCalledWith(['available'], 'rule-1'));
});
