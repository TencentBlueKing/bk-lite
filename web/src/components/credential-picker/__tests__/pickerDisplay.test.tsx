import React from 'react';
import '@ant-design/v5-patch-for-react-19';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeAll, expect, it, vi } from 'vitest';
import CredentialPicker, { CredentialPickerChrome } from '../index';
import { ToolCredentialPicker } from '@/app/opspilot/components/skill/toolCredentialPicker';

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({ t: (key: string, fallback?: string) => fallback || key }),
}));

const pickerApi = vi.hoisted(() => ({
  listSelectableCredentials: vi.fn(async () => [
    { credential_id: 'ssh-password', type: 'ssh', name: 'SSH password account', fields: { auth_method: 'password' } },
    { credential_id: 'ssh-key', type: 'ssh', name: 'SSH private key account', fields: { auth_method: 'key' } },
  ]),
  listSelectableTypes: vi.fn(async () => [{ key: 'ssh', name: 'SSH', categories: ['network'], fields: [] }]),
  createCredential: vi.fn(),
  getCredentialPermissions: vi.fn(async () => []),
}));
vi.mock('../api', () => ({ useCredentialPickerApi: () => pickerApi }));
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

it('选择项只显示凭据名称，仍以 credential_id 作为选择值', () => {
  const onChange = vi.fn();
  const options = [{ label: '生产 SNMP', value: 'crd-snmp-1' }];
  const { container } = render(
    <CredentialPickerChrome value="crd-snmp-1" options={options}
      canAdd={false} canView={false} onChange={onChange} />,
  );
  expect(screen.getByText('生产 SNMP')).toBeTruthy();
  expect(container.textContent).not.toContain('crd-snmp-1');
  expect(onChange).not.toHaveBeenCalled();
});

it('失效的凭据 ID 不显示在下拉输入框里', () => {
  const { container } = render(
    <CredentialPickerChrome value="crd-disabled" options={[]}
      canAdd={false} canView={false} />,
  );
  expect(container.textContent).not.toContain('crd-disabled');
});

it('手填、可见凭据和不可用绑定名称一起出现，且不显示凭据 ID', async () => {
  const previousCredentials = pickerApi.listSelectableCredentials.getMockImplementation();
  const previousTypes = pickerApi.listSelectableTypes.getMockImplementation();
  pickerApi.listSelectableCredentials.mockResolvedValue([
    { credential_id: 'crd-visible', type: 'sql', name: '可见数据库账号', fields: {} },
  ]);
  pickerApi.listSelectableTypes.mockResolvedValue([
    { key: 'sql', name: 'SQL', categories: ['database'], fields: [] },
  ]);
  const previousPermissions = pickerApi.getCredentialPermissions.getMockImplementation();
  pickerApi.getCredentialPermissions.mockResolvedValue(['View', 'Add']);
  try {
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
  } finally {
    if (previousCredentials) pickerApi.listSelectableCredentials.mockImplementation(previousCredentials);
    if (previousTypes) pickerApi.listSelectableTypes.mockImplementation(previousTypes);
    if (previousPermissions) pickerApi.getCredentialPermissions.mockImplementation(previousPermissions);
  }
});

it.each([undefined, 'password'] as const)('SSH 认证方式筛选 %s 不影响其他调用方', async (sshAuthMethod) => {
  render(<CredentialPicker category="network" type="ssh" sshAuthMethod={sshAuthMethod} />);
  await waitFor(() => expect(pickerApi.listSelectableCredentials).toHaveBeenCalledWith({ category: 'network', type: 'ssh' }));
  fireEvent.mouseDown(screen.getByRole('combobox'));
  expect(await screen.findByText('SSH password account')).toBeTruthy();
  if (sshAuthMethod) expect(screen.queryByText('SSH private key account')).toBeNull();
  else expect(screen.getByText('SSH private key account')).toBeTruthy();
});
