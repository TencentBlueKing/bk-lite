import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';

import { InstanceOptionLines, InstanceSelector } from '../instance-selector';
import { LinkedHostSegment } from '../linked-host-segment';
import type { LinkedHostCandidate } from '../../linked-host';

const getMonitorObject = vi.fn();
const getInstanceList = vi.fn();
const i18n = vi.hoisted(() => ({ locale: 'zh' as 'zh' | 'en' }));

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({
    t: (id: string, fallback?: string) => {
      if (id === 'monitor.dashboards.text.hostIdentityName') {
        return i18n.locale === 'en' ? 'Hostname: ' : '主机名：';
      }
      if (id === 'monitor.dashboards.text.hostIdentityIp') {
        return i18n.locale === 'en' ? 'IP: ' : 'IP：';
      }
      return fallback ?? id;
    }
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
  i18n.locale = 'zh';
  getMonitorObject.mockReset();
  getInstanceList.mockReset();
});

const hoverTip = async (node: Element) => {
  await userEvent.hover(node);
  return waitFor(() => {
    const tip = document.querySelector('[data-host-identity-tip]');
    expect(tip).toBeTruthy();
    return tip as HTMLElement;
  });
};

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
  it('shows the hostname as a link and labels hostname and IP in the tip', async () => {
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
    expect(link?.getAttribute('title')).toBeNull();
    const tip = await hoverTip(view.container.querySelector('[data-linked-host="linked"]') as Element);
    expect(tip.querySelector('[data-host-identity-field="hostname"]')?.textContent).toBe('主机名：k8s-node-10.10.26.213');
    expect(tip.querySelector('[data-host-identity-field="ip"]')?.textContent).toBe('IP：10.10.26.213');
    expect(view.getByText('所属主机')).toBeTruthy();
  });

  it('says 无所属主机 and is not a link when there is no hostname', async () => {
    const view = render(
      <LinkedHostSegment
        host={host('10.10.26.213')}
        href="/monitor/view/dashboard/host?instance_id=host-1"
        pending={false}
        address="10.10.26.213"
      />
    );
    expect(view.container.querySelector('a')).toBeNull();
    const slot = view.container.querySelector('[data-linked-host="unlinked"]');
    expect(slot?.textContent).toBe('无所属主机');
    expect(slot?.getAttribute('title')).toBeNull();
    expect(slot?.getAttribute('data-linked-host-tip')).toBe('none');
    await userEvent.hover(slot as Element);
    expect(document.querySelector('[data-host-identity-tip]')).toBeNull();
    expect(slot?.textContent).not.toContain('10.10.26.213');
    expect(view.container.textContent).not.toContain('IP：');
  });

  it('keeps an unlinked slot without hovering the instance address', async () => {
    const view = render(
      <LinkedHostSegment host={null} href="" pending={false} address="192.0.2.8" />
    );
    const slot = view.container.querySelector('[data-linked-host="unlinked"]');
    expect(slot?.textContent).toBe('无所属主机');
    expect(view.container.querySelector('a')).toBeNull();
    expect(slot?.getAttribute('title')).toBeNull();
    expect(slot?.getAttribute('data-linked-host-tip')).toBe('none');
    await userEvent.hover(slot as Element);
    expect(document.querySelector('[data-host-identity-tip]')).toBeNull();
    expect(view.container.textContent).not.toContain('192.0.2.8');
    expect(view.container.textContent).not.toContain('IP：');
  });

  it('uses the english hostname and IP labels', async () => {
    i18n.locale = 'en';
    const view = render(
      <LinkedHostSegment
        host={host('web-01')}
        href="/monitor/view/dashboard/host?instance_id=host-1"
        pending={false}
        address="10.10.26.213"
      />
    );
    const tip = await hoverTip(view.container.querySelector('[data-linked-host="linked"]') as Element);
    expect(tip.querySelector('[data-host-identity-field="hostname"]')?.textContent).toBe('Hostname: web-01');
    expect(tip.querySelector('[data-host-identity-field="ip"]')?.textContent).toBe('IP: 10.10.26.213');
  });
});

