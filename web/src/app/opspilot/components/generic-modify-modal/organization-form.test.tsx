import React from 'react';
import '@ant-design/v5-patch-for-react-19';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import GenericModifyModal from './index';

vi.mock('@/utils/i18n', () => ({ useTranslation: () => ({ t: (key: string) => key }) }));
vi.mock('@/context/userInfo', () => ({ useUserInfoContext: () => ({ selectedGroup: { id: 1 } }) }));
vi.mock('@/components/group-tree-select', () => ({
  default: ({ value, onChange, lockedValues, placeholder, id }: { value?: (number | string)[]; onChange: (ids: (number | string)[]) => void; lockedValues?: (number | string)[]; placeholder: string; id: string }) => (
    <input id={id} aria-label={placeholder} data-locked={lockedValues?.join(',')} value={value?.join(',') || ''} onChange={event => onChange(event.target.value.split(',').filter(Boolean))} />
  ),
}));

beforeEach(() => {
  window.matchMedia = vi.fn().mockImplementation(() => ({ matches: false, addListener: vi.fn(), removeListener: vi.fn(), addEventListener: vi.fn(), removeEventListener: vi.fn() }));
});
afterEach(cleanup);

it.each(['skill', 'studio'])('%s preserves labels, validation text, defaults and locking', async formType => {
  render(<GenericModifyModal visible formType={formType} initialValues={undefined} onCancel={vi.fn()} onConfirm={vi.fn()} />);
  const prefix = `${formType}.form`;
  expect(screen.getByLabelText(`${prefix}.manageGroup`)).toHaveProperty('value', '1');
  expect(screen.getByLabelText(`${prefix}.usageGroup`)).toHaveProperty('dataset.locked', '1');
  expect(screen.getByLabelText(`${prefix}.name`)).toHaveProperty('placeholder', `common.inputMsg${prefix}.name`);
  fireEvent.click(screen.getByRole('button', { name: 'common.confirm' }));
  expect(await screen.findByText(`common.inputMsg${prefix}.name!`)).toBeTruthy();
  expect(screen.getByText(`common.inputMsg${prefix}.introduction!`)).toBeTruthy();
});

it.each([['skill', '1', 1], ['studio', '1', 3]])('%s keeps its own empty usage fallback', async (formType, usage, typeValue) => {
  const confirm = vi.fn();
  render(<GenericModifyModal visible formType={formType} initialValues={{ name: 'N', introduction: 'I', team: [1], usage_team: [] }} onCancel={vi.fn()} onConfirm={confirm} />);
  await screen.findByDisplayValue('N');
  expect(screen.getByLabelText(`${formType}.form.usageGroup`)).toHaveProperty('value', usage);
  fireEvent.click(screen.getByRole('button', { name: 'common.confirm' }));
  await waitFor(() => expect(confirm).toHaveBeenCalledOnce());
  expect(confirm.mock.calls[0][0]).toMatchObject({ [formType === 'skill' ? 'skill_type' : 'bot_type']: typeValue });
});

it('resets stale choices when switching from skill to studio', async () => {
  const props = { visible: true, onCancel: vi.fn(), onConfirm: vi.fn() };
  const { rerender } = render(<GenericModifyModal {...props} formType="skill" initialValues={{ name: 'S', introduction: 'I', team: [2], usage_team: [2, 3] }} />);
  await screen.findByDisplayValue('S');
  fireEvent.change(screen.getByLabelText('skill.form.usageGroup'), { target: { value: '2,9' } });
  rerender(<GenericModifyModal {...props} formType="studio" initialValues={{ name: 'T', introduction: 'J', team: [4] }} />);
  await screen.findByDisplayValue('T');
  expect(screen.getByLabelText('studio.form.usageGroup')).toHaveProperty('value', '4');
  expect(screen.getByLabelText('studio.form.usageGroup')).toHaveProperty('dataset.locked', '4');
});

it.each([
  ['skill', [2, 3]],
  ['studio', [2, '3', 'oops']],
])('%s preserves its usage organization value types', async (formType, expectedUsage) => {
  const confirm = vi.fn();
  render(<GenericModifyModal visible formType={formType} initialValues={{ name: 'N', introduction: 'I', team: [2], usage_team: ['3', 'oops'] }} onCancel={vi.fn()} onConfirm={confirm} />);
  await screen.findByDisplayValue('N');
  fireEvent.click(screen.getByRole('button', { name: 'common.confirm' }));
  await waitFor(() => expect(confirm).toHaveBeenCalledOnce());
  expect(confirm.mock.calls[0][0].usage_team).toEqual(expectedUsage);
});

it.each(['skill', 'studio'])('%s drops cancelled edits and locks the new management team on reopen', async formType => {
  const props = { formType, visible: true, onCancel: vi.fn(), onConfirm: vi.fn() };
  const original = { name: 'Original', introduction: 'I', team: [2], usage_team: [2, 3] };
  const { rerender } = render(<GenericModifyModal {...props} initialValues={original} />);
  fireEvent.change(await screen.findByDisplayValue('Original'), { target: { value: 'Unsaved' } });
  fireEvent.click(screen.getByRole('button', { name: 'common.cancel' }));
  expect(props.onCancel).toHaveBeenCalledOnce();
  rerender(<GenericModifyModal {...props} visible={false} initialValues={original} />);
  rerender(<GenericModifyModal {...props} initialValues={{ ...original, team: [8], usage_team: [9] }} />);
  await screen.findByDisplayValue('Original');
  const usage = screen.getByLabelText(`${formType}.form.usageGroup`);
  // 再次打开时原表单会合并重置后的当前组织 1，保留原来的提交顺序。
  await waitFor(() => expect(usage).toHaveProperty('value', '8,1,9'));
  expect(usage).toHaveProperty('dataset.locked', '8');
  expect(props.onConfirm).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button', { name: 'common.confirm' }));
  await waitFor(() => expect(props.onConfirm).toHaveBeenCalledOnce());
  expect(props.onConfirm.mock.calls[0][0]).toMatchObject({ name: 'Original', team: [8], usage_team: [8, 1, 9] });
});
