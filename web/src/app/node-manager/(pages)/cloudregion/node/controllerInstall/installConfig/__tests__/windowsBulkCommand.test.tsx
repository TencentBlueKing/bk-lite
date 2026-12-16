import React from 'react';
import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import InstallConfig from '../index';

const WINDOWS_COMMAND =
  'bklite-controller-bootstrap.exe --server "https://node.example" --bulk-token abc --node_ip "<主机IP>" --require-https --skip-tls';
const DOWNLOAD = {
  filename: 'bklite-controller-bootstrap.exe',
  url: '/api/proxy/node_mgmt/api/installer/controller/bulk_install/9/bootstrap/'
};

const { getPackages, getControllerList, createBulkInstall, copyBulkInstall, downloadBulkBootstrap } = vi.hoisted(() => ({
  getPackages: vi.fn(),
  getControllerList: vi.fn(),
  createBulkInstall: vi.fn(),
  copyBulkInstall: vi.fn(),
  downloadBulkBootstrap: vi.fn()
}));

vi.mock('@/hooks/useLocalizedTime', () => ({
  useLocalizedTime: () => ({
    convertToLocalizedTime: (value: string) => value,
    timeZone: 'Asia/Shanghai'
  })
}));

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({
    t: (key: string) =>
      (
        {
          'node-manager.cloudregion.Configuration.system': '操作系统',
          'node-manager.cloudregion.node.cpuArchitecture': 'CPU架构',
          'node-manager.cloudregion.node.installationMethod': '安装方式',
          'node-manager.cloudregion.node.bulkInstall': '批量命令',
          'node-manager.cloudregion.node.remoteInstall': '远程安装',
          'node-manager.cloudregion.node.manualInstall': '手动安装',
          'node-manager.cloudregion.node.sidecarVersion': '控制器版本',
          'node-manager.cloudregion.node.windowsBulkInstallDes':
            '下载引导程序，把程序和短命令一起分发。把 <主机IP> 换成该机 IPv4，并在管理员权限的命令提示符里执行。',
          'node-manager.cloudregion.node.windowsBulkCommandHint':
            '把 bklite-controller-bootstrap.exe 和这条命令放在同一目录一起分发。把 <主机IP> 换成该机 IPv4，然后在管理员权限的命令提示符里执行。',
          'node-manager.cloudregion.node.windowsBulkSidecarVersionDes':
            '所选版本会写进这条命令。目标机需要是 Windows x86_64。',
          'node-manager.cloudregion.node.bulkGenerateCommand': '生成命令',
          'node-manager.cloudregion.node.bulkCopyCommand': '复制命令',
          'node-manager.cloudregion.node.bulkCommand': '安装命令',
          'node-manager.cloudregion.node.bulkCommandReady': '命令已生成',
          'common.pleaseSelect': '请选择',
          'common.required': '必填',
          'common.cancel': '取消',
          'common.copySuccess': '复制成功'
        } as Record<string, string>
      )[key] || key
  })
}));

vi.mock('@/utils/request', () => ({
  default: () => ({ isLoading: false })
}));

vi.mock('next/navigation', () => ({
  usePathname: () => '/node-manager/cloudregion/node',
  useSearchParams: () => ({
    get: (key: string) =>
      key === 'cloud_region_id' ? '1' : key === 'name' ? 'default' : null
  })
}));

vi.mock('@/context/userInfo', () => ({
  useUserInfoContext: () => ({
    groups: [],
    groupTree: [],
    selectedGroup: { id: 1 }
  })
}));

vi.mock('@/context/client', () => ({
  useClientData: () => ({ clientData: [] })
}));

vi.mock('@/app/node-manager/api', () => ({
  default: () => ({
    installController: vi.fn(),
    getNodeList: vi.fn(),
    getPackages
  })
}));

vi.mock('@/app/node-manager/api/useControllerApi', () => ({
  default: () => ({
    manualInstallController: vi.fn(),
    getControllerList,
    createBulkInstall,
    copyBulkInstall,
    downloadBulkBootstrap
  })
}));

vi.mock('@/components/custom-table', () => ({
  default: () => <div data-testid="nodes" />
}));

vi.mock('../batchEditModal', () => ({
  default: () => null
}));

