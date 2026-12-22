import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';
import { assembleElasticsearch, readingParts, type EsBag } from '../assemble';
import { buildEsLineOption, formatEsAxisReading } from '../line-option';

const NOW = 1_765_900_000;

const instant = (labels: Record<string, string>, sample: number) => ({
  labels,
  evalTime: NOW,
  sample
});

const bagOf = (partial: Partial<EsBag>): EsBag => ({
  pending: false,
  hasInstance: true,
  nowSeconds: NOW,
  freshSeconds: 180,
  instant: {},
  range: {},
  alertCount: 0,
  alertPending: false,
  ...partial
});

describe('Elasticsearch 专业盘页面缺陷', () => {
  it('集群分片计数没有 node_name 时仍读出未分配和活跃主分片', () => {
    const labels = { name: 'es-cluster' };
    const view = assembleElasticsearch(bagOf({
      instant: {
        'val:health': { kind: 'ok', series: [instant(labels, 1)] },
        'src:health': { kind: 'ok', series: [instant(labels, NOW)] },
        'cap:health': { kind: 'ok', series: [instant(labels, NOW)] },
        'val:unassigned': { kind: 'ok', series: [instant(labels, 0)] },
        'src:unassigned': { kind: 'ok', series: [instant(labels, NOW)] },
        'cap:unassigned': { kind: 'ok', series: [instant(labels, NOW)] },
        'val:primary': { kind: 'ok', series: [instant(labels, 1)] },
        'src:primary': { kind: 'ok', series: [instant(labels, NOW)] },
        'cap:primary': { kind: 'ok', series: [instant(labels, NOW)] }
      },
      range: {
        unassignedTrend: {
          kind: 'ok',
          series: [{ labels, points: [{ time: NOW - 60, value: 0 }, { time: NOW, value: 0 }] }]
        }
      }
    }));
    const unassigned = view.kpis.find((card) => card.id === 'unassigned');
    const primary = view.kpis.find((card) => card.id === 'primary');
    expect(unassigned?.value).toBe('0');
    expect(primary?.value).toBe('1');
    const shards = view.focuses.find((card) => card.id === 'shards');
    expect(shards?.readings[0]?.text).toContain('未分配 0');
    expect(shards?.readings[0]?.text).toContain('活跃主分片 1');
  });

  it('过期的集群分片计数仍显示 --，不用 0 顶替', () => {
    const labels = { name: 'es-cluster' };
    const old = NOW - 3600;
    const view = assembleElasticsearch(bagOf({
      instant: {
        'val:unassigned': { kind: 'ok', series: [instant(labels, 4)] },
        'src:unassigned': { kind: 'ok', series: [instant(labels, old)] },
        'cap:unassigned': { kind: 'ok', series: [instant(labels, old)] }
      }
    }));
    expect(view.kpis.find((card) => card.id === 'unassigned')?.value).toBe('--');
  });

  it('大计数缩放后保留单位，纵轴与排行读数一致', () => {
    const parts = readingParts(362510394912, 'counts');
    expect(parts.text).toBe('363');
    expect(parts.unit).toBe('Bil');
    expect(formatEsAxisReading(362510394912, 'counts', 362510394912, true)).toBe('363 Bil');
    expect(formatEsAxisReading(75, 'counts', 75, true)).toBe('75');
  });

  it('字节纵轴按排行的 MiB 显示，写入速率按 KiB/s 显示', () => {
    expect(formatEsAxisReading(50_000_000, 'bytes', 50_000_000, false)).toBe('47.7 MiB');
    expect(formatEsAxisReading(28_600_000, 'bytes', 50_000_000, false)).toBe('27.3 MiB');
    expect(formatEsAxisReading(500_000, 'byteps', 500_000, false)).toMatch(/KiB\/s$/);
  });

  it('熔断柱状图依赖已注册的 BarChart', () => {
    const setup = readFileSync(resolve(__dirname, '../../../../shared/widgets/echarts-setup.ts'), 'utf8');
    expect(setup).toMatch(/BarChart/);
    const option = buildEsLineOption({
      series: [{ name: 'Fielddata', points: [{ time: NOW, value: 12 }] }],
      unit: 'counts',
      curve: 'linear',
      kind: 'bar',
      stacked: true,
      integerAxis: true
    });
    const series = Array.isArray(option.series) ? option.series[0] : option.series;
    expect(series && 'type' in series ? series.type : '').toBe('bar');
  });
});

