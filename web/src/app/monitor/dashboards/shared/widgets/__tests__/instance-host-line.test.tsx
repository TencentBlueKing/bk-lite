import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';

import { InstanceOptionLines, InstanceSelector } from '../instance-selector';
import { LinkedHostSegment } from '../linked-host-segment';
import type { LinkedHostCandidate } from '../../linked-host';

const getMonitorObject = vi.fn();
const getInstanceList = vi.fn();

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({
    t: (_id: string, fallback?: string) => fallback ?? _id
  })
}));

vi.mock('@/app/monitor/api', () => ({
  default: () => ({
    getMonitorObject,
    getInstanceList
  })
}));

beforeAll(() => {
  Object.defineProperty(HTMLElement.prototype, 'offsetHeight', { configurable: true, value: 400 });
  Object.defineProperty(HTMLElement.prototype, 'offsetWidth', { configurable: true, value: 400 });
  Object.defineProperty(HTMLElement.prototype, 'scrollHeight', { configurable: true, value: 400 });
});

afterEach(() => {
  cleanup();
  getMonitorObject.mockReset();
  getInstanceList.mockReset();
});

const host = (name: string): LinkedHostCandidate => ({
  instanceId: 'host-1',
  name,
  nodeId: 'node-a',
  ip: '10.10.26.213',
  instanceIdValues: ['host-1'],
  instanceIdKeys: ['instance_id'],
  monitorObjectId: '9'
});

describe('linked host slot', () => {
  it('shows the hostname as a link and puts the IP on the native title', () => {
    const view = render(
      <LinkedHostSegment
        host={host('k8s-node-10.10.26.213')}
        href="/monitor/view/dashboard/host?instance_id=host-1"
        pending={false}
        address="10.10.26.213"
      />
    );
    const link = view.container.querySelector('a');
    expect(link?.textContent).toBe('k8s-node-10.10.26.213');
    expect(link?.getAttribute('href')).toContain('/monitor/view/dashboard/host');
    expect(link?.getAttribute('title')).toContain('10.10.26.213');
    expect(link?.getAttribute('title')).toContain('k8s-node-10.10.26.213');
    expect(view.container.querySelector('.ant-tooltip, [role="tooltip"]')).toBeNull();
    expect(view.container.textContent).not.toBe('10.10.26.213');
    expect(view.getByText('所属主机')).toBeTruthy();
  });

  it('says 无所属主机 and is not a link when there is no hostname', () => {
    const view = render(
      <LinkedHostSegment
        host={host('10.10.26.213')}
        href="/monitor/view/dashboard/host?instance_id=host-1"
        pending={false}
        address="10.10.26.213"
      />
    );
    expect(view.container.querySelector('a')).toBeNull();
    expect(view.container.querySelector('[data-linked-host="unlinked"]')?.textContent).toBe('无所属主机');
    expect(view.container.querySelector('[data-linked-host="unlinked"]')?.getAttribute('title')).toBe('10.10.26.213');
    expect(view.container.textContent).not.toContain('10.10.26.213');
  });

  it('keeps an unlinked slot and still hovers the instance address', () => {
    const view = render(
      <LinkedHostSegment host={null} href="" pending={false} address="192.0.2.8" />
    );
    const slot = view.container.querySelector('[data-linked-host="unlinked"]');
    expect(slot?.textContent).toBe('无所属主机');
    expect(view.container.querySelector('a')).toBeNull();
    expect(slot?.getAttribute('title')).toBe('192.0.2.8');
  });
});

