import React, { forwardRef, useEffect, useImperativeHandle, useState } from 'react';
import { Alert, Select } from 'antd';
import { useTranslation } from '@/utils/i18n';
import { ToolVariable } from '@/app/opspilot/types/tool';
import { useSkillApi } from '@/app/opspilot/api/skill';

export interface MlopsToolEditorHandle {
  save: () => boolean;
}

interface MlopsToolEditorProps {
  initialKwargs: ToolVariable[];
  onSave: (kwargs: ToolVariable[]) => void;
}

interface ServingOption {
  id: number;
  name: string;
}

const parseIdList = (kwargs: ToolVariable[], key: string): number[] => {
  const raw = kwargs.find((item) => item.key === key)?.value;
  if (raw == null || raw === '') return [];
  try {
    const parsed = typeof raw === 'string' ? JSON.parse(raw) : raw;
    const items = Array.isArray(parsed) ? parsed : [parsed];
    return items.map((item) => Number(item)).filter((id) => Number.isInteger(id) && id > 0);
  } catch {
    return [];
  }
};

export const parseMlopsServingLists = (kwargs: ToolVariable[] = []) => ({
  servingIds: parseIdList(kwargs, 'serving_ids'),
  logClusteringServingIds: parseIdList(kwargs, 'log_clustering_serving_ids'),
});

const optionValue = (kind: 'timeseries' | 'log_clustering', id: number) => `${kind}:${id}`;

const idsFor = (selected: string[], kind: 'timeseries' | 'log_clustering'): number[] => {
  const prefix = `${kind}:`;
  return selected
    .filter((value) => value.startsWith(prefix))
    .map((value) => Number(value.slice(prefix.length)))
    .filter((id) => Number.isInteger(id) && id > 0);
};

const MlopsToolEditor = forwardRef<MlopsToolEditorHandle, MlopsToolEditorProps>(({ initialKwargs, onSave }, ref) => {
  const { t } = useTranslation();
  const { fetchTimeseriesPredictServings, fetchLogClusteringServings } = useSkillApi();
  const initial = parseMlopsServingLists(initialKwargs);
  const [selected, setSelected] = useState<string[]>([
    ...initial.servingIds.map((id) => optionValue('timeseries', id)),
    ...initial.logClusteringServingIds.map((id) => optionValue('log_clustering', id)),
  ]);
  const [timeseries, setTimeseries] = useState<ServingOption[]>([]);
  const [logClustering, setLogClustering] = useState<ServingOption[]>([]);
  const [error, setError] = useState('');

  useEffect(() => {
    let cancelled = false;
    Promise.allSettled([fetchTimeseriesPredictServings(), fetchLogClusteringServings()]).then(([timeseriesResult, logResult]) => {
      if (cancelled) return;
      if (timeseriesResult.status === 'fulfilled') {
        setTimeseries(timeseriesResult.value);
      }
      if (logResult.status === 'fulfilled') {
        setLogClustering(logResult.value);
      }
      if (timeseriesResult.status === 'rejected' || logResult.status === 'rejected') {
        setError(t('tool.mlops.loadFailed', '加载发布记录失败'));
      }
    });
    return () => {
      cancelled = true;
    };
  }, []);

  useImperativeHandle(ref, () => ({
    save: () => {
      const servingIds = idsFor(selected, 'timeseries');
      const logClusteringServingIds = idsFor(selected, 'log_clustering');
      if (servingIds.length === 0 && logClusteringServingIds.length === 0) {
        setError(t('tool.mlops.servingRequired', '请至少选择一个时序预测或日志聚类发布记录'));
        return false;
      }
      const kwargs: ToolVariable[] = [];
      if (servingIds.length > 0) {
        kwargs.push({
          key: 'serving_ids',
          value: JSON.stringify(servingIds),
          type: 'string',
          isRequired: false,
        });
      }
      if (logClusteringServingIds.length > 0) {
        kwargs.push({
          key: 'log_clustering_serving_ids',
          value: JSON.stringify(logClusteringServingIds),
          type: 'string',
          isRequired: false,
        });
      }
      onSave(kwargs);
      return true;
    },
  }));

  const groups = [
    timeseries.length
      ? {
        label: t('tool.mlops.timeseriesGroup', '时序预测'),
        options: timeseries.map((item) => ({
          value: optionValue('timeseries', item.id),
          label: `${item.name} (${item.id})`,
        })),
      }
      : null,
    logClustering.length
      ? {
        label: t('tool.mlops.logClusteringGroup', '日志聚类'),
        options: logClustering.map((item) => ({
          value: optionValue('log_clustering', item.id),
          label: `${item.name} (${item.id})`,
        })),
      }
      : null,
  ].filter((group): group is { label: string; options: { value: string; label: string }[] } => group !== null);

  return (
    <div className="flex flex-col gap-3">
      <Select
        className="w-full"
        mode="multiple"
        value={selected}
        options={groups}
        placeholder={t('tool.mlops.servingPlaceholder', '选择时序预测或日志聚类发布记录')}
        onChange={(value) => {
          setSelected(value);
          setError('');
        }}
      />
      {error ? <Alert type="error" showIcon message={error} /> : null}
    </div>
  );
});

MlopsToolEditor.displayName = 'MlopsToolEditor';
export default MlopsToolEditor;
