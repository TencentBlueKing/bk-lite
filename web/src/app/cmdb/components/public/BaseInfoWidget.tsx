'use client';

import React, { useEffect, useRef, useState } from 'react';
import { Button, Spin } from 'antd';
import { useTranslation } from '@/utils/i18n';
import CompactEmptyState from '@/components/compact-empty-state';
import { useModelApi, useInstanceApi } from '@/app/cmdb/api';
import { useCmdbUserList, useCommon } from '@/app/cmdb/context/common';
import { resolveCmdbInstUuid } from '@/app/cmdb/utils/instUuid';
import {
  buildCmdbDetailOpenHref,
  mergeCmdbOpenFields,
  modelOpenFieldsFromCatalog,
  readCmdbInstanceOpenFields,
  type CmdbDetailOpenFields,
} from '@/app/cmdb/utils/detailOpenHref';
import InfoList from '@/app/cmdb/(pages)/assetData/detail/baseInfo/list';
import type { AttrFieldType, InstDetail, UserItem } from '@/app/cmdb/types/assetManage';
import { publicWidgetErrorMessage } from './publicWidgetError';

export interface BaseInfoWidgetProps {
  instUuid: string;
  onHeaderAction?: (action: React.ReactNode) => void;
}

const BaseInfoWidget = ({ instUuid, onHeaderAction }: BaseInfoWidgetProps) => {
  const { t } = useTranslation();
  const { getModelAttrGroupsFullInfo } = useModelApi();
  const { getInstanceDetail } = useInstanceApi();
  const apisRef = useRef({ getInstanceDetail, getModelAttrGroupsFullInfo });
  apisRef.current = { getInstanceDetail, getModelAttrGroupsFullInfo };
  const userList: UserItem[] = useCmdbUserList();
  const modelList = useCommon()?.modelList;
  const uuid = resolveCmdbInstUuid(instUuid) || '';
  const [propertyList, setPropertyList] = useState<AttrFieldType[]>([]);
  const [instDetail, setInstDetail] = useState<InstDetail>({});
  const [modelMeta, setModelMeta] = useState<CmdbDetailOpenFields>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {
    let cancelled = false;
    if (!uuid) {
      setLoading(false);
      setError(t('common.loadFailed'));
      return;
    }
    setLoading(true);
    setError(null);
    setInstDetail({});
    setModelMeta({});
    const { getInstanceDetail: fetchDetail, getModelAttrGroupsFullInfo: fetchGroups } =
      apisRef.current;
    fetchDetail(uuid)
      .then(async (detail: InstDetail) => {
        const modelId = String(detail?.model_id || '');
        const groups = modelId
          ? await fetchGroups(modelId)
          : { groups: [] };
        if (cancelled) return;
        const modelName = groups && typeof groups === 'object' && 'model_name' in groups
          && typeof groups.model_name === 'string'
          ? groups.model_name.trim()
          : '';
        setInstDetail(detail);
        setModelMeta({ modelName });
        setPropertyList(groups.groups || []);
      })
      .catch((requestError) => {
        if (!cancelled) {
          setError(
            publicWidgetErrorMessage(
              requestError,
              t,
              'Model.publicWidgetNotFound',
            ),
          );
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [reloadKey, uuid]);

  const instanceFields = readCmdbInstanceOpenFields(instDetail);
  const openHref = buildCmdbDetailOpenHref(
    'baseInfo',
    uuid,
    mergeCmdbOpenFields(
      instanceFields,
      modelMeta,
      modelOpenFieldsFromCatalog(modelList, instanceFields.modelId || ''),
    ),
  );
  const openLink = !onHeaderAction && openHref ? (
    <div className="flex shrink-0 justify-end">
      <Button type="link" href={openHref} target="_blank" rel="noopener noreferrer">
        {t('Model.openInCmdb')}
      </Button>
    </div>
  ) : null;

  useEffect(() => {
    if (!onHeaderAction) return;
    if (!openHref) {
      onHeaderAction(null);
      return;
    }
    onHeaderAction(
      <Button type="link" href={openHref} target="_blank" rel="noopener noreferrer">
        {t('Model.openInCmdb')}
      </Button>,
    );
    return () => {
      onHeaderAction(null);
    };
  }, [onHeaderAction, openHref, t]);

  let body: React.ReactNode;
  if (loading) {
    body = (
      <div className="flex min-h-[280px] items-center justify-center">
        <Spin />
      </div>
    );
  } else if (error) {
    body = (
      <div className="flex min-h-[280px] flex-col items-center justify-center gap-3">
        <CompactEmptyState description={error} />
        <Button onClick={() => setReloadKey((current) => current + 1)}>
          {t('common.retry')}
        </Button>
      </div>
    );
  } else if (!propertyList.length && !Object.keys(instDetail).length) {
    body = (
      <div className="flex min-h-[280px] items-center justify-center">
        <CompactEmptyState description={t('common.noData')} />
      </div>
    );
  } else {
    body = (
      <InfoList
        readOnly
        instDetail={instDetail}
        propertyList={propertyList}
        userList={userList}
      />
    );
  }

  return (
    <div className="flex min-h-0 min-w-0 w-full flex-col gap-3">
      {openLink}
      {body}
    </div>
  );
};

export default BaseInfoWidget;
