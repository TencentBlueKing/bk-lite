import React from 'react';
import { cleanup, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { invalidateMonitorPluginCache } from '@/app/monitor/utils/monitorPluginCache';

import QueryPanel from '../queryPanel';

const monitorApi = {
  getMonitorObject: vi.fn(),
  getMonitorPlugin: vi.fn(),
  getMonitorMetrics: vi.fn(),
  getMetricsGroup: vi.fn(),
  getInstanceList: vi.fn(),
};
const viewApi = { getMetricsInstanceQuery: vi.fn() };

vi.mock('next/navigation', () => ({
  useSearchParams: () => new URLSearchParams(),
}));
vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({ t: (id: string) => id }),
}));
vi.mock('@/utils/request', () => ({ default: () => ({ isLoading: false }) }));
vi.mock('@/app/monitor/hooks', () => ({ useConditionList: () => [] }));
vi.mock('@/app/monitor/api', () => ({ default: () => monitorApi }));
vi.mock('@/app/monitor/api/view', () => ({ default: () => viewApi }));
vi.mock('../savedQueryDrawer', () => {
  const SavedQueryDrawerMock = React.forwardRef(() => null);
  SavedQueryDrawerMock.displayName = 'SavedQueryDrawerMock';
  return { default: SavedQueryDrawerMock };
});
vi.mock('../saveQueryModal', () => {
  const SaveQueryModalMock = React.forwardRef(() => null);
  SaveQueryModalMock.displayName = 'SaveQueryModalMock';
  return { default: SaveQueryModalMock };
});

const checkoutPods = [
  {
    instance_id: "('cluster-1', 'checkout-app', 'coredns-aaa')",
    instance_name: "('cluster-1', 'checkout-app', 'coredns-aaa')",
    instance_id_values: ['cluster-1', 'checkout-app', 'coredns-aaa'],
  },
  {
    instance_id: "('cluster-1', 'checkout-app', 'coredns-bbb')",
    instance_name: "('cluster-1', 'checkout-app', 'coredns-bbb')",
    instance_id_values: ['cluster-1', 'checkout-app', 'coredns-bbb'],
  },
];

const segmentPods = [
  {
    instance_id: 'inst-9001',
    instance_name: 'coredns-7db6d8ff4-abcde',
    instance_id_values: ['cluster-1', 'checkout-app', 'coredns-7db6d8ff4-abcde'],
  },
  {
    instance_id: 'inst-9002',
    instance_name: 'nginx-7db6d8ff4-zzzzz',
    instance_id_values: ['cluster-1', 'payments-app', 'nginx-7db6d8ff4-zzzzz'],
  },
];

const podObject = {
  id: 8,
  name: 'Pod',
  display_name: 'Pod',
  description: '',
  type: 'k8s',
};

function installPodApi(instances: unknown[], plugins = [
  { id: 90, name: 'K8S', display_name: 'K8S' },
]) {
  monitorApi.getMonitorObject.mockResolvedValue([podObject]);
  monitorApi.getMonitorPlugin.mockResolvedValue(plugins);
  monitorApi.getInstanceList.mockResolvedValue({ results: instances });
}

function selectsByLabel(container: HTMLElement, labelText: string) {
  return Array.from(container.querySelectorAll('label'))
    .filter((label) => label.textContent === labelText)
    .map((label) => label.parentElement?.querySelector('.ant-select'))
    .filter((node): node is HTMLElement => node instanceof HTMLElement);
}

async function chooseObject(
  user: ReturnType<typeof userEvent.setup>,
  container: HTMLElement,
  groupIndex = 0
) {
  await waitFor(() => expect(monitorApi.getMonitorObject).toHaveBeenCalled());
  const select = selectsByLabel(container, 'monitor.monitorObject')[groupIndex];
  if (!select) throw new Error(`missing object select ${groupIndex}`);
  await user.click(select.querySelector('.ant-select-selector') as HTMLElement);
  const dropdowns = document.querySelectorAll(
    '.ant-select-dropdown:not(.ant-select-dropdown-hidden)'
  );
  const dropdown = dropdowns[dropdowns.length - 1];
  const optionRoot = (dropdown ?? document.body) as HTMLElement;
  await user.click(await within(optionRoot).findByText('Pod'));
}

