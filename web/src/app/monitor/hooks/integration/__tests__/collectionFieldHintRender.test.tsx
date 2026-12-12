import React from 'react';
import { cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Form } from 'antd';
import { renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import zh from '@/app/monitor/locales/zh.json';
import { ScriptIntervalField } from '@/app/monitor/(pages)/integration/list/detail/configure/scriptCollectForm';
import { useConfigRenderer } from '../useConfigRenderer';

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: string) => {
      const value = key.split('.').reduce<unknown>((current, segment) => {
        if (!current || typeof current !== 'object') return undefined;
        return (current as Record<string, unknown>)[segment];
      }, zh);
      return typeof value === 'string' ? value : fallback || key;
    }
  })
}));

vi.mock('@/components/code-editor', () => ({ default: () => null }));
vi.mock('@/components/password', () => ({ default: () => null }));
vi.mock('@/context/userInfo', () => ({
  useUserInfoContext: () => ({ groupTree: [] })
}));

afterEach(cleanup);

beforeEach(() => {
  window.matchMedia = vi.fn().mockReturnValue({
    matches: false,
    addListener: vi.fn(),
    removeListener: vi.fn(),
    addEventListener: vi.fn(),
    removeEventListener: vi.fn()
  });
});

const integrations = zh.monitor.integrations;

const hoverGuide = async (name: string) => {
  const user = userEvent.setup();
  await user.hover(screen.getByRole('button', { name }));
};

describe('采集字段提示渲染', () => {
  it('没有说明的采集间隔在问号里展示默认引言和补充句', async () => {
    const { result } = renderHook(() => useConfigRenderer());
    render(
      <Form>
        {result.current.renderFormField({
          name: 'interval',
          label: '间隔',
          type: 'inputNumber'
        })}
      </Form>
    );

    await hoverGuide(integrations.fieldGuideTip);
    expect(
      await screen.findByText(
        `${integrations.intervalEmptyIntro}${integrations.intervalRelationSupplement}`
      )
    ).toBeTruthy();
  });

  it('已有负载说明的采集间隔保留原句，并把补充句接在采集说明后面', () => {
    const { result } = renderHook(() => useConfigRenderer());
    const loadNote = '默认 60 秒；过低会增加数据库压力，过高会延误告警。';
    const description = '监控数据的采集时间间隔（单位：秒）';
    render(
      <Form>
        {result.current.renderFormField({
          name: 'interval',
          label: '间隔',
          type: 'inputNumber',
          guide_short: loadNote,
          description
        })}
      </Form>
    );

    expect(
      screen.getByText(`${description}。${integrations.intervalRelationSupplement}`)
    ).toBeTruthy();
    expect(screen.getByRole('button', { name: integrations.fieldGuideTip })).toBeTruthy();
  });

  it('没有说明的超时字段在问号里提示须小于采集间隔', async () => {
    const { result } = renderHook(() => useConfigRenderer());
    render(
      <Form>
        {result.current.renderFormField({
          name: 'timeout',
          label: '超时时间',
          type: 'inputNumber'
        })}
      </Form>
    );
    await hoverGuide(integrations.fieldGuideTip);
    expect(await screen.findByText(integrations.timeoutShorterThanInterval)).toBeTruthy();
  });

  it('实例表节点列在表头问号里说明它不是被监控对象', async () => {
    const { result } = renderHook(() => useConfigRenderer());
    const column = result.current.renderTableColumn(
      { name: 'node_ids', label: '节点', type: 'select' },
      [],
      () => undefined
    );
    render(<>{column.title}</>);
    expect(screen.getByText('节点')).toBeTruthy();
    await hoverGuide(integrations.fieldGuideTip);
    expect(await screen.findByText(integrations.nodeIdsColumnTip)).toBeTruthy();
  });

  it('脚本采集的问号保留超时原句，并带上采集间隔说明', async () => {
    render(
      <Form>
        <ScriptIntervalField
          intervalField={{
            label: '采集间隔',
            description: '监控数据的采集时间间隔（单位：秒，最低 60 秒）'
          }}
        />
      </Form>
    );

    expect(screen.queryByText(integrations.scriptTimeoutFollowsInterval)).toBeNull();
    await hoverGuide(integrations.fieldGuideTip);
    const tip = await screen.findByRole('tooltip');
    expect(tip.textContent).toContain('监控数据的采集时间间隔（单位：秒，最低 60 秒）');
    expect(tip.textContent).toContain(integrations.intervalRelationSupplement);
    expect(tip.textContent).toContain(integrations.scriptTimeoutFollowsInterval);
  });
});
