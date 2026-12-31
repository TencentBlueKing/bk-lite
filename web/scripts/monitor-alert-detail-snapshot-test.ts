import assert from 'node:assert/strict';

import {
  buildAlertDetailMetricQuery,
  buildAlertPolicyNameUrl,
  buildAlertSnapshotChartModel,
  buildAlertSnapshotChartValues,
  alertConditionTabLabel,
  formatAlertChartHeading,
  formatAlertDetailOverlayValue,
  listAlertSnapshotSeriesRefs,
  markAlertChartTriggers,
  decorateAlertSnapshotChartData,
  resolveAlertConditionChartUnit,
  resolveAlertDetailChartUnit,
  resolveAlertDetailMetric,
  collectAlertOperationMarkers,
  expandAlertChartXAxisDomain
} from '../src/app/monitor/(pages)/event/alert/alertDetailUtils';

const thresholdSnapshots = [
  {
    type: 'pre_alert',
    raw_data: {
      values: [
        [100, '71'],
      ],
    },
  },
  {
    type: 'event',
    raw_data: {
      values: [
        [200, '82'],
        [260, '91'],
      ],
    },
  },
  {
    type: 'event',
    raw_data: {
      values: [
        [260, '91'],
        [320, '95'],
      ],
    },
  },
];

assert.deepEqual(buildAlertSnapshotChartValues(thresholdSnapshots), [
  [100, '71'],
  [200, '82'],
  [260, '91'],
  [320, '95'],
]);
assert.deepEqual(buildAlertSnapshotChartModel(thresholdSnapshots).gapIntervals, []);
assert.deepEqual(buildAlertSnapshotChartModel(thresholdSnapshots).xAxisDomain, [100, 320]);
assert.deepEqual(buildAlertSnapshotChartModel(thresholdSnapshots).noDataTimes, []);
assert.equal(buildAlertSnapshotChartModel(thresholdSnapshots, { alertType: 'alert' }).gapIntervals.length, 0);

const overlaySnapshots = [
  {
    type: 'event',
    raw_data: { values: [[100, '90']] },
    current_value: 120,
    baseline_value: 80,
    compared_value: 50,
    result_unit: 'percent',
  },
];
assert.deepEqual(buildAlertSnapshotChartModel(overlaySnapshots).overlay, {
  currentValue: 120,
  baselineValue: 80,
  comparedValue: 50,
});

const noDataSnapshots = [
  {
    type: 'no_data',
    event_time: '1970-01-01T00:05:00Z',
    raw_data: {},
  },
  {
    type: 'event',
    raw_data: {
      values: [
        [400, '1'],
        [460, '2'],
      ],
    },
  },
];

assert.deepEqual(
  buildAlertSnapshotChartValues(noDataSnapshots),
  [
    [400, '1'],
    [460, '2'],
  ]
);
assert.deepEqual(buildAlertSnapshotChartModel(noDataSnapshots).gapIntervals, []);
assert.deepEqual(
  buildAlertSnapshotChartModel(noDataSnapshots, { alertType: 'no_data' }).gapIntervals,
  [
    { start: 300, end: 400, duration: 100, align: 'exact' },
  ]
);
assert.deepEqual(
  buildAlertSnapshotChartModel(noDataSnapshots, { alertType: 'no_data' }).xAxisDomain,
  [300, 460]
);

const unix = (iso: string) => Date.parse(iso) / 1000;

const firingNoDataSnapshots = [
  {
    type: 'pre_alert',
    snapshot_time: '2026-08-17T03:22:00Z',
    raw_data: {
      values: [
        [unix('2026-08-17T03:22:00Z'), '0.12'],
      ],
    },
  },
  ...Array.from({ length: 15 }, (_, index) => ({
    type: 'no_data',
    snapshot_time: `2026-08-17T03:${String(23 + index).padStart(2, '0')}:00Z`,
    raw_data: {},
  })),
];

