import * as assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { tableColumn } from '../src/components/custom-table/tableColumn';
import {
  ALARM_DETAIL_EVENT_TAB_COLUMN_KEY,
  ALARM_DETAIL_TRIGGER_COLUMN_KEYS,
  ALARM_DISPLAY_FIELD_KEYS,
  ALARM_SETTINGS_STORAGE_KEY,
  ALARM_TABLE_ACTION_COLUMN_KEY,
  DEFAULT_ALARM_TABLE_FIELD_KEYS,
  alarmDetailTabForColumn,
  getAlarmDetailTriggerCellProps,
  getAlarmTableChoosableColumns,
  isAlarmDetailTriggerColumn,
  parseAlarmSettings,
  readAlarmDisplayFieldKeys,
  moveAlarmObjectBeforeContent,
  resolveAlarmTableColumns,
  saveAlarmDisplayFieldKeys,
} from '../src/app/alarm/utils/alarmTableColumns';

const here = dirname(fileURLToPath(import.meta.url));
const tableSource = readFileSync(
  resolve(here, '../src/app/alarm/(pages)/alarms/components/alarmTable.tsx'),
  'utf8'
);
const pageSource = readFileSync(
  resolve(here, '../src/app/alarm/(pages)/alarms/page.tsx'),
  'utf8'
);

const columns = [
  { key: 'level' },
  { key: 'title' },
  { key: 'content' },
  tableColumn('resource_name', '告警对象'),
  { key: 'incident_name' },
  { key: ALARM_TABLE_ACTION_COLUMN_KEY },
];

assert.deepEqual(
  getAlarmTableChoosableColumns(columns).map((column) => column.key),
  ['level', 'title', 'content', 'resource_name', 'incident_name'],
  '操作列不进入可配置候选'
);

assert.deepEqual(
  [...DEFAULT_ALARM_TABLE_FIELD_KEYS],
  [
    'level',
    'first_event_time',
    'duration',
    'title',
    'content',
    'event_count',
    'status',
    'operator_user',
    'owners',
    'notify_status',
  ],
  '未保存过列配置时默认展示级别、首次事件时间、持续时间、名称、内容、事件数量、状态、处理人、责任人和通知情况'
);
assert.equal(
  (DEFAULT_ALARM_TABLE_FIELD_KEYS as readonly string[]).includes('resource_name'),
  false,
  '告警对象列默认不展示'
);

assert.deepEqual(
  resolveAlarmTableColumns(columns, null).map((column) => column.key),
  ['level', 'title', 'content', 'action'],
  '未保存过列配置时按默认列顺序展示，并隐藏告警对象、incident_name 等非默认列'
);
assert.deepEqual(
  resolveAlarmTableColumns(columns, ['title', 'resource_name']).map((column) => column.key),
  ['title', 'resource_name', 'action'],
  '列配置打开告警对象后才展示该列'
);
assert.deepEqual(
  resolveAlarmTableColumns(columns, ['level', 'content', 'resource_name']).map((column) => column.key),
  ['level', 'resource_name', 'content', 'action'],
  '已保存的列配置里，告警对象也排在告警内容前'
);
assert.deepEqual(
  moveAlarmObjectBeforeContent(['level', 'content', 'operator_user', 'resource_name', 'owners']),
  ['level', 'resource_name', 'content', 'operator_user', 'owners']
);

assert.deepEqual(
  [...ALARM_DETAIL_TRIGGER_COLUMN_KEYS],
  ['level', 'title', 'content', 'event_count', 'status']
);
assert.equal(isAlarmDetailTriggerColumn('title'), true);
assert.equal(isAlarmDetailTriggerColumn('duration'), false);
assert.equal(alarmDetailTabForColumn(ALARM_DETAIL_EVENT_TAB_COLUMN_KEY), 'event');
assert.equal(alarmDetailTabForColumn('title'), 'baseInfo');

const opened: Array<[unknown, string | undefined]> = [];
const record = { id: 1 };
const titleCell = getAlarmDetailTriggerCellProps(record, 'title', (row, tab) =>
  opened.push([row, tab])
);
assert.equal(titleCell.className, 'cursor-pointer');
titleCell.onClick?.({ stopPropagation() {} });
const eventCell = getAlarmDetailTriggerCellProps(record, 'event_count', (row, tab) =>
  opened.push([row, tab])
);
eventCell.onClick?.({ stopPropagation() {} });
assert.deepEqual(opened, [
  [record, 'baseInfo'],
  [record, 'event'],
]);
assert.deepEqual(
  getAlarmDetailTriggerCellProps(record, 'duration', () => {
    throw new Error('non-trigger column must not open detail');
  }),
  {}
);