vi.mock('../excelImportModal', () => ({
  default: () => null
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

async function generateWindowsCommand(user: ReturnType<typeof userEvent.setup>) {
  render(<InstallConfig onNext={vi.fn()} cancel={vi.fn()} />);
  await user.click(await screen.findByText('批量命令'));
  await waitFor(() => {
    expect(getPackages).toHaveBeenCalledWith(
      expect.objectContaining({
        os: 'windows',
        cpu_architecture: 'x86_64'
      })
    );
  });
  await screen.findByText('1.0.0');
  await user.click(screen.getByText('生成命令'));
  expect(await screen.findByText('bklite-controller-bootstrap.exe')).toBeTruthy();
  expect(screen.getByText(WINDOWS_COMMAND)).toBeTruthy();
}

describe('windows bulk command', () => {
  beforeEach(() => {
    installMatchMedia();
    getPackages.mockReset();
    getControllerList.mockReset();
    createBulkInstall.mockReset();
    copyBulkInstall.mockReset();
    downloadBulkBootstrap.mockReset();
    getControllerList.mockResolvedValue([{ os: 'windows', cpu_architecture: 'x86_64' }]);
    getPackages.mockResolvedValue([
      { id: 7, version: '1.0.0', os: 'windows', cpu_architecture: 'x86_64' }
    ]);
    createBulkInstall.mockResolvedValue({
      batch_id: 9,
      status: 'active',
      max_success_count: 100,
      accepted_count: 0,
      failure_count: 0,
      expires_at: '2026-12-01T00:00:00Z',
      command: WINDOWS_COMMAND,
      download: DOWNLOAD,
      items: []
    });
  });

  it('shows the bootstrap download and short command after generate', async () => {
    const user = userEvent.setup();
    await generateWindowsCommand(user);

    const download = screen.getByRole('button', { name: 'bklite-controller-bootstrap.exe' });
    expect(download.getAttribute('href')).toBeNull();
    expect(screen.getByText(WINDOWS_COMMAND).textContent).toContain('--node_ip');
    expect(screen.getAllByText(/把程序和短命令一起分发|bklite-controller-bootstrap.exe 和这条命令/).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/管理员权限的命令提示符/).length).toBe(2);
  });

  it('downloads the bootstrap through the authenticated client', async () => {
    const user = userEvent.setup();
    const blob = new Blob(['exe']);
    downloadBulkBootstrap.mockResolvedValue(blob);
    URL.createObjectURL = vi.fn(() => 'blob:bootstrap');
    URL.revokeObjectURL = vi.fn();
    await generateWindowsCommand(user);

    await user.click(screen.getByRole('button', { name: 'bklite-controller-bootstrap.exe' }));

    await waitFor(() => {
      expect(downloadBulkBootstrap).toHaveBeenCalledWith(9);
    });
    expect(URL.createObjectURL).toHaveBeenCalledWith(blob);
    expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:bootstrap');
  });

  it('requests the copy API before writing the clipboard', async () => {
    const user = userEvent.setup();
    const writeText = vi.spyOn(navigator.clipboard, 'writeText').mockResolvedValue(undefined);
    copyBulkInstall.mockImplementation(async () => {
      expect(writeText).not.toHaveBeenCalled();
      return { command: WINDOWS_COMMAND, download: DOWNLOAD };
    });
    await generateWindowsCommand(user);

    await user.click(screen.getByText('复制命令'));

    await waitFor(() => {
      expect(copyBulkInstall).toHaveBeenCalledWith(9);
      expect(writeText).toHaveBeenCalledWith(WINDOWS_COMMAND);
    });
  });

  it('does not write the clipboard when the copy request fails', async () => {
    const user = userEvent.setup();
    const writeText = vi.spyOn(navigator.clipboard, 'writeText').mockResolvedValue(undefined);
    let rejectCopy: (error: Error) => void = () => undefined;
    copyBulkInstall.mockImplementation(
      () =>
        new Promise((_, reject) => {
          rejectCopy = reject;
        })
    );
    await generateWindowsCommand(user);

    await user.click(screen.getByText('复制命令'));
    await waitFor(() => {
      expect(copyBulkInstall).toHaveBeenCalledWith(9);
    });
    expect(writeText).not.toHaveBeenCalled();

    await act(async () => {
      rejectCopy(new Error('copy failed'));
      await Promise.resolve();
    });
    expect(writeText).not.toHaveBeenCalled();
  });

  it('keeps the bulk command when switching from Linux ARM64 to Windows', async () => {
    const user = userEvent.setup();
    getControllerList.mockResolvedValue([
      { os: 'linux', cpu_architecture: 'arm64' },
      { os: 'windows', cpu_architecture: 'x86_64' }
    ]);
    render(<InstallConfig onNext={vi.fn()} cancel={vi.fn()} />);
    const selectedItem = (label: string) =>
      screen.getByText(label).closest('.ant-segmented-item')?.className || '';

    await user.click(await screen.findByText('Linux'));
    await user.click(await screen.findByText('ARM64'));
    await user.click(await screen.findByText('批量命令'));
    expect(selectedItem('批量命令')).toContain('ant-segmented-item-selected');

    await user.click(screen.getByText('Windows'));

    await waitFor(() => {
      expect(selectedItem('x86_64')).toContain('ant-segmented-item-selected');
    });
    expect(selectedItem('批量命令')).toContain('ant-segmented-item-selected');
  });

  it('hides the bulk command when Windows x86_64 is not available', async () => {
    getControllerList.mockResolvedValue([{ os: 'windows', cpu_architecture: 'arm64' }]);
    render(<InstallConfig onNext={vi.fn()} cancel={vi.fn()} />);

    expect(await screen.findByText('远程安装')).toBeTruthy();
    expect(screen.queryByText('批量命令')).toBeNull();
  });
});