const firingNoDataChart = buildAlertSnapshotChartModel(firingNoDataSnapshots, {
  alertType: 'no_data',
});
assert.deepEqual(firingNoDataChart.dataValues, [[unix('2026-08-17T03:22:00Z'), '0.12']]);
assert.equal(firingNoDataChart.gapIntervals.length, 1);
assert.equal(firingNoDataChart.gapIntervals[0].start, unix('2026-08-17T03:22:00Z'));
assert.equal(firingNoDataChart.gapIntervals[0].end, unix('2026-08-17T03:37:00Z'));
assert.equal(firingNoDataChart.gapIntervals[0].align, 'exact');
assert.deepEqual(firingNoDataChart.xAxisDomain, [
  unix('2026-08-17T03:22:00Z'),
  unix('2026-08-17T03:37:00Z'),
]);
assert.equal(firingNoDataChart.noDataTimes.length, 15);

const decoratedFiringNoDataChart = decorateAlertSnapshotChartData(
  [{ time: unix('2026-08-17T03:22:00Z'), value1: 0.12 }],
  firingNoDataChart.gapIntervals,
  firingNoDataChart.xAxisDomain,
  firingNoDataChart.noDataTimes
);
assert.equal(
  decoratedFiringNoDataChart.find((item) => item.time === unix('2026-08-17T03:22:00Z'))?.value1,
  0.12
);
assert.equal(
  decoratedFiringNoDataChart.filter((item) => item.noDataSnapshot).length,
  15
);

const recoveredNoDataSnapshots = [
  {
    type: 'no_data',
    snapshot_time: '2026-08-14T03:02:00Z',
    raw_data: {},
  },
  {
    type: 'no_data',
    snapshot_time: '2026-08-14T03:07:00Z',
    raw_data: {},
  },
  {
    type: 'no_data',
    snapshot_time: '2026-08-14T03:12:00Z',
    raw_data: {},
  },
  {
    type: 'event',
    raw_data: {
      values: [
        [unix('2026-08-14T03:12:00Z'), '4'],
        [unix('2026-08-14T03:15:00Z'), '12'],
      ],
    },
  },
];

const recoveredNoDataChart = buildAlertSnapshotChartModel(recoveredNoDataSnapshots, {
  alertType: 'no_data',
});
assert.deepEqual(recoveredNoDataChart.dataValues, [
  [unix('2026-08-14T03:12:00Z'), '4'],
  [unix('2026-08-14T03:15:00Z'), '12'],
]);
assert.deepEqual(recoveredNoDataChart.gapIntervals, [
  {
    start: unix('2026-08-14T03:02:00Z'),
    end: unix('2026-08-14T03:12:00Z'),
    duration: 600,
    align: 'exact',
  },
]);
assert.deepEqual(recoveredNoDataChart.xAxisDomain, [
  unix('2026-08-14T03:02:00Z'),
  unix('2026-08-14T03:15:00Z'),
]);

const onlyNoDataSnapshots = [
  {
    type: 'no_data',
    snapshot_time: '2026-08-17T03:24:00Z',
    raw_data: {},
  },
  {
    type: 'no_data',
    snapshot_time: '2026-08-17T03:34:00Z',
    raw_data: {},
  },
];

const onlyNoDataChart = buildAlertSnapshotChartModel(onlyNoDataSnapshots, {
  alertType: 'no_data',
});
assert.deepEqual(onlyNoDataChart.dataValues, []);
assert.deepEqual(onlyNoDataChart.gapIntervals, [
  {
    start: Date.parse('2026-08-17T03:24:00Z') / 1000,
    end: Date.parse('2026-08-17T03:34:00Z') / 1000,
    duration: 600,
    align: 'exact',
  },
]);
assert.deepEqual(onlyNoDataChart.xAxisDomain, [
  Date.parse('2026-08-17T03:24:00Z') / 1000,
  Date.parse('2026-08-17T03:34:00Z') / 1000,
]);

