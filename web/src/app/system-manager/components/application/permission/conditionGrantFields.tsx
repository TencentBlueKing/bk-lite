'use client';

import React, { useEffect, useRef, useState } from 'react';
import { Button, DatePicker, Input, InputNumber, Select } from 'antd';
import { PlusOutlined } from '@ant-design/icons';
import dayjs from 'dayjs';
import CustomTable from '@/components/custom-table';
import type { AttrFieldType } from '@/app/cmdb/types/assetManage';
import { operatorNeedsValue, operatorsFor } from '@/app/cmdb/(pages)/assetData/list/advancedFilter';
import { isSearchableFilterAttr } from '@/app/cmdb/(pages)/assetData/searchFilterAttrs';
import type { FilterQueryItem } from '@/app/system-manager/types/permission';
import { validQueryList, type PickerRow } from '@/app/system-manager/utils/grantEditor';
import { useTranslation } from '@/utils/i18n';

function emptyItem(attrs: AttrFieldType[]): FilterQueryItem {
  const field = attrs[0];
  const type = operatorsFor(field?.attr_type || 'str')[0]?.value || 'str=';
  return { field: field?.attr_id || '', type, value: '' };
}

function optionLabel(option: unknown): string {
  if (option && typeof option === 'object') {
    const row = option as { id?: string; name?: string };
    return String(row.name || row.id || '');
  }
  return String(option ?? '');
}

function optionValue(option: unknown): string {
  if (option && typeof option === 'object') {
    const row = option as { id?: string; name?: string };
    return String(row.id ?? row.name ?? '');
  }
  return String(option ?? '');
}