describe('Elasticsearch 专业盘告警时间范围与折行', () => {
  it('告警数量按顶栏窗口查询，并包含全部状态', async () => {
    const { esOverviewAlertParams, esAlertWindow, ES_ALERT_DRAWER_COPY } = await import('../es-alert');
    const window = esAlertWindow(
      { timeRange: [1_700_000_000_000, 1_700_000_900_000], originValue: null },
      { startMs: 1_700_000_000_000, endMs: 1_700_000_900_000 }
    );
    expect(window).toEqual({ startMs: 1_700_000_000_000, endMs: 1_700_000_900_000 });
    const params = esOverviewAlertParams('es-1', window) as Record<string, unknown>;
    expect(params.monitor_instance_id).toBe('es-1');
    expect(params.status_in).toBeUndefined();
    expect(params.created_at_after || params.created_at_before || params.start_event_time).toBeTruthy();
    expect(ES_ALERT_DRAWER_COPY.footerHint).toBe('所选时间范围内的告警。');
    const layout = readFileSync(resolve(__dirname, '../category-layout.tsx'), 'utf8');
    expect(layout).toContain('esOverviewAlertParams(instanceKey, alertWindow)');
    expect(layout).toContain('timeRange={alertWindow}');
    expect(layout).toContain('allStatuses');
    expect(layout).not.toContain('当前对象尚未恢复的告警。');
  });

  it('请求排队的单位和节点名各自不拆行，节点名留在左栏', () => {
    const board = readFileSync(resolve(__dirname, '../board.tsx'), 'utf8');
    expect(board).toContain('<span className="whitespace-nowrap">{reading.text}</span>');
    expect(board).toContain('data-es-focus-node={reading.node}');
    expect(board).toContain('flex-wrap');
    expect(board).toContain("width: '42%'");
    expect(board).not.toContain('maxWidth: "none"');
  });

  it('纵轴刻度不截断 Bil', () => {
    const option = buildEsLineOption({
      series: [{ name: 'node_name-01', points: [{ time: NOW, value: 362510394912 }] }],
      unit: 'counts',
      curve: 'linear',
      kind: 'line'
    });
    const axis = option.yAxis as { axisLabel?: { overflow?: string } };
    expect(axis.axisLabel?.overflow).toBe('none');
    expect(formatEsAxisReading(362510394912, 'counts', 362510394912, true)).toBe('363 Bil');
  });
});

it('未分配分片和活跃主分片按整数展示', () => {
  const labels = { name: 'es-cluster' };
  const view = assembleElasticsearch(bagOf({
    instant: {
      'val:health': { kind: 'ok', series: [instant(labels, 1)] },
      'src:health': { kind: 'ok', series: [instant(labels, NOW)] },
      'cap:health': { kind: 'ok', series: [instant(labels, NOW)] },
      'val:unassigned': { kind: 'ok', series: [instant(labels, 95.8)] },
      'src:unassigned': { kind: 'ok', series: [instant(labels, NOW)] },
      'cap:unassigned': { kind: 'ok', series: [instant(labels, NOW)] },
      'val:primary': { kind: 'ok', series: [instant(labels, 97.12)] },
      'src:primary': { kind: 'ok', series: [instant(labels, NOW)] },
      'cap:primary': { kind: 'ok', series: [instant(labels, NOW)] }
    },
    range: {
      unassignedTrend: {
        kind: 'ok',
        series: [{ labels, points: [{ time: NOW - 60, value: 95.8 }, { time: NOW, value: 95.8 }] }]
      }
    }
  }));
  expect(view.kpis.find((card) => card.id === 'unassigned')?.value).toBe('96');
  expect(view.kpis.find((card) => card.id === 'primary')?.value).toBe('97');
  const shards = view.focuses.find((card) => card.id === 'shards');
  expect(shards?.readings[0]?.text).toContain('未分配 96');
  expect(shards?.readings[0]?.text).toContain('活跃主分片 97');
  expect(shards?.readings[0]?.text).not.toContain('95.8');
  expect(shards?.readings[0]?.text).not.toContain('97.1');
});