const noDataSnapshotsWithValues = [
  {
    type: 'pre_alert',
    raw_data: {
      values: [[100, '8']],
    },
  },
  {
    type: 'no_data',
    snapshot_time: '1970-01-01T00:03:20Z',
    raw_data: {
      values: [[200, '8']],
    },
  },
  {
    type: 'event',
    raw_data: {
      values: [[300, '11']],
    },
  },
];

const noDataWithValuesChart = buildAlertSnapshotChartModel(noDataSnapshotsWithValues, {
  alertType: 'no_data',
});
assert.deepEqual(noDataWithValuesChart.dataValues, [
  [100, '8'],
  [300, '11'],
]);
assert.deepEqual(noDataWithValuesChart.gapIntervals, [
  { start: 100, end: 300, duration: 200, align: 'exact' },
]);

const leftoverBeforeNoData = buildAlertSnapshotChartModel(
  [
    {
      type: 'pre_alert',
      raw_data: { values: [[100, '1']] },
    },
    {
      type: 'event',
      raw_data: { values: [[140, '1'], [180, '1']] },
    },
    {
      type: 'no_data',
      snapshot_time: '1970-01-01T00:04:00Z',
      raw_data: {},
    },
    {
      type: 'no_data',
      snapshot_time: '1970-01-01T00:05:00Z',
      raw_data: {},
    },
  ],
  { alertType: 'no_data' }
);
assert.deepEqual(leftoverBeforeNoData.dataValues, [[100, '1']]);
assert.deepEqual(leftoverBeforeNoData.gapIntervals, [
  { start: 100, end: 300, duration: 200, align: 'exact' },
]);

const delayedNoDataChart = buildAlertSnapshotChartModel(
  [
    {
      type: 'pre_alert',
      snapshot_time: '2026-08-17T06:24:01Z',
      raw_data: {
        values: [
          [unix('2026-08-17T06:19:01Z'), '1'],
          [unix('2026-08-17T06:24:01Z'), '1'],
        ],
      },
    },
    {
      type: 'no_data',
      event_time: '2026-08-17T06:34:02Z',
    },
    {
      type: 'no_data',
      event_time: '2026-08-17T06:44:02Z',
    },
  ],
  { alertType: 'no_data' }
);
assert.equal(delayedNoDataChart.gapIntervals[0].start, unix('2026-08-17T06:24:01Z'));
assert.equal(delayedNoDataChart.gapIntervals[0].end, unix('2026-08-17T06:44:02Z'));
assert.deepEqual(delayedNoDataChart.noDataTimes, [
  unix('2026-08-17T06:34:02Z'),
  unix('2026-08-17T06:44:02Z'),
]);
assert.deepEqual(delayedNoDataChart.dataValues, [
  [unix('2026-08-17T06:19:01Z'), '1'],
  [unix('2026-08-17T06:24:01Z'), '1'],
]);
assert.deepEqual(
  buildAlertSnapshotChartModel(
    [
      {
        type: 'pre_alert',
        raw_data: { values: [[100, '1']] },
      },
      {
        type: 'event',
        raw_data: { values: [[140, '1'], [180, '1']] },
      },
    ],
    { alertType: 'alert' }
  ).dataValues,
  [
    [100, '1'],
    [140, '1'],
    [180, '1'],
  ]
);

