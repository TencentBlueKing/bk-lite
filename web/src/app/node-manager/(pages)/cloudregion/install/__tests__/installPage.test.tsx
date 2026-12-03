import React from 'react';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import menu from '@/app/node-manager/constants/menu.json';
import InstallPage from '../page';

const WINDOWS_COMMAND =
  'bklite-controller-bootstrap.exe --server "https://node.example" --bulk-token abc --node_ip "<主机IP>" --require-https --skip-tls';
const LINUX_COMMAND = 'curl -fsSLk https://node.example/bootstrap | sudo bash -s -- --node_ip <主机IP>';
const SECRET = 'secret-password-sentinel';
const TOKEN = 'secret-token-sentinel';
const COMMAND = 'secret-command-sentinel';

const api = vi.hoisted(() => ({
  listInstallPageRemote: vi.fn(),
  listInstallPageRemoteNodes: vi.fn(),
  retryInstallPage: vi.fn(),
  listInstallPageManual: vi.fn(),
  listInstallPageManualHosts: vi.fn(),
  listInstallPageBulk: vi.fn(),
  listInstallPageBulkAttempts: vi.fn(),
  adjustInstallPageBulk: vi.fn(),
  copyBulkInstall: vi.fn(),
  revokeBulkInstall: vi.fn(),
  downloadBulkBootstrap: vi.fn()
}));

const permissions = vi.hoisted(() => ({
  granted: new Set<string>(['View', 'Edit', 'InstallController'])
}));

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({
    t: (key: string) =>
      (
        {
          'node-manager.cloudregion.installPage.remoteTab': '远程任务',
          'node-manager.cloudregion.installPage.manualTab': '手动安装',
          'node-manager.cloudregion.installPage.bulkTab': '批量命令',
          'node-manager.cloudregion.installPage.detail': '明细',
          'node-manager.cloudregion.installPage.copy': '复制',
          'node-manager.cloudregion.installPage.revoke': '撤销',
          'node-manager.cloudregion.installPage.adjust': '调整',
          'node-manager.cloudregion.installPage.retry': '重试',
          'node-manager.cloudregion.installPage.batchUnavailable': '这条命令现在不能复制',
          'node-manager.cloudregion.installPage.ipPlaceholder': '完整 IP',
          'node-manager.cloudregion.installPage.acceptedIp': '已受理 IP',
          'node-manager.cloudregion.installPage.createdAt': '创建时间',
          'node-manager.cloudregion.installPage.expiresAt': '到期时间',
          'node-manager.cloudregion.installPage.architecture': 'CPU 架构',
          'node-manager.cloudregion.installPage.version': '版本',
          'node-manager.cloudregion.installPage.type': '类型',
          'node-manager.cloudregion.installPage.typeInstall': '安装',
          'node-manager.cloudregion.installPage.typeUninstall': '卸载',
          'node-manager.cloudregion.Configuration.system': '操作系统',
          'node-manager.cloudregion.Configuration.linux': 'Linux',
          'node-manager.cloudregion.Configuration.windows': 'Windows',
          'node-manager.cloudregion.node.status': '状态',
          'node-manager.cloudregion.node.installController': '安装控制器',
          'common.copySuccess': '复制成功',
          'common.confirm': '确定',
          'common.search': '搜索',
          'common.select': '请选择',
          'common.noAuth': '无权限'
        } as Record<string, string>
      )[key] || key
  })
}));

vi.mock('next/navigation', () => ({
  usePathname: () => '/node-manager/cloudregion/install',
  useSearchParams: () => ({
    get: (key: string) => (key === 'cloud_region_id' ? '1' : null)
  })
}));

vi.mock('@/hooks/usePermissions', () => ({
  default: () => ({
    hasPermission: (required: string[]) => required.some((item) => permissions.granted.has(item))
  })
}));

vi.mock('@/app/node-manager/api/useControllerApi', () => ({
  default: () => api
}));

vi.mock('@/app/node-manager/api/useNodeApi', () => ({
  default: () => ({ getPackages: vi.fn() })
}));

vi.mock('../../mainlayout/layout', () => ({
  default: ({ children }: { children: React.ReactNode }) => <div>{children}</div>
}));

vi.mock('../../node/controllerInstall', () => ({
  default: () => <div>安装向导</div>
}));