describe('instance option lines', () => {
  it('puts the instance name on the first line and the hostname on the second', async () => {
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
    expect(second?.getAttribute('title')).toBeNull();
    const option = view.container.querySelector('[data-instance-option]') as Element;
    expect(option.getAttribute('data-instance-tip-anchor')).toBe('row');
    const tip = await hoverTip(option);
    expect(tip.getAttribute('data-host-tip-placement')).toBe('right');
    expect(tip.getAttribute('data-host-tip-adjust')).toBe('flip-x');
    expect(tip.closest('.ant-tooltip')?.className).toContain('ant-tooltip-placement-right');
    expect(tip.closest('.ant-select-dropdown')).toBeNull();
    expect(tip.closest('[data-instance-option]')).toBeNull();
    expect(tip.querySelector('[data-host-identity-field="hostname"]')?.textContent).toBe('主机名：k8s-node-10.10.26.213');
    expect(tip.querySelector('[data-host-identity-field="ip"]')?.textContent).toBe('IP：10.10.26.213');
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

  it('omits the second line when there is no hostname', async () => {
    const view = render(
      <InstanceOptionLines label="lonely" hostName="" address="192.0.2.9" />
    );
    expect(view.container.querySelector('[data-instance-host]')).toBeNull();
    expect(view.container.querySelector('[data-instance-option]')?.getAttribute('title')).toBeNull();
    expect(view.container.textContent).not.toContain('192.0.2.9');
    const tip = await hoverTip(view.container.querySelector('[data-instance-option]') as Element);
    expect(tip.getAttribute('data-host-tip-placement')).toBe('right');
    expect(tip.querySelector('[data-host-identity-field="hostname"]')).toBeNull();
    expect(tip.querySelector('[data-host-identity-field="ip"]')?.textContent).toBe('IP：192.0.2.9');
    expect(tip.textContent).not.toContain('主机名');
    expect(tip.textContent).not.toContain('Host:');
  });

  it('does not open a tip or an empty row when both fields are blank', async () => {
    const view = render(
      <InstanceOptionLines label="plain" hostName="" address="" />
    );
    await userEvent.hover(view.container.querySelector('[data-instance-option]') as Element);
    expect(document.querySelector('[data-host-identity-tip]')).toBeNull();
    expect(view.container.textContent).not.toContain('主机名');
    expect(view.container.textContent).not.toContain('IP：');
    expect(view.container.textContent).not.toContain('Hostname:');
    expect(view.container.textContent).not.toContain('Host:');
  });

  it('uses english labels on the dropdown tip', async () => {
    i18n.locale = 'en';
    const view = render(
      <InstanceOptionLines label="nginx" hostName="web-01" address="10.0.0.8" />
    );
    const tip = await hoverTip(view.container.querySelector('[data-instance-option]') as Element);
    expect(tip.getAttribute('data-host-tip-placement')).toBe('right');
    expect(tip.querySelector('[data-host-identity-field="hostname"]')?.textContent).toBe('Hostname: web-01');
    expect(tip.querySelector('[data-host-identity-field="ip"]')?.textContent).toBe('IP: 10.0.0.8');
    expect(tip.textContent).not.toContain('Host:');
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
    expect(named?.getAttribute('title')).toBeNull();
    const namedOption = named?.closest('[data-instance-option]') as Element;
    expect(namedOption.getAttribute('data-instance-tip-anchor')).toBe('row');
    expect(document.querySelector('.instance-option-tip-dropdown')).toBeTruthy();
    const tip = await hoverTip(namedOption);
    expect(tip.getAttribute('data-host-tip-placement')).toBe('right');
    expect(tip.getAttribute('data-host-tip-adjust')).toBe('flip-x');
    expect(tip.closest('.ant-select-dropdown')).toBeNull();
    expect(tip.querySelector('[data-host-identity-field="hostname"]')?.textContent).toContain('主机名：');
    expect(screen.getAllByText('k8s-nginx-v1-25-stub').length).toBeGreaterThan(0);
    expect(screen.getAllByText('bare-host-instance').length).toBeGreaterThan(0);
    expect(screen.getAllByText('unlinked-instance').length).toBeGreaterThan(0);
    const hosts = [...document.querySelectorAll('[data-instance-host]')].map((node) => node.textContent);
    expect(hosts).toEqual(['k8s-node-10.10.26.213']);
    expect(hosts.join('')).not.toContain('10.1.1.1');
    expect(hosts.join('')).not.toContain('192.0.2.9');
  });
});