// 阈值告警持续触发时，后续扫描的 raw_data.values 可能停在同一个汇聚窗口，
// 但 event_time 仍在前进。详情图必须跟扫描时间轴，不能停在第一段窗口末尾。
const stalledThresholdSnapshots = [
  {
    type: 'pre_alert',
    snapshot_time: '2026-08-17T07:11:01Z',
    raw_data: {
      values: [[unix('2026-08-17T07:11:01Z'), '1']],
    },
  },
  {
    type: 'event',
    event_time: '2026-08-17T07:11:01Z',
    snapshot_time: '2026-08-17T07:11:01Z',
    raw_data: {
      values: [
        [unix('2026-08-17T07:11:01Z'), '1'],
        [unix('2026-08-17T07:16:02Z'), '1'],
      ],
    },
  },
  {
    type: 'event',
    event_time: '2026-08-17T07:22:02Z',
    snapshot_time: '2026-08-17T07:22:02Z',
    raw_data: {
      values: [[unix('2026-08-17T07:16:02Z'), '1']],
    },
  },
  {
    type: 'event',
    event_time: '2026-08-17T07:23:00Z',
    snapshot_time: '2026-08-17T07:23:00Z',
    raw_data: {
      values: [[unix('2026-08-17T07:16:02Z'), '1']],
    },
  },
];
const stalledThresholdChart = buildAlertSnapshotChartModel(
  stalledThresholdSnapshots,
  { alertType: 'alert' }
);
assert.deepEqual(stalledThresholdChart.dataValues, [
  [unix('2026-08-17T07:11:01Z'), '1'],
  [unix('2026-08-17T07:16:02Z'), '1'],
  [unix('2026-08-17T07:22:02Z'), '1'],
  [unix('2026-08-17T07:23:00Z'), '1'],
]);
assert.deepEqual(stalledThresholdChart.xAxisDomain, [
  unix('2026-08-17T07:11:01Z'),
  unix('2026-08-17T07:23:00Z'),
]);
assert.equal(stalledThresholdChart.gapIntervals.length, 0);
assert.deepEqual(
  buildAlertSnapshotChartModel(stalledThresholdSnapshots, {
    alertType: 'no_data',
  }).dataValues,
  [
    [unix('2026-08-17T07:11:01Z'), '1'],
    [unix('2026-08-17T07:16:02Z'), '1'],
  ]
);

const decoratedEmptyChart = decorateAlertSnapshotChartData(
  [],
  onlyNoDataChart.gapIntervals,
  onlyNoDataChart.xAxisDomain
);
assert.deepEqual(
  decoratedEmptyChart.map((item) => item.time),
  onlyNoDataChart.xAxisDomain
);
assert.deepEqual(decoratedEmptyChart[0]?.gapIntervals, onlyNoDataChart.gapIntervals);
assert.equal(decoratedEmptyChart[0]?.value1, null);
assert.equal(decoratedEmptyChart[1]?.value1, null);

const firingOnlyNoDataSnapshots = Array.from({ length: 12 }, (_, index) => ({
  type: 'no_data',
  event_time: `2026-08-17T06:${String(index + 1).padStart(2, '0')}:00Z`,
}));
const firingOnlyNoDataChart = buildAlertSnapshotChartModel(firingOnlyNoDataSnapshots, {
  alertType: 'no_data',
});
assert.deepEqual(firingOnlyNoDataChart.dataValues, []);
assert.equal(firingOnlyNoDataChart.gapIntervals.length, 1);
assert.equal(firingOnlyNoDataChart.gapIntervals[0].start, unix('2026-08-17T06:01:00Z'));
assert.equal(firingOnlyNoDataChart.gapIntervals[0].end, unix('2026-08-17T06:12:00Z'));
assert.deepEqual(firingOnlyNoDataChart.xAxisDomain, [
  unix('2026-08-17T06:01:00Z'),
  unix('2026-08-17T06:12:00Z'),
]);
assert.deepEqual(
  firingOnlyNoDataChart.noDataTimes,
  Array.from({ length: 12 }, (_, index) =>
    unix(`2026-08-17T06:${String(index + 1).padStart(2, '0')}:00Z`)
  )
);
const decoratedFiringOnlyNoDataChart = decorateAlertSnapshotChartData(
  [],
  firingOnlyNoDataChart.gapIntervals,
  firingOnlyNoDataChart.xAxisDomain,
  firingOnlyNoDataChart.noDataTimes
);
assert.equal(decoratedFiringOnlyNoDataChart.length, 12);
assert.ok(
  decoratedFiringOnlyNoDataChart.every(
    (item) => item.value1 === null && item.noDataSnapshot === true
  )
);
assert.deepEqual(
  decoratedFiringOnlyNoDataChart.map((item) => item.time),
  firingOnlyNoDataChart.noDataTimes
);
assert.deepEqual(
  decoratedFiringOnlyNoDataChart[0]?.gapIntervals,
  firingOnlyNoDataChart.gapIntervals
);