assert.deepEqual(
  resolveAlarmTableColumns(columns, [
    'content',
    'title',
    'missing',
    'action',
    'level',
  ]).map((column) => column.key),
  ['content', 'title', 'level', 'action'],
  '按保存顺序显示列，忽略未知列，操作列始终在最右'
);

assert.deepEqual(
  resolveAlarmTableColumns(columns, []).map((column) => column.key),
  ['action'],
  '空配置只保留操作列'
);

class MemoryStorage {
  private data = new Map<string, string>();

  getItem(key: string) {
    return this.data.get(key) ?? null;
  }

  setItem(key: string, value: string) {
    this.data.set(key, value);
  }
}

const storage = new MemoryStorage();
assert.equal(readAlarmDisplayFieldKeys(storage), null);

storage.setItem(
  ALARM_SETTINGS_STORAGE_KEY,
  JSON.stringify({ myAlarms: true, pageSize: 50 })
);
saveAlarmDisplayFieldKeys(['title', 'content'], storage);
assert.deepEqual(
  parseAlarmSettings(storage.getItem(ALARM_SETTINGS_STORAGE_KEY)),
  {
    myAlarms: true,
    pageSize: 50,
    [ALARM_DISPLAY_FIELD_KEYS]: ['title', 'content'],
  },
  '保存列配置时必须合并已有 alarmSettings，不能覆盖我的告警等偏好'
);
assert.deepEqual(readAlarmDisplayFieldKeys(storage), ['title', 'content']);

storage.setItem(ALARM_SETTINGS_STORAGE_KEY, '{not json');
assert.equal(readAlarmDisplayFieldKeys(storage), null, '损坏的设置视为未配置');

storage.setItem(
  ALARM_SETTINGS_STORAGE_KEY,
  JSON.stringify({ displayFieldKeys: ['title', 1] })
);
assert.equal(readAlarmDisplayFieldKeys(storage), null, '非法列配置视为未配置');

assert.match(tableSource, /fieldSetting=\{\{/);
assert.match(tableSource, /showSetting:\s*true/);
assert.match(
  tableSource,
  /const choosableFields = getAlarmTableChoosableColumns\(columns\)/
);
assert.match(tableSource, /choosableFields,/);
assert.match(tableSource, /onSelectFields=\{onSelectFields\}/);
assert.match(tableSource, /resolveAlarmTableColumns\(columns, displayFieldKeys\)/);
assert.match(tableSource, /saveAlarmDisplayFieldKeys/);
assert.match(tableSource, /ALARM_TABLE_ACTION_COLUMN_KEY/);
assert.match(tableSource, /DEFAULT_ALARM_TABLE_FIELD_KEYS/);
const objectColumnIndex = tableSource.indexOf("tableColumn('resource_name',");
assert.ok(
  objectColumnIndex >= 0 && objectColumnIndex < tableSource.indexOf("tableColumn('content',"),
  '告警对象列定义在告警内容之前'
);
assert.match(pageSource, /resource_names/);
const eventCountIndex = tableSource.indexOf("tableColumn('event_count',");
const statusIndex = tableSource.indexOf("tableColumn('status',");
assert.ok(eventCountIndex >= 0 && statusIndex > eventCountIndex);
const eventCountColumn = tableSource.slice(eventCountIndex, statusIndex);
assert.match(
  eventCountColumn,
  /<span className="text-\[var\(--color-primary\)\]">\{record\.event_count\}<\/span>/,
  '事件数量整列使用主色，不按数量再分深浅'
);
assert.doesNotMatch(
  eventCountColumn,
  /color-text-4/,
  '事件数量为 0 不再单独用次要占位色'
);
assert.match(tableSource, /getAlarmDetailTriggerCellProps/);
assert.match(
  tableSource,
  /onCell:\s*\(record\)\s*=>\s*getAlarmDetailTriggerCellProps/
);
assert.match(
  pageSource,
  new RegExp(`getItem\\(['"]${ALARM_SETTINGS_STORAGE_KEY}['"]\\)`)
);

console.log('alarm table column preference test passed');