describe('instance option lines', () => {
  it('puts the instance name on the first line and the hostname on the second', () => {
    const view = render(
      <InstanceOptionLines
        label="k8s-nginx-v1-25-stub"
        hostName="k8s-node-10.10.26.213"
        address="10.10.26.213"
      />
    );
    expect(view.getByText('k8s-nginx-v1-25-stub')).toBeTruthy();
    const second = view.container.querySelector('[data-instance-host]');
    expect(second?.textContent).toBe('k8s-node-10.10.26.213');
    expect(second?.textContent).not.toBe('10.10.26.213');
    expect(second?.textContent).not.toContain(':80');
    expect(second?.getAttribute('title')).toContain('10.10.26.213');
  });

  it('drops a bare IP instead of rendering it as the hostname line', () => {
    const view = render(
      <InstanceOptionLines label="bare" hostName="10.1.1.1" address="10.1.1.1" />
    );
    expect(view.container.querySelector('[data-instance-host]')).toBeNull();
    expect(view.container.querySelector('[data-instance-option]')?.getAttribute('data-instance-lines')).toBe('1');
    expect(view.container.querySelector('[data-instance-option]')?.childElementCount).toBe(1);
    expect(view.container.textContent).not.toContain('10.1.1.1');
  });

  it('omits the second line when there is no hostname', () => {
    const view = render(
      <InstanceOptionLines label="lonely" hostName="" address="192.0.2.9" />
    );
    expect(view.container.querySelector('[data-instance-host]')).toBeNull();
    expect(view.container.querySelector('[data-instance-option]')?.getAttribute('title')).toBe('192.0.2.9');
    expect(view.container.textContent).not.toContain('192.0.2.9');
  });
});

describe('wide instance selector', () => {
  it('resolves the shared host catalog into the dropdown second line', async () => {
    getMonitorObject.mockResolvedValue([
      { id: 9, name: 'host', display_name: '主机', instance_id_keys: ['instance_id'] }
    ]);
    getInstanceList.mockResolvedValue({
      count: 2,
      results: [
        {
          instance_id: 'host-1',
          instance_name: 'k8s-node-10.10.26.213',
          node_id: 'node-a',
          ip: '10.10.26.213'
        },
        {
          instance_id: 'host-2',
          instance_name: '10.1.1.1',
          node_id: 'node-b',
          ip: '10.1.1.1'
        }
      ]
    });
    const view = render(
      <InstanceSelector
        wide
        value="inst-1"
        styles={{}}
        onChange={() => undefined}
        options={[
          {
            label: 'k8s-nginx-v1-25-stub',
            value: 'inst-1',
            nodeId: 'node-a',
            ip: '10.10.26.213',
            port: '80',
            searchTokens: ['k8s-nginx-v1-25-stub', '10.10.26.213']
          },
          {
            label: 'bare-host-instance',
            value: 'inst-2',
            nodeId: 'node-b',
            ip: '10.1.1.1',
            port: '80',
            searchTokens: ['bare-host-instance']
          },
          {
            label: 'unlinked-instance',
            value: 'inst-3',
            ip: '192.0.2.9',
            searchTokens: ['unlinked-instance']
          }
        ]}
      />
    );

    await waitFor(() => {
      expect(getInstanceList).toHaveBeenCalled();
    });
    fireEvent.mouseDown(view.getByRole('combobox'));
    await userEvent.click(view.getByRole('combobox'));
    await waitFor(() => {
      expect(screen.getByText('k8s-node-10.10.26.213')).toBeTruthy();
    });
    const named = document.querySelector('[data-instance-host]');
    expect(named?.textContent).toBe('k8s-node-10.10.26.213');
    expect(document.body.textContent).not.toContain('10.10.26.213:80');
    expect(named?.getAttribute('title')).toContain('10.10.26.213');
    expect(screen.getAllByText('k8s-nginx-v1-25-stub').length).toBeGreaterThan(0);
    expect(screen.getAllByText('bare-host-instance').length).toBeGreaterThan(0);
    expect(screen.getAllByText('unlinked-instance').length).toBeGreaterThan(0);
    const hosts = [...document.querySelectorAll('[data-instance-host]')].map((node) => node.textContent);
    expect(hosts).toEqual(['k8s-node-10.10.26.213']);
    expect(hosts.join('')).not.toContain('10.1.1.1');
    expect(hosts.join('')).not.toContain('192.0.2.9');
  });
});