const formulaMetric = resolveAlertDetailMetric(
  {
    policy: {
      calculation_unit: 'bytes',
      query_condition: {
        type: 'formula',
        result_name: '测试计算指标',
      },
    },
  },
  {}
);

assert.equal(formulaMetric.display_name, '测试计算指标');
assert.equal(formulaMetric.unit, 'bytes');

assert.equal(
  resolveAlertDetailChartUnit(
    {
      policy: {
        threshold_unit: 'kibibytes',
        calculation_unit: 'bytes'
      }
    },
    ''
  ),
  'kibibytes'
);
assert.equal(
  resolveAlertDetailChartUnit(
    {
      policy: {
        threshold_unit: 'kibibytes',
        calculation_unit: 'bytes'
      }
    },
    'mebibytes'
  ),
  'mebibytes'
);
assert.equal(
  resolveAlertDetailChartUnit(
    { policy: { calculation_unit: 'bytes', metric_unit: 'bytes' } },
    ''
  ),
  'bytes'
);

const metricAlert = {
  policy: {
    monitor_object: 42,
    query_condition: {
      type: 'metric',
      metric_id: 88
    }
  }
};

assert.deepEqual(buildAlertDetailMetricQuery(metricAlert), {
  id: 88,
  monitor_object_id: 42
});
assert.equal(
  buildAlertDetailMetricQuery({
    policy: {
      query_condition: { type: 'metric', metric_id: 88 }
    }
  }),
  null
);
assert.equal(
  buildAlertDetailMetricQuery({
    policy: {
      monitor_object: 'all',
      query_condition: { type: 'metric', metric_id: 88 }
    }
  }),
  null
);
assert.equal(
  buildAlertDetailMetricQuery({
    policy: {
      monitor_object: 42,
      query_condition: { type: 'formula', result_name: 'cpu_sum' }
    }
  }),
  null
);
assert.equal(
  buildAlertDetailMetricQuery({
    policy: {
      monitor_object: 42,
      query_condition: { type: 'pmq' }
    }
  }),
  null
);

const multiSnapshots = [
  {
    type: 'event',
    raw_data: {
      values: [[1, '2']],
      series: {
        a: { values: [[100, '90']] },
        b: { values: [[100, '10']] },
      },
    },
  },
];
assert.deepEqual(listAlertSnapshotSeriesRefs(multiSnapshots), ['a', 'b']);
assert.deepEqual(
  buildAlertSnapshotChartModel(multiSnapshots).dataValues,
  [[1, '2']]
);
assert.deepEqual(
  buildAlertSnapshotChartModel(multiSnapshots, { seriesRef: 'b' }).dataValues,
  [[100, '10']]
);
assert.deepEqual(
  buildAlertSnapshotChartModel([
    {
      type: 'event',
      raw_data: { series: { a: { values: [[200, '85']] } } },
    },
  ]).dataValues,
  [[200, '85']]
);

assert.deepEqual(buildAlertSnapshotChartModel(thresholdSnapshots).triggerPoints, [
  { time: 260, value: '91' },
  { time: 320, value: '95' },
]);