describe('Elasticsearch 专业盘 V2.9 风格统一', () => {
  it('分区标题改用主机 ProSection，KPI 单位跟在数值后', () => {
    const layout = readFileSync(resolve(__dirname, '../category-layout.tsx'), 'utf8');
    const board = readFileSync(resolve(__dirname, '../board.tsx'), 'utf8');
    expect(layout).toContain("import { ProSection } from '../../host/layered/section-title'");
    expect(layout).toContain('<ProSection title="健康概览">');
    expect(layout).not.toContain('<h2 ');
    expect(layout).toContain('<BusiestNodeCard');
    const busiest = board.slice(board.indexOf('export function BusiestNodeCard'), board.indexOf('export function TrendCard'));
    expect(busiest).toContain('{card.unit}');
    expect(busiest).not.toContain('data-es-node-name');
    expect(board).not.toContain('ml-auto shrink-0 text-[12px] text-[var(--color-text-3)]">{card.unit}');
  });

  it('集群健康卡面不再放副文案，JVM 压力单位改到标题括号', () => {
    const labels = { name: 'es-cluster' };
    const node = { node_name: 'node_name-01' };
    const view = assembleElasticsearch(bagOf({
      instant: {
        'val:health': { kind: 'ok', series: [instant(labels, 1)] },
        'src:health': { kind: 'ok', series: [instant(labels, NOW)] },
        'cap:health': { kind: 'ok', series: [instant(labels, NOW)] },
        'val:heap': { kind: 'ok', series: [instant(node, 46.1)] },
        'src:heap': { kind: 'ok', series: [instant(node, NOW)] },
        'cap:heap': { kind: 'ok', series: [instant(node, NOW)] }
      },
      range: {
        heapNodes: {
          kind: 'ok',
          series: [{ labels: node, points: [{ time: NOW - 60, value: 46.1 }, { time: NOW, value: 46.1 }] }]
        }
      }
    }));
    const health = view.kpis.find((card) => card.id === 'health');
    expect(health?.value).toBe('正常');
    expect(health?.note).toBe('');
    const pressure = view.focuses.find((card) => card.id === 'pressure');
    expect(pressure?.primary).toBe('46.1');
    expect(pressure?.primary).not.toContain('%');
    const board = readFileSync(resolve(__dirname, '../board.tsx'), 'utf8');
    expect(board).toContain('data-es-focus-unit="">%</span>');
  });

  it('排行单位跟在每一行数值后面，不放在标题右上角', () => {
    const board = readFileSync(resolve(__dirname, '../board.tsx'), 'utf8');
    const rankTitle = board.slice(board.indexOf('const rankItems'), board.indexOf('export function TrendFrame'));
    expect(rankTitle).toContain('HorizontalBarPanel');
    expect(rankTitle).toContain('card.unit');
    expect(rankTitle).not.toContain('ml-auto');
  });
});


describe('Elasticsearch 复审 must-fix', () => {
  it('诊断签趋势和排行成对，熔断仍是柱状，堆图接上 75 和 85 水位', () => {
    const layout = readFileSync(resolve(__dirname, '../category-layout.tsx'), 'utf8');
    const board = readFileSync(resolve(__dirname, '../board.tsx'), 'utf8');
    const pair = readFileSync(resolve(__dirname, '../node-pair.tsx'), 'utf8');
    expect(layout).toContain('<NodePair');
    expect(layout).toContain('<RankCard');
    expect(board).toContain('kind: card.kind');
    expect(pair).toContain('references: trend.references');
    expect(board).toContain('references: card.references');
  });

  it('重点关注补回节点名和分片计数，最忙节点卡不单独列节点名', () => {
    const board = readFileSync(resolve(__dirname, '../board.tsx'), 'utf8');
    expect(board).toContain('data-es-focus-node={card.node}');
    expect(board).toContain('data-es-focus-node={reading.node}');
    expect(board).toContain('{card.readings.map((reading) => (');
    const busiest = board.slice(board.indexOf('export function BusiestNodeCard'), board.indexOf('export function TrendCard'));
    expect(busiest).not.toContain('data-es-focus-node');
    expect(busiest).not.toContain('data-es-node-name');
  });

  it('共用概览 KPI 默认间距保持 4px', () => {
    const signal = readFileSync(resolve(__dirname, '../../../host/layered/signal-bar.tsx'), 'utf8');
    expect(signal).toContain('item.subtitle ? styles.kpiValueRow : undefined');
    expect(signal).not.toContain("item.subtitle ? `${styles.kpiValueRow} !mt-2` : 'mt-2'");
  });
});


