'use client';
import React, { useEffect, useState } from 'react';
import Masonry from 'react-masonry-css';
import assetsOverviewStyle from './index.module.scss';
import useApiClient from '@/utils/request';
import { useTranslation } from '@/utils/i18n';
import { GroupItem, ModelItem } from '@/app/cmdb/types/assetManage';
import { deepClone } from '@/app/cmdb/utils/common';
import { useScreenAwareRouter } from '@/console-layout';
import ModelIcon from '@/app/cmdb/components/model-icon';
import { Alert, Button, Skeleton } from 'antd';
import KeywordSearch from '@/components/keyword-search';
import StandardEmptyState from '@/components/standard-empty-state';
import EllipsisWithTooltip from '@/components/ellipsis-with-tooltip';
import { useClassificationApi, useInstanceApi } from '@/app/cmdb/api';
import { useCommon } from '@/app/cmdb/context/common';

const AssetsOverview: React.FC = () => {
  const { isLoading } = useApiClient();
  const { t } = useTranslation();
  const router = useScreenAwareRouter();
  const commonContext = useCommon();
  const modelListFromContext = commonContext?.modelList || [];
  const [loading, setLoading] = useState<boolean>(false);
  const [overViewList, setOverViewList] = useState<GroupItem[]>([]);
  const [allOverViewList, setAllOverViewList] = useState<GroupItem[]>([]);
  const [loadError, setLoadError] = useState(false);
  const [searchActive, setSearchActive] = useState(false);

  const { getClassificationList } = useClassificationApi();
  const { getModelInstanceCount } = useInstanceApi();

  useEffect(() => {
    if (isLoading || modelListFromContext.length === 0) return;
    fetchAssetsOverviewList();
  }, [isLoading, modelListFromContext]);

  const breakpointColumnsObj = {
    default: 6,
    1600: 5,
    1300: 4,
    1000: 3,
    700: 2,
    500: 1,
  };

  const handleSearch = (value: string) => {
    const keyword = value.trim().toLowerCase();
    if (!keyword) {
      setSearchActive(false);
      setOverViewList(allOverViewList);
      return;
    }
    setSearchActive(true);

    const list = allOverViewList.filter((item) =>
      item.list.find((tex) =>
        tex.model_name.toLowerCase().includes(keyword)
      )
    );
    setOverViewList(list);
  };

  const linkToDetial = (item: ModelItem) => {
    const params = new URLSearchParams({
      modelId: item.model_id,
      classificationId: item.classification_id,
    }).toString();
    router.push(`/cmdb/assetData?${params}`);
  };

  const fetchAssetsOverviewList = async () => {
    setLoading(true);
    setLoadError(false);
    try {
      const [groupData, instCount] = await Promise.all([
        getClassificationList(),
        getModelInstanceCount(),
      ]);

      const groups = deepClone(groupData).map((item: GroupItem) => ({
        ...item,
        list: [],
      }));

      modelListFromContext.forEach((modelItem: ModelItem) => {
        const target = groups.find(
          (item: GroupItem) =>
            item.classification_id === modelItem.classification_id
        );
        if (target) {
          modelItem.count = instCount[modelItem.model_id] || 0;
          target.list.push(modelItem);
        }
      });

      setOverViewList(groups);
      setAllOverViewList(groups);
    } catch (error) {
      console.error(error);
      setLoadError(true);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className={assetsOverviewStyle.assetsOverview}>
      <div className="flex h-full min-h-0 flex-col overflow-hidden">
        <div className="mb-3 flex justify-end">
          <KeywordSearch
            allowClear
            className="w-80 max-w-full"
            placeholder={t('Model.searchModelPlaceholder')}
            aria-label={t('Model.searchModelPlaceholder')}
            onSearch={handleSearch}
          />
        </div>
        {loadError ? (
          <Alert
            type="error"
            showIcon
            message={t('common.loadFailed')}
            action={(
              <Button size="small" onClick={() => void fetchAssetsOverviewList()}>
                {t('common.retry')}
              </Button>
            )}
          />
        ) : loading ? (
          <div className={assetsOverviewStyle.skeletonGrid} aria-label={t('common.loading')}>
            {Array.from({ length: 6 }, (_, index) => (
              <section key={index} className={assetsOverviewStyle.card}>
                <Skeleton active title paragraph={{ rows: 5 }} className="p-4" />
              </section>
            ))}
          </div>
        ) : overViewList.length ? (
          <Masonry
            breakpointCols={breakpointColumnsObj}
            className={assetsOverviewStyle['my-masonry-grid']}
            columnClassName="my-masonry-grid_column"
          >
            {overViewList.map((item) => (
              <section
                key={item.classification_id}
                className={assetsOverviewStyle.card}
              >
                <EllipsisWithTooltip
                  text={item.classification_name}
                  className={assetsOverviewStyle.title}
                />
                <ul className={assetsOverviewStyle.list}>
                  {item.list.map((sec) => (
                    <li key={sec.model_id}>
                      <button
                        type="button"
                        className={assetsOverviewStyle.listItem}
                        onClick={() => linkToDetial(sec)}
                      >
                        <div className={assetsOverviewStyle.leftSide}>
                          <span
                            className={assetsOverviewStyle.modelIcon}
                            aria-hidden="true"
                          >
                            <ModelIcon
                              icon={sec.icn}
                              modelId={sec.model_id}
                              alt=""
                              width={18}
                              height={18}
                            />
                          </span>
                          <EllipsisWithTooltip
                            text={sec.model_name}
                            className={assetsOverviewStyle.modelName}
                          />
                        </div>
                        <span className={assetsOverviewStyle.countGroup}>
                          <span
                            className={`${assetsOverviewStyle.rightSide} ${
                              Number(sec.count) > 0
                                ? assetsOverviewStyle.activeCount
                                : ''
                            }`}
                          >
                            {sec.count}
                          </span>
                        </span>
                      </button>
                    </li>
                  ))}
                </ul>
              </section>
            ))}
          </Masonry>
        ) : (
          <StandardEmptyState fill description={searchActive ? t('Model.noMatchingModels') : t('common.noData')} />
        )}
      </div>
    </div>
  );
};

export default AssetsOverview;
