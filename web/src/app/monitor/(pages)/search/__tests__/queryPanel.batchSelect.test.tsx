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

  it('弹框展示实例名称，不展示存储 ID', async () => {
    const user = userEvent.setup();
    installPodApi([
      {
        instance_id: "('MTVmOTFiYTM5ODZk',)",
        instance_name: '10.10.41.149',
        instance_id_values: ['MTVmOTFiYTM5ODZk'],
      },
      {
        instance_id: "('bk-lite-737-cluster', 'orders-7f9')",
        instance_name: 'orders-7f9',
        instance_id_values: ['bk-lite-737-cluster', 'orders-7f9'],
      },
    ]);
    const { container } = render(<QueryPanel onSearch={vi.fn()} />);
    const dialog = await openBatchDialog(user, container);

    expect(within(dialog).getByText('10.10.41.149')).toBeTruthy();
    expect(within(dialog).getByText('orders-7f9')).toBeTruthy();
    expect(within(dialog).queryByText("('MTVmOTFiYTM5ODZk',)")).toBeNull();
    expect(
      within(dialog).queryByText("('bk-lite-737-cluster', 'orders-7f9')")
    ).toBeNull();
    expect(within(dialog).queryByText('monitor.instance')).toBeNull();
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
    await submitKeyword(user, dialog);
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
    await submitKeyword(user, reopened);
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
    await submitKeyword(user, dialog);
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

function headerCheckbox(dialog: HTMLElement) {
  const box = dialog.querySelector('thead .ant-checkbox-input');
  if (!(box instanceof HTMLInputElement)) {
    throw new Error('missing header checkbox');
  }
  return box;
}

function selectedCount(dialog: HTMLElement) {
  const match = dialog.textContent?.match(
    /common\.checked\s+(\d+)\s+common\.items/
  );
  return match ? Number(match[1]) : 0;
}

async function submitKeyword(
  user: ReturnType<typeof userEvent.setup>,
  dialog: HTMLElement,
) {
  await user.click(keywordInput(dialog));
  await user.keyboard('{Enter}');
}

function keywordInput(dialog: HTMLElement) {
  return within(dialog).getByRole('textbox', {
    name: 'monitor.search.batchSelectKeyword',
  }) as HTMLInputElement;
}

async function openBatchDialog(
  user: ReturnType<typeof userEvent.setup>,
  container: HTMLElement,
  groupIndex = 0
) {
  await chooseObject(user, container, groupIndex);
  await waitFor(() => expect(monitorApi.getInstanceList).toHaveBeenCalled());
  if (groupIndex > 0) {
    await waitFor(() => {
      expect((batchButtons()[groupIndex] as HTMLButtonElement).disabled).toBe(
        false
      );
    });
  }
  await user.click(batchButtons()[groupIndex]);
  return screen.findByRole('dialog');
}

async function selectCurrentPage(user: ReturnType<typeof userEvent.setup>, dialog: HTMLElement) {
  await user.click(headerCheckbox(dialog));
}

const pageHostHits = Array.from({ length: 22 }, (_, index) => ({
  instance_id: `host-${index}`,
  instance_name: `web-${index}`,
  instance_id_values: [`web-${index}`],
}));
const keptHost = {
  instance_id: 'host-kept',
  instance_name: 'db-kept',
  instance_id_values: ['db-kept'],
};

const pagePodHits = Array.from({ length: 22 }, (_, index) => ({
  instance_id: `inst-${index}`,
  instance_name: `pod-${index}`,
  instance_id_values: ['cluster-1', 'checkout-app', `pod-${index}`],
}));
const keptPod = {
  instance_id: 'inst-kept',
  instance_name: 'redis-kept',
  instance_id_values: ['cluster-1', 'other-app', 'redis-kept'],
};

describe('批量选择全选搜索结果', () => {
  it('无关键词时表头只选当前页，没有全选入口', async () => {
    const user = userEvent.setup();
    const instances = Array.from({ length: 21 }, (_, index) => ({
      instance_id: `host-${index}`,
      instance_name: `name-${index}`,
      instance_id_values: [`name-${index}`],
    }));
    installPodApi(instances);
    const { container } = render(<QueryPanel onSearch={vi.fn()} />);
    const dialog = await openBatchDialog(user, container);

    expect(
      within(dialog).queryByText('monitor.search.batchSelectAllResults')
    ).toBeNull();
    expect(
      within(dialog).queryByText('monitor.search.batchSelectOverLimit')
    ).toBeNull();
    expect(within(dialog).queryByText(/common\.checked/)).toBeNull();
    expect(within(dialog).getByText('common.total 21 common.items')).toBeTruthy();
    expectChecked(headerCheckbox(dialog), false);
    expect(dialog.querySelectorAll('input[type="checkbox"]:checked')).toHaveLength(0);

    await selectCurrentPage(user, dialog);
    expectChecked(rowCheckbox(dialog, 'name-0'), true);
    expect(selectedCount(dialog)).toBe(20);
    expect(
      within(dialog).queryByRole('button', {
        name: 'monitor.search.batchSelectAllResults',
      })
    ).toBeNull();
    expect(within(dialog).queryByRole('alert')).toBeNull();

    await user.click(within(dialog).getByTitle('2'));
    expectChecked(rowCheckbox(dialog, 'name-20'), false);
    expect(keywordInput(dialog).value).toBe('');
  });

  it.each([
    {
      shape: '主机',
      instances: [keptHost, ...pageHostHits],
      keyword: 'web',
      keptLabel: 'db-kept',
      firstHit: 'web-0',
      laterHit: 'web-20',
    },
    {
      shape: 'Pod',
      instances: [keptPod, ...pagePodHits],
      keyword: 'checkout-app',
      keptLabel: 'redis-kept',
      firstHit: 'pod-0',
      laterHit: 'pod-20',
    },
  ])(
    '$shape：选满本页后可全选命中，取消只去掉命中',
    async ({ instances, keyword, keptLabel, firstHit, laterHit }) => {
      const user = userEvent.setup();
      installPodApi(instances);
      const { container } = render(<QueryPanel onSearch={vi.fn()} />);

      await chooseObject(user, container);
      await waitFor(() => expect(monitorApi.getInstanceList).toHaveBeenCalled());
      await user.click(instanceSearchInput(container));
      await user.click(await screen.findByText(keptLabel));
      await user.keyboard('{Escape}');
      await user.click(batchButtons()[0]);
      const dialog = await screen.findByRole('dialog');
      expectChecked(rowCheckbox(dialog, keptLabel), true);

      const keywordBox = keywordInput(dialog);
      await user.type(keywordBox, keyword);
      await submitKeyword(user, dialog);
      expect(within(dialog).queryByText(keptLabel)).toBeNull();
      await selectCurrentPage(user, dialog);
      expect(
        within(dialog).getByRole('button', {
          name: 'monitor.search.batchSelectAllResults',
        })
      ).toBeTruthy();
      expect(
        within(dialog).getByText('monitor.search.batchSelectPageSelected')
      ).toBeTruthy();

      await user.click(
        within(dialog).getByRole('button', {
          name: 'monitor.search.batchSelectAllResults',
        })
      );
      expect(keywordBox.value).toBe(keyword);
      expect(selectedCount(dialog)).toBe(23);
      expect(
        within(dialog).getByText('monitor.search.batchSelectAllResultsSelected')
      ).toBeTruthy();
      await user.click(within(dialog).getByTitle('2'));
      expectChecked(rowCheckbox(dialog, laterHit), true);
      expect(keywordBox.value).toBe(keyword);

      await user.click(
        within(dialog).getByRole('button', {
          name: 'monitor.search.batchSelectClearResults',
        })
      );
      expect(keywordBox.value).toBe(keyword);
      expect(selectedCount(dialog)).toBe(1);
      expectChecked(rowCheckbox(dialog, laterHit), false);
      await user.clear(keywordBox);
      await submitKeyword(user, dialog);
      expectChecked(rowCheckbox(dialog, keptLabel), true);
      expectChecked(rowCheckbox(dialog, firstHit), false);
    }
  );

  it('并入后超过 2000 时只说明原因，不提供全选', async () => {
    const user = userEvent.setup();
    const instances = Array.from({ length: 2001 }, (_, index) => ({
      instance_id: `inst-${index}`,
      instance_name: `batch-${index}`,
      instance_id_values: [`batch-${index}`],
    }));
    installPodApi(instances);
    const { container } = render(<QueryPanel onSearch={vi.fn()} />);
    const dialog = await openBatchDialog(user, container);
    const keywordBox = keywordInput(dialog);
    await user.type(keywordBox, 'batch');
    await submitKeyword(user, dialog);
    await selectCurrentPage(user, dialog);

    expect(
      within(dialog).getByText('monitor.search.batchSelectOverLimit')
    ).toBeTruthy();
    expect(
      within(dialog).queryByRole('button', {
        name: 'monitor.search.batchSelectAllResults',
      })
    ).toBeNull();
    expect(selectedCount(dialog)).toBe(20);
    expect(keywordBox.value).toBe('batch');
    await user.click(within(dialog).getByTitle('2'));
    expectChecked(rowCheckbox(dialog, 'batch-20'), false);
    expect(keywordBox.value).toBe('batch');
  });

  it('确定只替换当前组，底部取消不写回', async () => {
    const user = userEvent.setup();
    installPodApi([keptPod, ...pagePodHits]);
    const { container } = render(<QueryPanel onSearch={vi.fn()} />);

    await chooseObject(user, container);
    await waitFor(() => expect(monitorApi.getInstanceList).toHaveBeenCalled());
    await user.click(instanceSearchInput(container));
    await user.click(await screen.findByText('redis-kept'));
    await user.keyboard('{Escape}');
    await user.click(screen.getByRole('button', { name: /monitor\.search\.addQuery/ }));

    await chooseObject(user, container, 1);
    await waitFor(() => {
      expect((batchButtons()[1] as HTMLButtonElement).disabled).toBe(false);
    });

    await user.click(batchButtons()[0]);
    const cancelled = await screen.findByRole('dialog');
    await user.type(keywordInput(cancelled), 'checkout-app');
    await submitKeyword(user, cancelled);
    await selectCurrentPage(user, cancelled);
    await user.click(
      within(cancelled).getByRole('button', {
        name: 'monitor.search.batchSelectAllResults',
      })
    );
    await user.click(
      within(cancelled).getByRole('button', { name: 'common.cancel' })
    );
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());

    await user.click(batchButtons()[0]);
    const reopened = await screen.findByRole('dialog');
    expectChecked(rowCheckbox(reopened, 'redis-kept'), true);
    expectChecked(rowCheckbox(reopened, 'pod-0'), false);
    await user.type(keywordInput(reopened), 'checkout-app');
    await submitKeyword(user, reopened);
    await selectCurrentPage(user, reopened);
    await user.click(
      within(reopened).getByRole('button', {
        name: 'monitor.search.batchSelectAllResults',
      })
    );
    await user.click(
      within(reopened).getByRole('button', { name: 'common.confirm' })
    );
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());

    await user.click(batchButtons()[0]);
    const confirmed = await screen.findByRole('dialog');
    expectChecked(rowCheckbox(confirmed, 'redis-kept'), true);
    await user.type(keywordInput(confirmed), 'checkout-app');
    await submitKeyword(user, confirmed);
    await user.click(within(confirmed).getByTitle('2'));
    expectChecked(rowCheckbox(confirmed, 'pod-20'), true);
    await user.click(
      within(confirmed).getByRole('button', { name: 'common.cancel' })
    );
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());

    await user.click(batchButtons()[1]);
    const secondGroup = await screen.findByRole('dialog');
    expectChecked(rowCheckbox(secondGroup, 'redis-kept'), false);
    expectChecked(rowCheckbox(secondGroup, 'pod-0'), false);
  }, 15000);

  it('已选 25 个实例时条件值最多请求前 20 个', async () => {
    const user = userEvent.setup();
    const instances = Array.from({ length: 25 }, (_, index) => ({
      instance_id: `inst-${index}`,
      instance_name: `pod-${index}`,
      instance_id_values: ['shared-app', `pod-${index}`],
    }));
    installPodApi(instances);
    monitorApi.getMetricsGroup.mockResolvedValue({
      count: 1,
      items: [{ id: 7, name: 'basic', display_name: 'Basic' }],
    });
    monitorApi.getMonitorMetrics.mockResolvedValue({
      count: 1,
      items: [
        {
          id: 501,
          metric_group: 7,
          name: 'cpu_usage',
          display_name: 'CPU',
          dimensions: ['mode'],
          unit: '%',
        },
      ],
    });
    viewApi.getMetricsInstanceQuery.mockResolvedValue({ data: { result: [] } });
    const { container } = render(<QueryPanel onSearch={vi.fn()} />);
    const dialog = await openBatchDialog(user, container);
    await user.type(keywordInput(dialog), 'shared-app');
    await submitKeyword(user, dialog);
    await selectCurrentPage(user, dialog);
    await user.click(
      within(dialog).getByRole('button', {
        name: 'monitor.search.batchSelectAllResults',
      })
    );
    await user.click(within(dialog).getByRole('button', { name: 'common.confirm' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());

    const metricSelect = selectsByLabel(container, 'monitor.metric')[0];
    await user.click(metricSelect.querySelector('.ant-select-selector') as HTMLElement);
    await user.click(await screen.findByText('CPU'));
    const addCondition = screen.getByRole('button', {
      name: 'monitor.addCondition',
    }) as HTMLButtonElement;
    await waitFor(() => expect(addCondition.disabled).toBe(false));
    await user.click(addCondition);
    const labelSelect = screen
      .getByText('monitor.label')
      .closest('.ant-select');
    if (!labelSelect) throw new Error('missing label select');
    await user.click(labelSelect.querySelector('.ant-select-selector') as HTMLElement);
    await user.click(await screen.findByText('mode'));

    await waitFor(() => {
      expect(viewApi.getMetricsInstanceQuery).toHaveBeenCalledTimes(20);
    });
    const requested = viewApi.getMetricsInstanceQuery.mock.calls.map(
      (call) => call[0].instance_id
    );
    expect([...requested].sort()).toEqual(
      instances
        .slice(0, 20)
        .map((item) => item.instance_id)
        .sort()
    );
    expect(requested).not.toContain('inst-20');
  });
});