export function ConditionGrantFields({
  queryList,
  attrs,
  attrsLoading,
  previewRows,
  previewTotal,
  previewPage,
  previewLoading,
  onChange,
  onPreviewPage,
}: {
  queryList: FilterQueryItem[];
  attrs: AttrFieldType[];
  attrsLoading: boolean;
  previewRows: PickerRow[];
  previewTotal: number;
  previewPage: number;
  previewLoading: boolean;
  onChange: (next: FilterQueryItem[]) => void;
  onPreviewPage: (page: number) => void;
}) {
  const { t } = useTranslation();
  const searchable = attrs.filter((attr) => isSearchableFilterAttr(attr.attr_type) && !attr.is_display_field);
  const rows = queryList.length ? queryList : [emptyItem(searchable)];
  const defaultAttrId = searchable[0]?.attr_id;
  const filledDefault = useRef(false);

  useEffect(() => {
    if (!defaultAttrId || filledDefault.current) {
      return;
    }
    if (!queryList.length || queryList.some((row) => !row.field)) {
      filledDefault.current = true;
      onChange((queryList.length ? queryList : [{ field: '', type: 'str=', value: '' }]).map((row) => (
        row.field ? row : { ...emptyItem(searchable), value: row.value }
      )));
    }
  }, [defaultAttrId, onChange, queryList, searchable]);

  const setRow = (index: number, next: FilterQueryItem) => {
    const copy = rows.map((row, rowIndex) => (rowIndex === index ? next : row));
    onChange(copy);
  };

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="mb-2 text-[13px] text-[var(--color-text-2)]">
        {t('system.permission.conditionMatchAnd', '以下条件需同时满足')}
      </div>
      <div className="mb-3 flex flex-col gap-2">
        {rows.map((row, index) => {
          const attr = searchable.find((item) => item.attr_id === row.field);
          const operators = operatorsFor(attr?.attr_type || 'str');
          const needsValue = operatorNeedsValue(row.type);
          const options = Array.isArray(attr?.option) ? attr.option : [];
          const attrType = attr?.attr_type;
          const usesPlainInput = needsValue
            && attrType !== 'bool'
            && attrType !== 'int'
            && attrType !== 'float'
            && attrType !== 'time'
            && attrType !== 'enum'
            && attrType !== 'tag';
          return (
            <div key={`${row.field}-${index}`} className="flex flex-wrap items-center gap-2">
              <Select
                className="w-[160px]"
                loading={attrsLoading}
                value={row.field || undefined}
                placeholder={t('system.permission.conditionField', '属性')}
                options={searchable.map((item) => ({ value: item.attr_id, label: item.attr_name || item.attr_id }))}
                onChange={(field) => {
                  const nextAttr = searchable.find((item) => item.attr_id === field);
                  const type = operatorsFor(nextAttr?.attr_type || 'str')[0]?.value || 'str=';
                  setRow(index, { field, type, value: '' });
                }}
              />
              <Select
                className="w-[120px]"
                value={row.type}
                options={operators.map((item) => ({ value: item.value, label: item.label }))}
                onChange={(type) => setRow(index, { ...row, type, value: type === 'time' ? undefined : row.value })}
              />
              {needsValue && attr?.attr_type === 'bool' ? (
                <Select
                  className="w-[160px]"
                  value={row.value === true || row.value === false ? String(row.value) : undefined}
                  options={[
                    { value: 'true', label: t('yes', '是') },
                    { value: 'false', label: t('no', '否') },
                  ]}
                  onChange={(value) => setRow(index, { ...row, value: value === 'true' })}
                />
              ) : null}
              {needsValue && (attr?.attr_type === 'int' || attr?.attr_type === 'float') ? (
                <InputNumber
                  className="w-[160px]"
                  value={typeof row.value === 'number' ? row.value : undefined}
                  onChange={(value) => setRow(index, { ...row, value: value ?? '' })}
                />
              ) : null}
              {needsValue && attr?.attr_type === 'time' && row.type === 'time' ? (
                <DatePicker.RangePicker
                  className="w-[280px]"
                  value={row.start && row.end ? [dayjs(row.start), dayjs(row.end)] : null}
                  onChange={(range) => setRow(index, {
                    ...row,
                    start: range?.[0]?.format('YYYY-MM-DD HH:mm:ss'),
                    end: range?.[1]?.format('YYYY-MM-DD HH:mm:ss'),
                  })}
                />
              ) : null}
              {needsValue && (attr?.attr_type === 'enum' || attr?.attr_type === 'tag') ? (
                <Select
                  className="min-w-[160px] flex-1"
                  mode="multiple"
                  value={Array.isArray(row.value) ? row.value.map(String) : []}
                  options={options.map((option) => ({ value: optionValue(option), label: optionLabel(option) }))}
                  onChange={(value) => setRow(index, { ...row, value })}
                />
              ) : null}
              {usesPlainInput ? (
                <Input
                  className="min-w-[160px] flex-1"
                  value={Array.isArray(row.value) ? row.value.join(',') : String(row.value ?? '')}
                  onChange={(event) => setRow(index, { ...row, value: event.target.value })}
                />
              ) : null}
              {rows.length > 1 ? (
                <Button type="link" className="px-0" onClick={() => onChange(rows.filter((_, rowIndex) => rowIndex !== index))}>
                  {t('common.delete', '删除')}
                </Button>
              ) : null}
            </div>
          );
        })}
        <Button
          type="dashed"
          icon={<PlusOutlined />}
          disabled={!searchable.length}
          onClick={() => onChange([...rows, emptyItem(searchable)])}
        >
          {t('system.permission.addCondition', '添加条件')}
        </Button>
      </div>
      <div className="mb-1 text-[13px] text-[var(--color-text-2)]">
        {t('system.permission.conditionPreview', '当前命中实例')}
      </div>
      <div className="min-h-[200px] min-w-0 flex-1">
        <CustomTable
          rowKey="id"
          size="middle"
          loading={previewLoading}
          dataSource={previewRows.map((row) => ({ ...row, id: String(row.id) }))}
          columns={[
            { title: t('system.permission.instanceName', '实例名称'), dataIndex: 'name', ellipsis: true },
            { title: t('system.permission.ip'), dataIndex: 'ip', width: 160, render: (ip: string) => ip || '—' },
          ]}
          pagination={{
            current: previewPage,
            pageSize: 10,
            total: previewTotal,
            showSizeChanger: false,
            showTotal: (total: number) => `${t('system.permission.total')} ${total} ${t('system.permission.items')}`,
            onChange: onPreviewPage,
          }}
          locale={{
            emptyText: validQueryList(queryList).length
              ? t('system.permission.noMatchingResources', '未找到匹配的资源')
              : t('system.permission.conditionRequired', '请至少添加一条有效条件'),
          }}
        />
      </div>
    </div>
  );
}

export function useConditionAttrs(
  enabled: boolean,
  getAppData: (args: { params: Record<string, unknown> }) => Promise<{ items?: AttrFieldType[] }>,
  params: { app?: string | null; module?: string; childModule?: string; groupId?: string },
) {
  const [attrs, setAttrs] = useState<AttrFieldType[]>([]);
  const [loading, setLoading] = useState(false);
  const getAppDataRef = useRef(getAppData);
  getAppDataRef.current = getAppData;

  useEffect(() => {
    if (!enabled || !params.app || !params.module || !params.childModule || !params.groupId) {
      setAttrs([]);
      return undefined;
    }
    let cancelled = false;
    setLoading(true);
    void getAppDataRef.current({
      params: {
        app: params.app,
        module: params.module,
        child_module: params.childModule,
        group_id: params.groupId,
        page: 1,
        page_size: 1,
        need: 'attrs',
      },
    }).then((data) => {
      if (!cancelled) {
        setAttrs(Array.isArray(data?.items) ? data.items : []);
        setLoading(false);
      }
    }).catch(() => {
      if (!cancelled) {
        setAttrs([]);
        setLoading(false);
      }
    });
    return () => {
      cancelled = true;
    };
  }, [enabled, params.app, params.childModule, params.groupId, params.module]);

  return { attrs, loading };
}
