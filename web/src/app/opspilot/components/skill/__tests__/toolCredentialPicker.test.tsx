import React from 'react';
import '@ant-design/v5-patch-for-react-19';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeAll, expect, it, vi } from 'vitest';
import { ToolCredentialPicker } from '../toolCredentialPicker';

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({ t: (key: string, fallback?: string) => fallback || key }),
}));

const pickerApi = vi.hoisted(() => ({
  listSelectableCredentials: vi.fn(async () => [
    { credential_id: 'crd-visible', type: 'sql', name: '可见数据库账号', fields: {} },
  ]),
  listSelectableTypes: vi.fn(async () => [{ key: 'sql', name: 'SQL', categories: ['database'], fields: [] }]),
  createCredential: vi.fn(),
  getCredentialPermissions: vi.fn(async () => ['View', 'Add']),
}));
vi.mock('@/components/credential-picker/api', () => ({ useCredentialPickerApi: () => pickerApi }));
vi.mock('@/hooks/usePermissions', () => ({ default: () => ({ hasPermission: () => false }) }));

beforeAll(() => {
  Object.defineProperty(window, 'matchMedia', {
    writable: true,
    value: (query: string) => ({
      matches: false, media: query, onchange: null,
      addListener: () => undefined, removeListener: () => undefined,
      addEventListener: () => undefined, removeEventListener: () => undefined,
      dispatchEvent: () => false,
    }),
  });
});

afterEach(cleanup);

it('手填、可见凭据和不可用绑定名称一起出现，且不显示凭据 ID', async () => {
  render(
    <ToolCredentialPicker
      picker={{ type: 'sql', category: 'database' }}
      source="vault"
      credentialId="crd-hidden"
      credentialName="已停用账号"
      onChoice={() => undefined}
    />,
  );
  await waitFor(() => expect(pickerApi.listSelectableCredentials).toHaveBeenCalled());
  const [sourceSelect, credentialSelect] = screen.getAllByRole('combobox');
  expect(sourceSelect.closest('.ant-select')?.textContent).toContain('凭据管理');
  fireEvent.mouseDown(credentialSelect);
  expect(await screen.findByText('可见数据库账号')).toBeTruthy();
  expect(screen.queryByText('已有凭据')).toBeNull();
  expect(screen.getAllByText('已停用账号').length).toBeGreaterThan(0);
  expect(screen.queryByText('手动填写')).toBeNull();
  expect(screen.queryByText('system.credential.openVault')).toBeNull();
  expect(await screen.findByText('system.credential.addCredential')).toBeTruthy();
  expect(await screen.findByText('当前组织不可使用已绑定的凭据，请另选凭据或改回手填并重新填写')).toBeTruthy();
  const shown = [
    credentialSelect.closest('.ant-select')?.querySelector('.ant-select-selection-item')?.textContent || '',
    ...[...document.querySelectorAll('.ant-select-item-option-content')].map((node) => node.textContent || ''),
  ];
  expect(shown).toEqual(expect.arrayContaining(['已停用账号', '可见数据库账号']));
  for (const text of shown) {
    expect(text).not.toContain('crd-hidden');
    expect(text).not.toContain('crd-visible');
  }
  const accessibleNames = [...document.querySelectorAll('[role="option"]')].map((node) => node.getAttribute('aria-label') || '');
  expect(accessibleNames.join('\n')).not.toContain('crd-hidden');
  expect(accessibleNames.join('\n')).not.toContain('crd-visible');
});