const successRateSnapshots = [
  {
    type: 'pre_alert',
    event_time: 100,
    raw_data: { values: [[100, '100']] },
  },
  {
    type: 'event',
    event_time: 200,
    raw_data: { values: [[140, '100'], [180, '50']] },
  },
  {
    type: 'info',
    event_time: 320,
    raw_data: { values: [[180, '50'], [320, '100']] },
  },
];
const successRateChart = buildAlertSnapshotChartModel(successRateSnapshots);
assert.deepEqual(successRateChart.triggerPoints, [{ time: 200, value: '50' }]);
assert.deepEqual(
  successRateChart.dataValues.find(([time]) => time === 200),
  [200, '50']
);
assert.equal(
  successRateChart.triggerPoints.some((point) => point.value === '100'),
  false
);
assert.deepEqual(
  buildAlertSnapshotChartModel([
    {
      type: 'event',
      raw_data: { values: [[140, '100'], [180, '50']] },
    },
  ]).triggerPoints,
  [{ time: 180, value: '50' }]
);
assert.deepEqual(
  buildAlertSnapshotChartModel(successRateSnapshots, { alertType: 'no_data' }).triggerPoints,
  []
);
assert.deepEqual(
  buildAlertSnapshotChartModel([
    { type: 'event', event_time: 200, raw_data: {} },
    { type: 'no_data', event_time: 220, raw_data: { values: [[220, '1']] } },
  ]).triggerPoints,
  []
);

const multiTriggerSnapshots = [
  {
    type: 'event',
    event_time: 250,
    raw_data: {
      series: {
        a: { values: [[100, '90'], [200, '40']] },
        b: { values: [[100, '10'], [220, '3']] },
      },
    },
  },
  {
    type: 'info',
    event_time: 300,
    raw_data: {
      series: {
        a: { values: [[300, '80']] },
        b: { values: [[300, '1']] },
      },
    },
  },
];
assert.deepEqual(
  buildAlertSnapshotChartModel(multiTriggerSnapshots, { seriesRef: 'a' }).triggerPoints,
  [{ time: 250, value: '40' }]
);
assert.deepEqual(
  buildAlertSnapshotChartModel(multiTriggerSnapshots, { seriesRef: 'b' }).triggerPoints,
  [{ time: 250, value: '3' }]
);
assert.deepEqual(
  buildAlertSnapshotChartModel(
    [
      {
        type: 'event',
        raw_data: {
          series: {
            a: { values: [[100, '90'], [200, '40']] },
            b: { values: [[100, '10'], [220, '3']] },
          },
        },
      },
    ],
    { seriesRef: 'b' }
  ).triggerPoints,
  [{ time: 220, value: '3' }]
);
assert.deepEqual(
  markAlertChartTriggers(
    [
      { time: 100, value1: 100 },
      { time: 200, value1: 50 },
    ],
    [{ time: 200, value: '50' }]
  ),
  [
    { time: 100, value1: 100 },
    { time: 200, value1: 50, trigger: true },
  ]
);

assert.equal(formatAlertDetailOverlayValue(2.03112868), '2.03');
assert.equal(formatAlertDetailOverlayValue(2.1), '2.1');
assert.equal(formatAlertDetailOverlayValue(50), '50');
assert.equal(formatAlertDetailOverlayValue(1000), '1000');
assert.equal(formatAlertDetailOverlayValue(1000.126), '1000.13');
assert.equal(formatAlertDetailOverlayValue(null), '—');

assert.equal(
  resolveAlertDetailChartUnit({ policy: {}, metric: { unit: 'percent' } }, ''),
  'percent'
);
assert.equal(
  resolveAlertDetailChartUnit({ policy: {}, metric: { unit: 's' } }, ''),
  's'
);
assert.equal(
  resolveAlertDetailChartUnit(
    { policy: { threshold_unit: 's' }, metric: { unit: 'ms' } },
    ''
  ),
  's'
);
assert.equal(
  resolveAlertDetailChartUnit(
    { policy: { threshold_unit: 'none' }, metric: { unit: 'percent' } },
    ''
  ),
  'none'
);
assert.equal(
  resolveAlertDetailChartUnit(
    { policy: { calculation_unit: '', metric_unit: '' }, metric: { unit: 's' } },
    null
  ),
  's'
);
assert.equal(
  resolveAlertConditionChartUnit({ calculation_unit: '', threshold_unit: '' }, 'percent'),
  'percent'
);
assert.equal(
  resolveAlertConditionChartUnit({ calculation_unit: 's', threshold_unit: 'ms' }, 'percent'),
  's'
);
assert.equal(
  resolveAlertConditionChartUnit({ calculation_unit: 'none', threshold_unit: '' }, 'percent'),
  'none'
);
assert.equal(
  resolveAlertConditionChartUnit({
    calculation_unit: '',
    threshold_unit: '',
    metric_unit: 's',
  }),
  's'
);
assert.equal(formatAlertChartHeading('单点成功率', '%'), '单点成功率（%）');
assert.equal(formatAlertChartHeading('HTTP响应时间', 's'), 'HTTP响应时间（s）');
assert.equal(formatAlertChartHeading('HTTP响应状态码', ''), 'HTTP响应状态码');
assert.equal(formatAlertChartHeading('计数', '   '), '计数');