vi.mock('../../node/controllerInstall/installing/retryInstallModal', () => {
  const RetryInstallModal = React.forwardRef(() => null);
  RetryInstallModal.displayName = 'RetryInstallModal';
  return { default: RetryInstallModal };
});

vi.mock('@/components/custom-table', () => ({
  default: ({
    columns = [],
    dataSource = []
  }: {
    columns?: Array<{
      key?: string;
      dataIndex?: string;
      render?: (value: unknown, row: Record<string, unknown>, index: number) => React.ReactNode;
    }>;
    dataSource?: Array<Record<string, unknown>>;
  }) => (
    <table>
      <tbody>
        {dataSource.map((row, index) => (
          <tr key={String(row.id ?? row.task_node_id ?? index)}>
            {columns.map((column) => (
              <td key={column.key || column.dataIndex}>
                {column.render
                  ? column.render(column.dataIndex ? row[column.dataIndex] : undefined, row, index)
                  : column.dataIndex
                    ? String(row[column.dataIndex] ?? '')
                    : null}
              </td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  )
}));

function installMatchMedia() {
  Object.defineProperty(window, 'matchMedia', {
    writable: true,
    value: (query: string) => ({
      matches: false,
      media: query,
      onchange: null,
      addListener: () => undefined,
      removeListener: () => undefined,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
      dispatchEvent: () => false
    })
  });
}

function remotePayload() {
  return {
    count: 2,
    page: 1,
    page_size: 20,
    items: [
      {
        id: 11,
        created_at: '2026-12-01T00:00:00Z',
        created_by: 'remote-owner',
        type: 'install',
        os: 'linux',
        package_version: '1.0.0',
        success_count: 0,
        failure_count: 1,
        running_count: 0,
        password: SECRET,
        token: TOKEN,
        command: COMMAND
      },
      {
        id: 12,
        created_at: '2026-12-01T00:00:00Z',
        created_by: 'remote-owner',
        type: 'uninstall',
        os: 'linux',
        package_version: '',
        success_count: 0,
        failure_count: 1,
        running_count: 0
      }
    ]
  };
}

describe('cloud region install page', () => {
  beforeEach(() => {
    installMatchMedia();
    permissions.granted = new Set(['View', 'Edit', 'InstallController']);
    Object.values(api).forEach((item) => item.mockReset());
    api.listInstallPageRemote.mockResolvedValue(remotePayload());
    api.listInstallPageManual.mockResolvedValue({
      count: 1,
      page: 1,
      page_size: 20,
      items: [
        {
          id: 21,
          created_at: '2026-12-01T00:00:00Z',
          created_by: 'manual-owner',
          os: 'linux',
          cpu_architecture: 'x86_64',
          package_version: '1.0.0',
          package_version_id: 1,
          host_count: 1,
          waiting_count: 1,
          installed_count: 0,
          incomplete_count: 0
        }
      ]
    });
    api.listInstallPageBulk.mockResolvedValue({
      count: 1,
      page: 1,
      page_size: 20,
      items: [
        {
          id: 31,
          created_at: '2026-12-01T00:00:00Z',
          created_by: 'bulk-owner',
          os: 'windows',
          package_version: '9.9.9',
          package_version_id: 9,
          accepted_count: 0,
          max_success_count: 10,
          expires_at: '2026-12-02T00:00:00Z',
          status: 'active',
          password: SECRET,
          token: TOKEN,
          command: COMMAND
        }
      ]
    });
    api.listInstallPageRemoteNodes.mockImplementation(async (taskId: number) => ({
      count: 1,
      page: 1,
      page_size: 20,
      items: [
        {
          task_node_id: taskId === 12 ? 102 : 101,
          ip: '10.1.1.1',
          node_name: 'host',
          node_id: '',
          os: 'linux',
          status: 'error',
          username: 'root',
          port: 22,
          password: SECRET,
          private_key: 'secret-private-key-sentinel',
          token: TOKEN,
          result: {
            password: SECRET,
            steps: [{ action: 'install', status: 'error', message: 'failed step' }],
            failure: { message: 'boom' }
          }
        }
      ]
    }));
  });

  it('registers the install entry after nodes in both languages', () => {
    (['zh', 'en'] as const).forEach((language) => {
      const children = menu[language][0].children;
      const nodeIndex = children.findIndex((item) => item.url === '/node-manager/cloudregion/node');
      const install = children[nodeIndex + 1];
      expect(install.url).toBe('/node-manager/cloudregion/install');
      expect(install.name).toBe('cloud_region_node');
      expect(install.icon).toBe('renwu');
    });
  });

  it('filters each delivery list with its own fields', async () => {
    const user = userEvent.setup({ delay: null });
    render(<InstallPage />);

    expect(await screen.findByText('创建时间')).toBeTruthy();
    expect(screen.queryByText('到期时间')).toBeNull();
    expect(screen.queryByText('CPU 架构')).toBeNull();
    await user.click(screen.getAllByRole('combobox')[1]);
    expect(document.querySelector('.ant-picker')).toBeTruthy();

    await user.click(screen.getAllByRole('combobox')[0]);
    await user.click(await screen.findByText('类型', { selector: '.ant-select-item-option-content' }));
    await user.click(screen.getAllByRole('combobox')[1]);
    await user.click(await screen.findByText('安装', { selector: '.enum-option-item span' }));
    await user.click(screen.getByRole('button', { name: /确\s*定/ }));
    await waitFor(() => {
      expect(api.listInstallPageRemote).toHaveBeenCalledWith(
        expect.objectContaining({ type: 'install', cloud_region_id: 1 })
      );
    });

    await user.click(screen.getAllByRole('combobox')[0]);
    await user.click(await screen.findByText('完整 IP', { selector: '.ant-select-item-option-content' }));
    await user.type(screen.getAllByRole('combobox')[1], '10.1.1.1');
    await user.click(screen.getByRole('button', { name: /搜索/ }));
    await waitFor(() => {
      expect(api.listInstallPageRemote).toHaveBeenCalledWith(
        expect.objectContaining({ ip: '10.1.1.1', type: 'install', cloud_region_id: 1 })
      );
    });

    await user.click(screen.getByRole('tab', { name: '手动安装' }));
    await user.click(screen.getAllByRole('combobox')[0]);
    expect(await screen.findByText('CPU 架构', { selector: '.ant-select-item-option-content' })).toBeTruthy();
    expect(screen.getByText('完整 IP', { selector: '.ant-select-item-option-content' })).toBeTruthy();
    expect(screen.queryByText('到期时间', { selector: '.ant-select-item-option-content' })).toBeNull();

    await user.click(screen.getByRole('tab', { name: '批量命令' }));
    await user.click(screen.getAllByRole('combobox')[0]);
    expect(await screen.findByText('到期时间', { selector: '.ant-select-item-option-content' })).toBeTruthy();
    expect(screen.getByText('已受理 IP', { selector: '.ant-select-item-option-content' })).toBeTruthy();
    expect(screen.getByText('状态', { selector: '.ant-select-item-option-content' })).toBeTruthy();
  }, 15000);

  it('opens the same install wizard from the page and keeps the three tabs', async () => {
    const user = userEvent.setup();
    render(<InstallPage />);

    expect(await screen.findAllByText('remote-owner')).toHaveLength(2);
    expect(screen.getByRole('tab', { name: '远程任务' }).getAttribute('aria-selected')).toBe('true');
    expect(screen.getByRole('tab', { name: '手动安装' })).toBeTruthy();
    expect(screen.getByRole('tab', { name: '批量命令' })).toBeTruthy();
    expect(screen.queryByText('manual-owner')).toBeNull();

    await user.click(screen.getByRole('button', { name: '安装控制器' }));
    expect(screen.getByText('安装向导')).toBeTruthy();
  });

  it('hides install, copy, revoke, adjust and retry from a viewer', async () => {
    permissions.granted = new Set(['View']);
    const user = userEvent.setup();
    render(<InstallPage />);

    expect(await screen.findAllByText('remote-owner')).toHaveLength(2);
    expect(screen.queryByRole('button', { name: '安装控制器' })).toBeNull();
    await user.click(screen.getByRole('tab', { name: '批量命令' }));
    expect(await screen.findByText('bulk-owner')).toBeTruthy();
    expect(screen.queryByRole('button', { name: '复制' })).toBeNull();
    expect(screen.queryByRole('button', { name: '撤销' })).toBeNull();
    expect(screen.queryByRole('button', { name: '调整' })).toBeNull();
    await user.click(screen.getByRole('tab', { name: '远程任务' }));
    await user.click((await screen.findAllByRole('button', { name: '明细' }))[0]);
    expect(await screen.findByText(/failed step/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: '重试' })).toBeNull();
  });

  it('does not render secrets and only retries failed installs', async () => {
    const user = userEvent.setup();
    render(<InstallPage />);
    expect(await screen.findAllByText('remote-owner')).toHaveLength(2);
    expect(document.body.textContent).not.toContain(SECRET);
    expect(document.body.textContent).not.toContain(TOKEN);
    expect(document.body.textContent).not.toContain(COMMAND);

    const details = await screen.findAllByRole('button', { name: '明细' });
    await user.click(details[0]);
    expect(await screen.findByRole('button', { name: '重试' })).toBeTruthy();
    expect(screen.getByText(/failed step/)).toBeTruthy();
    expect(screen.getByText(/boom/)).toBeTruthy();
    expect(document.body.textContent).not.toContain(SECRET);
    expect(document.body.textContent).not.toContain('secret-private-key-sentinel');

    await user.click(details[1]);
    await waitFor(() => {
      expect(api.listInstallPageRemoteNodes).toHaveBeenCalledWith(12, expect.any(Object));
    });
    expect(screen.queryByRole('button', { name: '重试' })).toBeNull();
  });

  it('does not copy or download when the command body is empty', async () => {
    const user = userEvent.setup();
    const writeText = vi.spyOn(navigator.clipboard, 'writeText').mockResolvedValue(undefined);
    api.copyBulkInstall.mockResolvedValue({
      command: '',
      download: { filename: 'bklite-controller-bootstrap.exe', url: '/bootstrap/' }
    });
    render(<InstallPage />);
    await user.click(await screen.findByRole('tab', { name: '批量命令' }));
    await user.click(await screen.findByRole('button', { name: '复制' }));

    await waitFor(() => {
      expect(api.copyBulkInstall).toHaveBeenCalledWith(31);
    });
    expect(writeText).not.toHaveBeenCalled();
    expect(api.downloadBulkBootstrap).not.toHaveBeenCalled();
  });

  it('copies a windows command and downloads the bootstrap with the session client', async () => {
    const user = userEvent.setup();
    const writeText = vi.spyOn(navigator.clipboard, 'writeText').mockResolvedValue(undefined);
    api.copyBulkInstall.mockResolvedValue({
      command: WINDOWS_COMMAND,
      download: {
        filename: 'bklite-controller-bootstrap.exe',
        url: '/api/proxy/node_mgmt/api/installer/controller/bulk_install/31/bootstrap/'
      }
    });
    api.downloadBulkBootstrap.mockResolvedValue(new Blob(['exe']));
    URL.createObjectURL = vi.fn(() => 'blob:bootstrap');
    URL.revokeObjectURL = vi.fn();
    render(<InstallPage />);
    await user.click(await screen.findByRole('tab', { name: '批量命令' }));
    expect(screen.getByRole('button', { name: '撤销' })).toBeTruthy();
    expect(screen.getByRole('button', { name: '调整' })).toBeTruthy();
    await user.click(await screen.findByRole('button', { name: '复制' }));

    await waitFor(() => {
      expect(writeText).toHaveBeenCalledWith(WINDOWS_COMMAND);
      expect(api.downloadBulkBootstrap).toHaveBeenCalledWith(31);
    });
    expect(document.querySelector('a[href*="windows/download"]')).toBeNull();
    expect(document.querySelector('a[href*="abc"]')).toBeNull();
  });

  it('keeps a linux copy as text and does not download a bootstrap', async () => {
    const user = userEvent.setup();
    const writeText = vi.spyOn(navigator.clipboard, 'writeText').mockResolvedValue(undefined);
    api.listInstallPageBulk.mockResolvedValue({
      count: 1,
      page: 1,
      page_size: 20,
      items: [
        {
          id: 32,
          created_at: '2026-12-01T00:00:00Z',
          created_by: 'linux-owner',
          os: 'linux',
          package_version: '1.2.3',
          package_version_id: 3,
          accepted_count: 0,
          max_success_count: 10,
          expires_at: '2026-12-02T00:00:00Z',
          status: 'active'
        }
      ]
    });
    api.copyBulkInstall.mockResolvedValue({ command: LINUX_COMMAND });
    render(<InstallPage />);
    await user.click(await screen.findByRole('tab', { name: '批量命令' }));
    await user.click(await screen.findByRole('button', { name: '复制' }));
    await waitFor(() => {
      expect(writeText).toHaveBeenCalledWith(LINUX_COMMAND);
    });
    expect(api.downloadBulkBootstrap).not.toHaveBeenCalled();
  });
});