function instanceSearchInput(container: HTMLElement, groupIndex = 0) {
  const select = selectsByLabel(container, 'monitor.source')[groupIndex];
  const input = select?.querySelector('input');
  if (!input) throw new Error('missing instance search input');
  return input;
}

function batchButtons() {
  return screen.getAllByRole('button', { name: 'monitor.search.batchSelect' });
}

function rowCheckbox(dialog: HTMLElement, label: string) {
  const row = within(dialog).getByText(label).closest('tr');
  if (!row) throw new Error(`missing row ${label}`);
  return within(row as HTMLElement).getByRole('checkbox') as HTMLInputElement;
}

function expectChecked(box: HTMLInputElement, checked: boolean) {
  expect(box.checked).toBe(checked);
}

beforeEach(() => {
  window.matchMedia = vi.fn().mockReturnValue({
    matches: false,
    addListener: vi.fn(),
    removeListener: vi.fn(),
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  });
  monitorApi.getMonitorObject.mockResolvedValue([podObject]);
  monitorApi.getMonitorPlugin.mockResolvedValue([
    { id: 90, name: 'K8S', display_name: 'K8S' },
    { id: 91, name: 'remote', display_name: '远程采集' },
  ]);
  monitorApi.getMonitorMetrics.mockResolvedValue({ count: 0, items: [] });
  monitorApi.getMetricsGroup.mockResolvedValue({ count: 0, items: [] });
  monitorApi.getInstanceList.mockResolvedValue({ results: [] });
  viewApi.getMetricsInstanceQuery.mockResolvedValue([]);
});

afterEach(() => {
  cleanup();
  invalidateMonitorPluginCache();
  vi.clearAllMocks();
});