const groupRuleUrl = new URL(
  buildAlertPolicyNameUrl({
    policy: {
      id: 14,
      name: '拨测成功率过低',
      monitor_object: 3,
      policy_group: { id: 8, rule_id: 21 },
    },
    monitorName: 'Website',
  }) || '',
  'http://localhost'
);
assert.equal(groupRuleUrl.pathname, '/monitor/event/strategy/detail');
assert.equal(groupRuleUrl.searchParams.get('type'), 'groupRule');
assert.equal(groupRuleUrl.searchParams.get('id'), '14');
assert.equal(groupRuleUrl.searchParams.get('groupId'), '8');
assert.equal(groupRuleUrl.searchParams.get('ruleId'), '21');
assert.equal(groupRuleUrl.searchParams.get('monitorObjId'), '3');
assert.equal(
  buildAlertPolicyNameUrl({
    policy: {
      id: 14,
      monitor_object: 3,
      policy_group: { id: 8 },
    },
    monitorName: 'Website',
  }),
  '/monitor/event/policy-group?objId=3&groupId=8'
);
const editUrl = new URL(
  buildAlertPolicyNameUrl({
    policy: { id: 9, name: 'CPU 策略', monitor_object: 3, policy_group: null },
    monitorName: 'Host',
  }) || '',
  'http://localhost'
);
assert.equal(editUrl.searchParams.get('type'), 'edit');
assert.equal(editUrl.searchParams.get('id'), '9');
assert.equal(buildAlertPolicyNameUrl({ policy: null }), null);
assert.equal(
  buildAlertPolicyNameUrl({ policy: { name: '已删除', monitor_object: 3 } }),
  null
);

assert.equal(alertConditionTabLabel('a', '错误率'), 'a 错误率');
assert.equal(alertConditionTabLabel('b', ''), 'b');

const operationMarkers = collectAlertOperationMarkers(
  [
    { action: 'triggered', event_time: '1970-01-01T00:01:40Z' },
    { action: 'claimed', event_time: '1970-01-01T00:03:20Z' },
    { action: 'closed', event_time: '1970-01-01T00:06:40Z' },
  ],
  { claimed: '认领', assigned: '分派', reassigned: '转派', closed: '关闭' }
);
assert.deepEqual(operationMarkers, [
  { time: 200, label: '认领' },
  { time: 400, label: '关闭' },
]);
assert.deepEqual(
  expandAlertChartXAxisDomain([100, 320], operationMarkers),
  [100, 400]
);
assert.deepEqual(expandAlertChartXAxisDomain([100, 320], []), [100, 320]);
assert.deepEqual(collectAlertOperationMarkers([], { claimed: '认领' }), []);

const mixedQueries = [
  { ref: 'a', source: 'formula', metric_name: '使用率比', role: 'level' },
  { ref: 'b', metric_name: 'cpu_usage_total', role: 'gate' },
];
assert.deepEqual(
  mixedQueries.map((query) =>
    alertConditionTabLabel(query.ref, query.metric_name)
  ),
  ['a 使用率比', 'b cpu_usage_total']
);

console.log('monitor-alert-detail snapshot validation passed');