it('趋势卡里的图有明确高度，并和右侧排行拉齐', () => {
  const board = readFileSync(resolve(__dirname, '../board.tsx'), 'utf8');
  const pair = readFileSync(resolve(__dirname, '../node-pair.tsx'), 'utf8');
  const frame = readFileSync(resolve(__dirname, '../../../host/layered/pro-trend-frame.tsx'), 'utf8');
  const trend = board.slice(board.indexOf('export function TrendCard'));
  expect(trend).toContain('fill');
  expect(trend).toContain('absolute inset-0');
  expect(trend).toContain('data-es-trend-plot=""');
  expect(pair).toContain('absolute inset-0');
  expect(pair).toContain('data-es-trend-plot=""');
  expect(pair).toContain('h-full');
  expect(pair).toContain('\n          fill\n');
  expect(frame).toContain("fill ? 'relative mt-1 min-h-[156px] flex-1' : 'relative mt-1'");
});

describe('Elasticsearch 重点关注三处对齐', () => {
  it('请求排队的节点名与 JVM 节点名同一套 16px/650，并单独一行留在左栏', () => {
    const board = readFileSync(resolve(__dirname, '../board.tsx'), 'utf8');
    const blocked = board.slice(board.indexOf("card.id === 'blocked'"), board.indexOf('card.node ?'));
    expect(blocked).toContain('proChromeClass.shortcutMain');
    expect(blocked).toContain('flex-col');
    expect(blocked).toContain('data-es-focus-node={reading.node}');
    expect(blocked).not.toContain('text-[13px] font-semibold leading-5');
    expect(board).toContain("width: '42%'");
  });

  it('重点关注横轴按主机疏开，水位 85 和 75 在图内分开', () => {
    const focus = buildEsLineOption({
      series: [{ name: 'node_name-01', points: [{ time: NOW - 900, value: 45 }, { time: NOW, value: 46 }] }],
      unit: 'percent',
      curve: 'linear',
      kind: 'line',
      valueBounds: { min: 0, max: 100 },
      references: [75, 85],
      focusAxis: true
    });
    const xAxis = focus.xAxis as { splitNumber?: number; axisLabel?: { hideOverlap?: boolean } };
    expect(xAxis.splitNumber).toBe(3);
    expect(xAxis.axisLabel?.hideOverlap).toBe(true);
    const series = (focus.series as Array<{ markLine?: { data?: Array<{ yAxis?: number; label?: { position?: string; formatter?: string } }> } }>)[0];
    const marks = series.markLine?.data ?? [];
    const low = marks.find((item) => item.yAxis === 75);
    const high = marks.find((item) => item.yAxis === 85);
    expect(low?.label?.position).toBe('insideEndBottom');
    expect(high?.label?.position).toBe('insideEndTop');
    expect(low?.label?.formatter).toBe('75');
    expect(high?.label?.formatter).toBe('85');
    const grid = focus.grid as { right?: number };
    expect(grid.right).toBe(28);

    const trend = buildEsLineOption({
      series: [{ name: 'node_name-01', points: [{ time: NOW - 900, value: 45 }, { time: NOW, value: 46 }] }],
      unit: 'percent',
      curve: 'linear',
      kind: 'line',
      valueBounds: { min: 0, max: 100 },
      references: [75, 85]
    });
    const trendX = trend.xAxis as { splitNumber?: number };
    expect(trendX.splitNumber).toBeUndefined();
  });
});
