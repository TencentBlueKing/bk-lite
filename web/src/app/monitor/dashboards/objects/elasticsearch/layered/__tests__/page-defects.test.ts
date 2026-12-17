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
