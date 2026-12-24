'use client';
import './register-view-pilot';
import React, { useEffect, useMemo, useState } from 'react';
import { Alert, Button, Segmented } from 'antd';
import StandardEmptyState from '@/components/standard-empty-state';
import { useSearchParams } from 'next/navigation';
import { useTranslation } from '@/utils/i18n';
import useApiClient from '@/utils/request';
import useMonitorApi from '@/app/monitor/api';
import { TreeItem, ObjectItem } from '@/app/monitor/types';
import { useTableOptions } from '@/app/monitor/hooks/view';
import viewStyle from './index.module.scss';
import TreeSelector from '@/app/monitor/components/treeSelector';
import ViewList from './viewList';
import ViewHive from './viewHive';
import { GoToIntegrationButton } from './integrationOnboard';
import ResizableSidebar from '@/components/resizable-sidebar';
import { cloneDeep } from 'lodash';
import { getProfessionalObjectDisplayName } from '@/app/monitor/dashboards/registry';
import { findByMonitorId, toMonitorIdString } from '@/app/monitor/utils/monitorIds';
import { buildMonitorObjectSidebarTree } from '@/app/monitor/utils/monitorObject';
import { useMonitorObjectQuery } from '@/app/monitor/hooks/useMonitorObjectQuery';
import {
  VIEW_OBJECT_QUERY_PARAM,
  resolveMonitorObjectQueryId
} from '@/app/monitor/utils/monitorObjectQuery';

const Integration = () => {
  const { isLoading } = useApiClient();
  const { t } = useTranslation();
  const searchParams = useSearchParams();
  const { syncObjectId } = useMonitorObjectQuery(VIEW_OBJECT_QUERY_PARAM);
  const { getMonitorObject } = useMonitorApi();
  const [treeData, setTreeData] = useState<TreeItem[]>([]);
  const [objects, setObjects] = useState<ObjectItem[]>([]);
  const [treeLoading, setTreeLoading] = useState<boolean>(false);
  const [treeLoadError, setTreeLoadError] = useState(false);
  const [objectId, setObjectId] = useState<React.Key>('');
  const [defaultSelectObj, setDefaultSelectObj] = useState<React.Key>('');
  const [displayType, setDisplayType] = useState<string>('list');
  const tableOptions = useTableOptions();

  const activeObject = useMemo(
    () => findByMonitorId(objects, objectId),
    [objects, objectId]
  );

  const showTab = useMemo(() => {
    const objectName = activeObject?.name || '';
    return ['Pod', 'Node'].includes(objectName);
  }, [activeObject]);

  useEffect(() => {
    if (isLoading) return;
    getObjects();
  }, [isLoading]);

  const handleObjectChange = async (id: string) => {
    setObjectId(id);
    setDisplayType('list');
    syncObjectId(id);
  };

  const onDisplayTypeChange = async (value: string) => {
    setDisplayType(value);
  };

  const getObjects = async (type?: string) => {
    try {
      if (type !== 'update') {
        setTreeLoading(true);
        setTreeLoadError(false);
      }
      const data: ObjectItem[] = await getMonitorObject({
        add_instance_count: true,
      });
      const _treeData = getTreeData(cloneDeep(data));
      setTreeData(_treeData);
      if (type === 'update') return;
      setObjects(data);
    } catch {
      if (type !== 'update') {
        setTreeLoadError(true);
        setObjects([]);
        setTreeData([]);
      }
    } finally {
      if (type !== 'update') {
        setTreeLoading(false);
      }
    }
  };

  useEffect(() => {
    if (!objects.length) return;
    const selectedId = resolveMonitorObjectQueryId({
      searchParams,
      objects,
      fallback: objects[0]?.id
    });
    setObjectId(selectedId);
    setDefaultSelectObj(selectedId);
    if (selectedId) {
      syncObjectId(selectedId);
    }
  }, [objects, searchParams, syncObjectId]);

  useEffect(() => {
    if (!objects.length || !objectId || activeObject) return;
    const fallbackId = resolveMonitorObjectQueryId({
      searchParams,
      objects,
      fallback: objects[0]?.id
    });
    if (!fallbackId || String(fallbackId) === String(objectId)) return;
    setObjectId(fallbackId);
    setDefaultSelectObj(fallbackId);
    syncObjectId(fallbackId);
  }, [activeObject, objectId, objects, searchParams, syncObjectId]);

  const getTreeData = (data: ObjectItem[]): TreeItem[] => {
    return buildMonitorObjectSidebarTree(
      data,
      (item) => ({
        title: getProfessionalObjectDisplayName(item.name, item.display_name) || '--',
        label: item.name || '--',
        key: toMonitorIdString(item.id),
        icon: item.icon,
        count: item.instance_count || 0,
        children: [],
      })
    );
  };

  const updateTree = () => {
    getObjects('update');
  };

  return (
    <div className={`${viewStyle.view} w-full`}>
      <ResizableSidebar collapseStorageKey="monitor.view.sidebarCollapsed">
        <div className={viewStyle.tree}>
          <TreeSelector
            data={treeData}
            defaultSelectedKey={defaultSelectObj as string}
            loading={treeLoading}
            onNodeSelect={handleObjectChange}
          />
        </div>
      </ResizableSidebar>
      <div className={viewStyle.table}>
        {showTab && (
          <Segmented
            className="mb-[16px] shrink-0"
            options={tableOptions}
            value={displayType}
            onChange={onDisplayTypeChange}
          />
        )}
        {treeLoading ? (
          <div className="space-y-3 p-1" aria-busy="true" aria-label="loading">
            <div className="h-10 animate-neutral-pulse rounded-md bg-[var(--color-fill-2)]" />
            <div className="h-10 animate-neutral-pulse rounded-md bg-[var(--color-fill-2)]" />
            {Array.from({ length: 6 }).map((_, index) => (
              <div key={index} className="h-8 animate-neutral-pulse rounded-md bg-[var(--color-fill-1)]" />
            ))}
          </div>
        ) : treeLoadError ? (
          <Alert
            type="error"
            showIcon
            message={t('common.loadFailed')}
            action={(
              <Button size="small" onClick={() => void getObjects()}>
                {t('common.retry')}
              </Button>
            )}
          />
        ) : !objects.length ? (
          <StandardEmptyState
            fill
            description={t('monitor.views.noMonitorObject')}
          >
            <div className="mt-2 flex flex-col items-center gap-2">
              <span className="text-xs leading-4 text-[var(--color-text-3)]">
                {t('monitor.views.emptyObjectGuide')}
              </span>
              <GoToIntegrationButton variant="primary" />
            </div>
          </StandardEmptyState>
        ) : !activeObject ? (
          <StandardEmptyState fill description="请选择左侧监控对象" />
        ) : displayType === 'list' ? (
          <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
            <ViewList
              key={objectId}
              objects={objects}
              objectId={objectId}
              showTab={showTab}
              updateTree={updateTree}
            />
          </div>
        ) : (
          <ViewHive
            objects={objects}
            objectId={objectId}
            showTab={showTab}
          ></ViewHive>
        )}
      </div>
    </div>
  );
};
export default Integration;