describe('搜索页资产批量选择', () => {
  it('未选对象或插件时批量选择不可用', async () => {
    const user = userEvent.setup();
    const { container } = render(<QueryPanel onSearch={vi.fn()} />);

    expect((batchButtons()[0] as HTMLButtonElement).disabled).toBe(true);
    await chooseObject(user, container);
    await waitFor(() => expect(monitorApi.getMonitorPlugin).toHaveBeenCalled());
    expect((batchButtons()[0] as HTMLButtonElement).disabled).toBe(true);

    const pluginSelect = container.querySelectorAll('.ant-select-selector')[1];
    await user.click(pluginSelect);
    await user.click(await screen.findByText('K8S'));
    await waitFor(() => {
      expect((batchButtons()[0] as HTMLButtonElement).disabled).toBe(false);
    });
  });

  it('资产下拉选中后仍保留筛选词', async () => {
    const user = userEvent.setup();
    installPodApi(checkoutPods);
    const { container } = render(<QueryPanel onSearch={vi.fn()} />);

    await chooseObject(user, container);
    await waitFor(() => expect(monitorApi.getInstanceList).toHaveBeenCalled());
    const searchInput = instanceSearchInput(container);
    await user.click(searchInput);
    await user.type(searchInput, 'checkout-app');
    await user.click(await screen.findByText('coredns-aaa'));

    expect((instanceSearchInput(container) as HTMLInputElement).value).toBe(
      'checkout-app'
    );
    expect(screen.getByText('coredns-bbb')).toBeTruthy();
  });

  it('打开弹框带入已选，确认替换该组资产，取消不改', async () => {
    const user = userEvent.setup();
    installPodApi(segmentPods);
    const { container } = render(<QueryPanel onSearch={vi.fn()} />);

    await chooseObject(user, container);
    await waitFor(() => expect(monitorApi.getInstanceList).toHaveBeenCalled());
    await user.click(instanceSearchInput(container));
    await user.click(await screen.findByText('coredns-7db6d8ff4-abcde'));
    await user.click(batchButtons()[0]);

    const dialog = await screen.findByRole('dialog');
    expectChecked(rowCheckbox(dialog, 'coredns-7db6d8ff4-abcde'), true);
    expectChecked(rowCheckbox(dialog, 'nginx-7db6d8ff4-zzzzz'), false);

    const keyword = within(dialog).getByRole('textbox', {
      name: 'monitor.search.batchSelectKeyword',
    }) as HTMLInputElement;
    await user.type(keyword, 'payments-app');
    expect(within(dialog).queryByText('coredns-7db6d8ff4-abcde')).toBeNull();
    await user.click(rowCheckbox(dialog, 'nginx-7db6d8ff4-zzzzz'));
    expect(keyword.value).toBe('payments-app');
    await user.click(within(dialog).getByRole('button', { name: 'common.cancel' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());

    await user.click(batchButtons()[0]);
    const reopened = await screen.findByRole('dialog');
    expectChecked(rowCheckbox(reopened, 'coredns-7db6d8ff4-abcde'), true);
    expectChecked(rowCheckbox(reopened, 'nginx-7db6d8ff4-zzzzz'), false);
    const reopenedKeyword = within(reopened).getByRole('textbox', {
      name: 'monitor.search.batchSelectKeyword',
    }) as HTMLInputElement;
    await user.type(reopenedKeyword, 'payments-app');
    await user.click(rowCheckbox(reopened, 'nginx-7db6d8ff4-zzzzz'));
    expect(reopenedKeyword.value).toBe('payments-app');
    await user.click(within(reopened).getByRole('button', { name: 'common.confirm' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());

    await user.click(batchButtons()[0]);
    const confirmed = await screen.findByRole('dialog');
    expectChecked(rowCheckbox(confirmed, 'coredns-7db6d8ff4-abcde'), true);
    expectChecked(rowCheckbox(confirmed, 'nginx-7db6d8ff4-zzzzz'), true);
  });

  it('弹框翻页不清除筛选词', async () => {
    const user = userEvent.setup();
    const instances = Array.from({ length: 21 }, (_, index) => ({
      instance_id: `inst-${index}`,
      instance_name: `pod-${index}`,
      instance_id_values: ['shared-app', `pod-${index}`],
    }));
    installPodApi(instances);
    const { container } = render(<QueryPanel onSearch={vi.fn()} />);

    await chooseObject(user, container);
    await waitFor(() => expect(monitorApi.getInstanceList).toHaveBeenCalled());
    await user.click(batchButtons()[0]);
    const dialog = await screen.findByRole('dialog');
    const keyword = within(dialog).getByRole('textbox', {
      name: 'monitor.search.batchSelectKeyword',
    }) as HTMLInputElement;
    await user.type(keyword, 'shared-app');
    await user.click(rowCheckbox(dialog, 'pod-0'));
    expect(keyword.value).toBe('shared-app');
    await user.click(rowCheckbox(dialog, 'pod-0'));
    expect(keyword.value).toBe('shared-app');
    await user.click(within(dialog).getByTitle('2'));
    expect(keyword.value).toBe('shared-app');
    expect(within(dialog).getByText('pod-20')).toBeTruthy();
  });

  it('每个查询组各自写回勾选结果', async () => {
    const user = userEvent.setup();
    installPodApi(segmentPods);
    const { container } = render(<QueryPanel onSearch={vi.fn()} />);

    await chooseObject(user, container);
    await waitFor(() => expect(monitorApi.getInstanceList).toHaveBeenCalled());
    await user.click(instanceSearchInput(container));
    await user.click(await screen.findByText('coredns-7db6d8ff4-abcde'));
    await user.keyboard('{Escape}');
    await user.click(screen.getByRole('button', { name: /monitor\.search\.addQuery/ }));
    expect((batchButtons()[1] as HTMLButtonElement).disabled).toBe(true);

    await chooseObject(user, container, 1);
    await waitFor(() => {
      expect((batchButtons()[1] as HTMLButtonElement).disabled).toBe(false);
    });
    await user.click(batchButtons()[1]);
    const dialog = await screen.findByRole('dialog');
    expectChecked(rowCheckbox(dialog, 'coredns-7db6d8ff4-abcde'), false);
    await user.click(rowCheckbox(dialog, 'nginx-7db6d8ff4-zzzzz'));
    await user.click(within(dialog).getByRole('button', { name: 'common.confirm' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());

    await user.click(batchButtons()[0]);
    const firstGroup = await screen.findByRole('dialog');
    expectChecked(rowCheckbox(firstGroup, 'coredns-7db6d8ff4-abcde'), true);
    expectChecked(rowCheckbox(firstGroup, 'nginx-7db6d8ff4-zzzzz'), false);
    await user.click(within(firstGroup).getByRole('button', { name: 'common.cancel' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());

    await user.click(batchButtons()[1]);
    const secondGroup = await screen.findByRole('dialog');
    expectChecked(rowCheckbox(secondGroup, 'nginx-7db6d8ff4-zzzzz'), true);
    expectChecked(rowCheckbox(secondGroup, 'coredns-7db6d8ff4-abcde'), false);
  });
});
