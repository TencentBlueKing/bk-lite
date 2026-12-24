'use client';
import React, { useEffect, useState, useRef, useMemo } from 'react';
import assetSearchStyle from './index.module.scss';
import { useTranslation } from '@/utils/i18n';
import {
  ArrowLeftOutlined,
  ArrowRightOutlined,
  SearchOutlined,
} from '@ant-design/icons';
import { AttrFieldType, UserItem } from '@/app/cmdb/types/assetManage';
import {
  AssetListItem,
  SearchStatsResponse,
  SearchByModelResponse,
  TabJsxItem,
  ModelStat,
  InstDetailItem,
} from '@/app/cmdb/types/assetSearch';
import {
  Alert,
  Skeleton,
  Input,
  Tabs,
  Button,
  Pagination,
  Checkbox,
  message,
} from 'antd';
import StandardEmptyState from '@/components/standard-empty-state';
import ResizableSidebar from '@/components/resizable-sidebar';
import useApiClient from '@/utils/request';
import { useCommon, useCmdbUserList } from '@/app/cmdb/context/common';
import { deepClone, getFieldItem } from '@/app/cmdb/utils/common';
import {
  useChangeRecordApi,
  useClassificationApi,
  useModelApi,
  useInstanceApi,
} from '@/app/cmdb/api';
import TagCapsuleGroup from '@/components/tag-capsule-group';
import { normalizeTagValues } from '@/app/cmdb/utils/tag';
import { resolveCmdbInstUuid } from '@/app/cmdb/utils/instUuid';
import { applySameOriginNavigation, useScreenAwareRouter } from '@/console-layout';
import { useUserInfoContext } from '@/context/userInfo';
import dayjs from 'dayjs';
import AssetSearchLanding, {
  CategoryEntryItem,
  FollowedAssetViewItem,
  QuickTagItem,
  RecentChangeItem,
} from './landing';
import { useFollowedAssets } from '@/app/cmdb/hooks/useFollowedAssets';
import { resolveVisibleFollowedAssets } from '@/app/cmdb/utils/followedAssets';
import { getChangeOperationTone } from '@/app/cmdb/utils/assetSearchDisplay';
import {
  buildCategoryEntries,
  buildRecentChangeQuery,
  canLazyLoadRecentChanges,
  getRecentChangeMessage,
  getRecentChangeTarget,
  HIGH_RISK_CHANGE_TYPES,
  mergeRecentChangeRecords,
  type ChangeRecordSummary,
  type HighRiskChangeType,
  type RecentChangeFilter,
} from '@/app/cmdb/utils/assetSearchLandingData';
const { Search } = Input;

const RECENT_CHANGE_LIMIT = 10;
const FOLLOWED_ASSET_LIMIT = 12;

interface ChangeRecordListResponse {
  items: ChangeRecordSummary[];
  count: number;
}

interface FollowedAssetDetailResponse extends AssetListItem {
  inst_uuid: string;
  model_name?: string;
  inst_name?: string;
  ip_addr?: string;
  classification_id?: string;
  icn?: string;
  organization_display?: string;
}

const AssetSearchResultSkeleton = () => (
  <div className="flex h-full min-h-0 flex-col" aria-busy="true" aria-label="loading">
    <div className="flex h-11 shrink-0 items-center gap-6 border-b border-[var(--color-border-1)] px-3">
      <Skeleton.Input active size="small" className="!h-4 !w-28 !min-w-0" />
      <Skeleton.Input active size="small" className="!h-4 !w-20 !min-w-0" />
    </div>
    <div className="grid min-h-0 flex-1 grid-cols-[minmax(280px,0.9fr)_minmax(420px,1.5fr)] overflow-hidden">
      <div className="min-h-0 border-r border-[var(--color-border-1)] p-3">
        {Array.from({ length: 6 }, (_, index) => (
          <div key={index} className="border-b border-[var(--color-border-1)] px-2 py-3">
            <Skeleton.Input active size="small" className="!h-4 !w-36 !min-w-0" />
            <div className="mt-2 flex gap-3">
              <Skeleton.Input active size="small" className="!h-3 !w-24 !min-w-0" />
              <Skeleton.Input active size="small" className="!h-3 !w-32 !min-w-0" />
            </div>
          </div>
        ))}
      </div>
      <div className="min-h-0 p-4">
        <div className="flex items-center justify-between border-b border-[var(--color-border-1)] pb-3">
          <Skeleton.Input active size="small" className="!h-5 !w-44 !min-w-0" />
          <Skeleton.Button active size="small" className="!h-7 !w-16" />
        </div>
        <div className="grid grid-cols-2 gap-x-8 gap-y-5 pt-5">
          {Array.from({ length: 10 }, (_, index) => (
            <div key={index} className="flex items-center gap-3">
              <Skeleton.Input active size="small" className="!h-3 !w-20 !min-w-0" />
              <Skeleton.Input active size="small" className="!h-3 !w-32 !min-w-0" />
            </div>
          ))}
        </div>
      </div>
    </div>
  </div>
);

const AssetSearch = () => {
  const { t } = useTranslation();
  const { isLoading } = useApiClient();
  const router = useScreenAwareRouter();
  const commonContext = useCommon();
  const { username } = useUserInfoContext();

  const { getModelAttrList } = useModelApi();
  const {
    searchInstances,
    fulltextSearchStats,
    fulltextSearchByModel,
    getModelInstanceCount,
  } = useInstanceApi();
  const { getClassificationList } = useClassificationApi();
  const { getChangeRecords } = useChangeRecordApi();
  const {
    items: followedItems,
    loading: followedConfigLoading,
    refresh: refreshFollowedConfig,
    followAsset,
    unfollowAsset,
  } = useFollowedAssets();

  const userList: UserItem[] = useCmdbUserList();
  const modelList = commonContext?.modelList || [];
  const [propertyList, setPropertyList] = useState<AttrFieldType[]>([]);
  const [searchText, setSearchText] = useState<string>('');
  const [appliedSearch, setAppliedSearch] = useState<string>('');
  const [activeTab, setActiveTab] = useState<string>('');
  const [items, setItems] = useState<TabJsxItem[]>([]);
  const [showSearch, setShowSearch] = useState<boolean>(true);
  const [pageLoading, setPageLoading] = useState<boolean>(false);
  const [activeInstItem, setActiveInstItem] = useState<number>(-1);
  const [historyList, setHistoryList] = useState<string[]>([]);
  const [modelStats, setModelStats] = useState<ModelStat[]>([]);
  const [currentModelData, setCurrentModelData] = useState<AssetListItem[]>([]);
  const [currentPage, setCurrentPage] = useState<number>(1);
  const [pageSize, setPageSize] = useState<number>(10);
  const [totalCount, setTotalCount] = useState<number>(0);
  const [caseSensitive, setCaseSensitive] = useState<boolean>(false);
  const [landingLoading, setLandingLoading] = useState<boolean>(false);
  const [changesLoading, setChangesLoading] = useState<boolean>(false);
  const [changesLoadingMore, setChangesLoadingMore] = useState<boolean>(false);
  const [recentChangePage, setRecentChangePage] = useState<number>(1);
  const [recentChangeHasMore, setRecentChangeHasMore] = useState<boolean>(true);
  const [recentChangeResetKey, setRecentChangeResetKey] = useState<number>(0);
  const [followedLoading, setFollowedLoading] = useState<boolean>(false);
  const [recentChanges, setRecentChanges] = useState<RecentChangeItem[]>([]);
  const [recentChangeFilter, setRecentChangeFilter] = useState<RecentChangeFilter>('all');
  const [recentChangeLoadError, setRecentChangeLoadError] = useState(false);
  const [followedAssets, setFollowedAssets] = useState<FollowedAssetViewItem[]>([]);
  const [followedLoadError, setFollowedLoadError] = useState(false);
  const [searchError, setSearchError] = useState(false);
  const [categoryEntries, setCategoryEntries] = useState<CategoryEntryItem[]>([]);
  const [categoryLoadError, setCategoryLoadError] = useState(false);
  const recentChangesFetchingRef = useRef(false);
  const followedAssetsLoadedRef = useRef(false);

  useEffect(() => {
    if (isLoading || !modelList.length) return;
  }, [isLoading, modelList]);

  useEffect(() => {
    const histories = localStorage.getItem('assetSearchHistory');
    if (histories) setHistoryList(JSON.parse(histories));
  }, []);

  const quickTags: QuickTagItem[] = useMemo(() => [
    { key: 'prod', label: t('AssetSearch.quickTags.prod'), keyword: t('AssetSearch.quickTags.prod') },
    { key: 'core', label: t('AssetSearch.quickTags.core'), keyword: t('AssetSearch.quickTags.core') },
    { key: 'database', label: t('AssetSearch.quickTags.database'), keyword: t('AssetSearch.quickTags.database') },
    { key: 'middleware', label: t('AssetSearch.quickTags.middleware'), keyword: t('AssetSearch.quickTags.middleware') },
    { key: 'webApp', label: t('AssetSearch.quickTags.webApp'), keyword: t('AssetSearch.quickTags.webApp') },
    { key: 'network', label: t('AssetSearch.quickTags.network'), keyword: t('AssetSearch.quickTags.network') },
  ], [t]);

  useEffect(() => {
    if (isLoading || !modelList.length) return;
    void loadLandingData();
  }, [isLoading, modelList.length]);

  useEffect(() => {
    if (
      isLoading ||
      followedConfigLoading ||
      !modelList.length ||
      followedAssetsLoadedRef.current
    ) return;
    followedAssetsLoadedRef.current = true;
    void loadFollowedAssets(followedItems);
  }, [followedItems, followedConfigLoading, isLoading, modelList.length]);

  useEffect(() => {
    if (propertyList.length && currentModelData.length) {
      const tabJsx = getInstDetial(currentModelData, propertyList);
      setItems(tabJsx);
    }
  }, [propertyList, currentModelData, activeInstItem, activeTab]);

  const loadLandingData = async () => {
    setLandingLoading(true);
    await Promise.allSettled([
      loadRecentChanges({ filter: recentChangeFilter, page: 1, append: false }),
      loadCategoryEntries(),
    ]);
    setLandingLoading(false);
  };

  const mapRecentChangeRecord = (record: ChangeRecordSummary): RecentChangeItem => {
    const modelName =
      modelList.find((model) => model.model_id === record.model_id)?.model_name ||
      record.model_id ||
      '--';
    const operation = getChangeOperationTone(record.type);
    return {
      id: record.id ?? `${record.created_at || ''}-${getRecentChangeTarget(record)}`,
      operationLabelKey: operation.labelKey,
      operationTone: operation.tone,
      target: getRecentChangeTarget(record),
      message: getRecentChangeMessage(record),
      typeLabel: modelName,
      operator: record.operator || '--',
      time: record.created_at ? dayjs(record.created_at).format('YYYY-MM-DD HH:mm') : '--',
    };
  };

  const appendRecentChanges = (nextList: RecentChangeItem[], append: boolean) => {
    if (!append) {
      setRecentChanges(nextList);
      return;
    }
    setRecentChanges((prev) => {
      const seen = new Set(prev.map((item) => item.id));
      return [
        ...prev,
        ...nextList.filter((item) => {
          if (seen.has(item.id)) return false;
          seen.add(item.id);
          return true;
        }),
      ];
    });
  };

  const loadRecentChanges = async ({
    filter = recentChangeFilter,
    page = 1,
    append = false,
  }: {
    filter?: RecentChangeFilter;
    page?: number;
    append?: boolean;
  } = {}) => {
    if (recentChangesFetchingRef.current) return;
    recentChangesFetchingRef.current = true;
    if (append) {
      setChangesLoadingMore(true);
    } else {
      setChangesLoading(true);
      setRecentChangeLoadError(false);
    }
    try {
      const operator = username || '';
      const { records, hasMore } = filter === 'highRisk'
        ? await (async () => {
          const responses = await Promise.all(
            HIGH_RISK_CHANGE_TYPES.map((type: HighRiskChangeType) =>
              getChangeRecords(
                buildRecentChangeQuery(filter, operator, type, RECENT_CHANGE_LIMIT, 1)
              ) as Promise<ChangeRecordListResponse>
            )
          );
          return {
            records: mergeRecentChangeRecords(
              responses.flatMap((response) => response.items),
              RECENT_CHANGE_LIMIT
            ),
            hasMore: false,
          };
        })()
        : await (async () => {
          const response = await getChangeRecords(
            buildRecentChangeQuery(filter, operator, undefined, RECENT_CHANGE_LIMIT, page)
          ) as ChangeRecordListResponse;
          const records = response.items.slice(0, RECENT_CHANGE_LIMIT);
          return {
            records,
            hasMore: page * RECENT_CHANGE_LIMIT < response.count,
          };
        })();
      const list: RecentChangeItem[] = records.map(mapRecentChangeRecord);
      appendRecentChanges(list, append);
      setRecentChangePage(page);
      setRecentChangeHasMore(canLazyLoadRecentChanges(filter) && hasMore);
      if (!append) setRecentChangeLoadError(false);
    } catch {
      if (!append) {
        setRecentChanges([]);
        setRecentChangeLoadError(true);
      }
      setRecentChangeHasMore(false);
    } finally {
      setChangesLoading(false);
      setChangesLoadingMore(false);
      recentChangesFetchingRef.current = false;
    }
  };

  const loadFollowedAssets = async (sourceItems = followedItems) => {
    setFollowedLoading(true);
    setFollowedLoadError(false);
    try {
      const resolvedAssets = await resolveVisibleFollowedAssets<FollowedAssetDetailResponse>(
        sourceItems,
        async (modelId, instanceUuids) => {
          const response = await searchInstances({
            model_id: modelId,
            query_list: [{ field: 'inst_uuid', type: 'str[]', value: instanceUuids }],
            page: 1,
            page_size: instanceUuids.length,
          }) as { insts?: FollowedAssetDetailResponse[] };
          return response.insts || [];
        },
        FOLLOWED_ASSET_LIMIT
      );
      const modelById = new Map(
        modelList.map((modelItem) => [modelItem.model_id, modelItem])
      );
      setFollowedAssets(
        resolvedAssets.map(({ item, detail }) => {
          const model = modelById.get(item.model_id) || modelById.get(detail.model_id);
          const modelId = item.model_id;
          return {
            key: `${modelId}-${item.inst_uuid}`,
            inst_uuid: item.inst_uuid,
            model_id: modelId,
            model_name: model?.model_name || detail.model_name || modelId,
            inst_name: detail.inst_name || detail.ip_addr || String(item.inst_uuid),
            classification_id: model?.classification_id || detail.classification_id || '',
            icn: model?.icn || detail.icn || '',
            organization: detail.organization_display || (Array.isArray(detail.organization) ? detail.organization.join(' / ') : ''),
            followed: true,
          } as FollowedAssetViewItem;
        })
      );
      setFollowedLoadError(false);
    } catch {
      setFollowedAssets([]);
      setFollowedLoadError(true);
    } finally {
      setFollowedLoading(false);
    }
  };

  const loadCategoryEntries = async () => {
    setCategoryLoadError(false);
    try {
      const [groups, instCount] = await Promise.all([
        getClassificationList(),
        getModelInstanceCount(),
      ]);
      const entries = buildCategoryEntries({
        groups,
        modelList,
        instanceCount: instCount,
        limit: 6,
      });
      setCategoryEntries(entries);
    } catch {
      setCategoryEntries([]);
      setCategoryLoadError(true);
    }
  };

  const resetToLanding = () => {
    setSearchText('');
    setAppliedSearch('');
    setShowSearch(true);
    setModelStats([]);
    setCurrentModelData([]);
    setItems([]);
    setPropertyList([]);
    setActiveTab('');
    setActiveInstItem(-1);
    setCurrentPage(1);
    setTotalCount(0);
    setPageLoading(false);
    setSearchError(false);
  };

  const handleTextChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const nextSearchText = e.target.value;
    setSearchText(nextSearchText);
    if (!nextSearchText) {
      resetToLanding();
    }
  };

  const handleSearch = async (keyword?: string) => {
    const nextSearchText = typeof keyword === 'string' ? keyword : searchText;
    if (!nextSearchText) {
      resetToLanding();
      return;
    }
    setSearchText(nextSearchText);
    setAppliedSearch(nextSearchText);
    setShowSearch(false);
    setSearchError(false);

    const histories = deepClone(historyList);
    if (
      !histories.length ||
      (histories.length && !histories.includes(nextSearchText))
    ) {
      histories.push(nextSearchText);
    }
    localStorage.setItem('assetSearchHistory', JSON.stringify(histories));
    setHistoryList(histories);

    setPageLoading(true);
    try {
      const stats: SearchStatsResponse = await fulltextSearchStats({
        search: nextSearchText,
        case_sensitive: caseSensitive,
      });

      if (!stats.model_stats || stats.model_stats.length === 0) {
        setModelStats([]);
        setCurrentModelData([]);
        setItems([]);
        setPropertyList([]);
        setActiveTab('');
        setActiveInstItem(-1);
        setTotalCount(0);
        setCurrentPage(1);
        setPageLoading(false);
        return;
      }

      setModelStats(stats.model_stats);

      const firstModelId = stats.model_stats[0].model_id;
      setActiveTab(firstModelId);
      setCurrentPage(1);

      await loadModelData(
        firstModelId,
        1,
        pageSize,
        nextSearchText,
        stats.model_stats
      );
    } catch (error) {
      console.error('Search failed:', error);
      setModelStats([]);
      setCurrentModelData([]);
      setItems([]);
      setPropertyList([]);
      setActiveTab('');
      setActiveInstItem(-1);
      setTotalCount(0);
      setCurrentPage(1);
      setPageLoading(false);
      setSearchError(true);
    }
  };

  const loadModelData = async (
    modelId: string,
    page: number,
    size: number,
    keyword = appliedSearch,
    statsList: ModelStat[] = modelStats
  ) => {
    setPageLoading(true);
    setSearchError(false);
    try {
      const result: SearchByModelResponse = await fulltextSearchByModel({
        search: keyword,
        model_id: modelId,
        page: page,
        page_size: size,
        case_sensitive: caseSensitive,
        include_count: false,
      });

      setCurrentModelData(result.data || []);
      const statsCount = statsList.find((item) => item.model_id === modelId)?.count;
      setTotalCount(
        typeof result.total === 'number' ? result.total : statsCount || 0
      );

      const attrList = await getModelAttrList(modelId);
      setPropertyList(attrList);

      setActiveInstItem(result.data && result.data.length > 0 ? 0 : -1);
    } catch (error) {
      console.error('Load model data failed:', error);
      setCurrentModelData([]);
      setTotalCount(0);
      setActiveInstItem(-1);
      setSearchError(true);
    } finally {
      setPageLoading(false);
    }
  };

  const getInstDetial = (
    data: AssetListItem[],
    properties: AttrFieldType[]
  ) => {
    if (!data || data.length === 0) return [];

    const descItems: InstDetailItem[][] = data.map((desc: AssetListItem) => {
      const arr = Object.entries(desc)
        .map(([key, value]) => {
          return {
            key: key,
            label: properties.find((item) => item.attr_id === key)?.attr_name,
            children: value,
            id: resolveCmdbInstUuid(desc.inst_uuid) || '',
            inst_uuid: resolveCmdbInstUuid(desc.inst_uuid) || undefined,
          };
        })
        .filter((desc) => !!desc.label);
      return arr;
    });

    // 计算当前要显示的详情索引
    const detailIndex =
      activeInstItem >= 0 && activeInstItem < descItems.length
        ? activeInstItem
        : 0;
    const currentDetail =
      descItems.length > 0 ? descItems[detailIndex] || [] : [];

    const modelName =
      modelList.find((model) => model.model_id === activeTab)?.model_name ||
      activeTab;

    const result: TabJsxItem[] = [
      {
        key: activeTab,
        label: `${modelName}(${totalCount})`,
        children: (
          <div className={assetSearchStyle.searchResult}>
            <div className={assetSearchStyle.list}>
              <div style={{ flex: 1, overflow: 'auto' }}>
                {descItems.map((target: InstDetailItem[], index: number) => (
                  <button
                    type="button"
                    key={index}
                    className={`${assetSearchStyle.listItem} ${
                      index === activeInstItem ? assetSearchStyle.active : ''
                    }`}
                    onClick={() => checkInstDetail(index)}
                  >
                    <div className={assetSearchStyle.title}>{`${modelName} - ${
                      target.find(
                        (title: InstDetailItem) => title.key === 'inst_name'
                      )?.children || '--'
                    }`}</div>
                    <ul>
                      {target.map((list: InstDetailItem) => {
                        const fieldItem: any =
                          propertyList.find(
                            (property) => property.attr_id === list.key
                          ) || {};
                        const fieldVal: string =
                          getFieldItem({
                            fieldItem,
                            userList,
                            isEdit: false,
                            value: list.children,
                            hideUserAvatar: true,
                          }) || '--';
                        const isTagField = fieldItem.attr_type === 'tag';
                        const tagValues = isTagField ? normalizeTagValues(list.children) : [];
                        const isTagMatch = isTagField
                          ? tagValues.some((tag) => tag.includes(appliedSearch))
                          : false;
                        const isStrField =
                          typeof fieldVal === 'string' &&
                          fieldVal.includes(appliedSearch);
                        return isStrField ||
                          isTagMatch ||
                          ['inst_name', 'organization'].includes(list.key) ? (
                          <li key={list.key}>
                            <span>{list.label}</span>：
                            <span
                              className={
                                isStrField ? 'text-[var(--color-primary)]' : ''
                              }
                            >
                              {isTagField ? <TagCapsuleGroup value={tagValues} maxVisible={2} compact /> : fieldVal}
                            </span>
                          </li>
                          ) : null;
                      })}
                    </ul>
                  </button>
                ))}
              </div>
              {totalCount > 0 && (
                <div
                  style={{
                    padding: '12px 16px',
                    borderTop: '1px solid var(--color-border-2)',
                    flexShrink: 0,
                    display: 'flex',
                    justifyContent: 'flex-end',
                  }}
                >
                  <Pagination
                    current={currentPage}
                    pageSize={pageSize}
                    total={totalCount}
                    onChange={handlePageChange}
                    showSizeChanger
                    showTotal={(total) =>
                      `${t('common.total')} ${total} ${t('common.items')}`
                    }
                    pageSizeOptions={[10, 20, 50, 100]}
                  />
                </div>
              )}
            </div>
            <ResizableSidebar
              placement="end"
              collapsible={false}
              storageKey="cmdb.assetSearch.detail.width"
              defaultWidth={400}
              minWidth={280}
              maxWidth={640}
            >
            <div className={assetSearchStyle.detail}>
              <div className={assetSearchStyle.detailTile}>
                <div className={assetSearchStyle.title}>{`${modelName} - ${
                  currentDetail.find(
                    (title: InstDetailItem) => title.key === 'inst_name'
                  )?.children || '--'
                }`}</div>
                <Button
                  type="link"
                  iconPosition="end"
                  icon={<ArrowRightOutlined />}
                  onClick={linkToDetail}
                >
                  {t('seeMore')}
                </Button>
              </div>
              <ul>
                {currentDetail.map((list: InstDetailItem) => {
                  const fieldItem: any =
                    propertyList.find(
                      (property) => property.attr_id === list.key
                    ) || {};
                  const fieldVal: string =
                    getFieldItem({
                      fieldItem,
                      userList,
                      isEdit: false,
                      value: list.children,
                      hideUserAvatar: true,
                    }) || '--';
                  const isTagField = fieldItem.attr_type === 'tag';
                  const tagValues = isTagField ? normalizeTagValues(list.children) : [];
                  const isStrField =
                    typeof fieldVal === 'string' &&
                    fieldVal.includes(appliedSearch);
                  return (
                    <li
                      key={list.key}
                      className={assetSearchStyle.detailListItem}
                    >
                      <span className={assetSearchStyle.listItemLabel}>
                        <span
                          className={assetSearchStyle.label}
                          title={list.label}
                        >
                          {list.label}
                        </span>
                        <span className={assetSearchStyle.labelColon}>：</span>
                      </span>
                      {isTagField ? (
                        <span className={assetSearchStyle.listItemTagValue}>
                          <TagCapsuleGroup value={tagValues} maxVisible={2} compact />
                        </span>
                      ) : (
                        <span
                          title={fieldVal}
                          className={`${
                            isStrField ? 'text-[var(--color-primary)]' : ''
                          } ${assetSearchStyle.listItemValue}`}
                        >
                          {fieldVal}
                        </span>
                      )}
                    </li>
                  );
                })}
              </ul>
            </div>
            </ResizableSidebar>
          </div>
        ),
      },
    ];

    return result;
  };

  const getModelTabs = () => {
    return modelStats.map((stat) => {
      const modelName =
        modelList.find((model) => model.model_id === stat.model_id)
          ?.model_name || stat.model_id;

      const isActive = stat.model_id === activeTab;
      const content = isActive && items.length > 0 ? items[0].children : null;

      return {
        key: stat.model_id,
        label: `${modelName}(${stat.count})`,
        children: content,
      };
    });
  };

  const currentInstDetail = useMemo(() => {
    if (activeInstItem < 0 || !currentModelData[activeInstItem]) return [];
    const currentInst = currentModelData[activeInstItem];
    return Object.entries(currentInst)
      .map(([key, value]) => ({
        key: key,
        label: propertyList.find((item) => item.attr_id === key)?.attr_name,
        children: value,
        id: resolveCmdbInstUuid(currentInst.inst_uuid) || '',
        inst_uuid: resolveCmdbInstUuid(currentInst.inst_uuid) || undefined,
      }))
      .filter((desc) => !!desc.label);
  }, [activeInstItem, currentModelData, propertyList]);

  const linkToDetail = () => {
    if (currentInstDetail.length === 0) return;
    const instUuid = resolveCmdbInstUuid(
      currentInstDetail[0]?.inst_uuid || currentInstDetail[0]?.id
    );
    if (!instUuid) {
      message.warning('实例缺少合法 inst_uuid，请先完成 UUID 存量清洗');
      return;
    }
    const params: any = {
      icn: '',
      model_name:
        modelList.find((model) => model.model_id === activeTab)?.model_name ||
        '--',
      model_id: activeTab,
      classification_id: '',
      inst_uuid: instUuid,
      inst_name: currentInstDetail.find(
        (title: InstDetailItem) => title.key === 'inst_name'
      )?.children,
    };
    const queryString = new URLSearchParams(params).toString();
    const url = `/cmdb/assetData/detail/baseInfo?${queryString}`;
    applySameOriginNavigation(url, {
      currentSearch: window.location.search,
      preferNewTab: true,
    });
  };

  const onTabChange = async (key: string) => {
    setActiveTab(key);
    setCurrentPage(1);
    setActiveInstItem(-1);
    await loadModelData(key, 1, pageSize);
  };

  const checkInstDetail = (index: number) => {
    setActiveInstItem(index);
  };

  const handlePageChange = (page: number, size: number) => {
    setCurrentPage(page);
    setPageSize(size);
    setActiveInstItem(-1);
    loadModelData(activeTab, page, size);
  };

  const clearHistories = () => {
    localStorage.removeItem('assetSearchHistory');
    setHistoryList([]);
  };

  const handleQuickTagClick = (item: QuickTagItem) => {
    setSearchText(item.keyword || item.label);
  };

  const openFollowedAsset = (item: FollowedAssetViewItem) => {
    const instUuid = resolveCmdbInstUuid(item.inst_uuid);
    if (!instUuid) {
      message.warning('实例缺少合法 inst_uuid，请先完成 UUID 存量清洗');
      return;
    }
    const params: any = {
      icn: item.icn || '',
      model_name: item.model_name || '',
      model_id: item.model_id,
      classification_id: item.classification_id || '',
      inst_uuid: instUuid,
      inst_name: item.inst_name,
    };
    router.push(`/cmdb/assetData/detail/baseInfo?${new URLSearchParams(params).toString()}`);
  };

  const toggleFollowedAsset = async (item: FollowedAssetViewItem) => {
    if (item.followed === false) {
      await followAsset({ model_id: item.model_id, inst_uuid: item.inst_uuid });
      message.success(t('AssetSearch.followSuccess'));
      setFollowedAssets((prev) =>
        prev.map((asset) =>
          asset.key === item.key ? { ...asset, followed: true } : asset
        )
      );
      return;
    }

    await unfollowAsset(item.model_id, item.inst_uuid);
    message.success(t('AssetSearch.unfollowSuccess'));
    setFollowedAssets((prev) =>
      prev.map((asset) =>
        asset.key === item.key ? { ...asset, followed: false } : asset
      )
    );
  };

  const refreshFollowedAssets = async () => {
    const nextConfig = await refreshFollowedConfig();
    await loadFollowedAssets(nextConfig.items);
  };

  const handleRecentChangeFilterChange = (filter: RecentChangeFilter) => {
    setRecentChangeFilter(filter);
    setRecentChangePage(1);
    setRecentChangeHasMore(true);
    setRecentChangeResetKey((prev) => prev + 1);
    void loadRecentChanges({ filter, page: 1, append: false });
  };

  const refreshRecentChanges = () => {
    setRecentChangePage(1);
    setRecentChangeHasMore(true);
    setRecentChangeResetKey((prev) => prev + 1);
    void loadRecentChanges({ filter: recentChangeFilter, page: 1, append: false });
  };

  const loadMoreRecentChanges = () => {
    if (
      !canLazyLoadRecentChanges(recentChangeFilter) ||
      !recentChangeHasMore ||
      changesLoading ||
      changesLoadingMore
    ) return;
    void loadRecentChanges({
      filter: recentChangeFilter,
      page: recentChangePage + 1,
      append: true,
    });
  };

  const openCategory = (item: CategoryEntryItem) => {
    if (!item.target_model_id) {
      return;
    }
    const params = new URLSearchParams({
      modelId: item.target_model_id,
      classificationId: item.target_classification_id || item.classification_id || '',
    });
    router.push(`/cmdb/assetData?${params.toString()}`);
  };

  return (
    <div className={assetSearchStyle.assetSearch}>
        {showSearch ? (
          <AssetSearchLanding
            searchText={searchText}
            historyList={historyList}
            quickTags={quickTags}
            recentChanges={recentChanges}
            followedAssets={followedAssets}
            categoryEntries={categoryEntries}
            loading={landingLoading}
            changesLoading={changesLoading}
            followedLoading={followedLoading}
            recentChangeLoadError={recentChangeLoadError}
            followedLoadError={followedLoadError}
            categoryLoadError={categoryLoadError}
            caseSensitive={caseSensitive}
            recentChangeFilter={recentChangeFilter}
            recentChangeHasMore={recentChangeHasMore}
            recentChangeLoadingMore={changesLoadingMore}
            recentChangeResetKey={recentChangeResetKey}
            onSearchTextChange={setSearchText}
            onCaseSensitiveChange={setCaseSensitive}
            onSearch={() => void handleSearch()}
            onHistoryClick={(value) => void handleSearch(value)}
            onClearHistories={clearHistories}
            onClearHistoryItem={(index) => {
              const histories = deepClone(historyList);
              histories.splice(index, 1);
              setHistoryList(histories);
              localStorage.setItem('assetSearchHistory', JSON.stringify(histories));
            }}
            onQuickTagClick={handleQuickTagClick}
            onOpenAsset={openFollowedAsset}
            onToggleFollow={(item) => void toggleFollowedAsset(item)}
            onRefreshFollowedAssets={() => void refreshFollowedAssets()}
            onRetryFollowedAssets={() => void loadFollowedAssets()}
            onRetryCategoryEntries={() => void loadCategoryEntries()}
            onRetryRecentChanges={() => void loadRecentChanges({ filter: recentChangeFilter, page: 1, append: false })}
            onOpenCategory={openCategory}
            onViewAllChanges={() => router.push('/cmdb/assetManage/operationLog')}
            onRefreshRecentChanges={refreshRecentChanges}
            onLoadMoreRecentChanges={loadMoreRecentChanges}
            onRecentChangeFilterChange={handleRecentChangeFilterChange}
          />
        ) : (
          <div className={`${assetSearchStyle.searchDetail} flex h-full min-h-0 flex-col`}>
            <div className="mb-3 flex shrink-0 items-center justify-between gap-4 rounded-lg bg-[var(--color-bg)] p-3">
              <Button
                type="text"
                icon={<ArrowLeftOutlined />}
                onClick={resetToLanding}
              >
                {t('common.backToHome')}
              </Button>
              <div className="flex min-w-0 flex-1 flex-wrap items-center justify-end gap-2">
                <Search
                  className={`${assetSearchStyle.input} !w-80 max-w-full`}
                  value={searchText}
                  allowClear
                  placeholder={t('AssetSearch.heroPlaceholder')}
                  enterButton={(
                    <span className={assetSearchStyle.searchBtn}>
                      <SearchOutlined className="pr-[8px]" />
                      {t('common.search')}
                    </span>
                  )}
                  onChange={handleTextChange}
                  onSearch={() => void handleSearch()}
                />
                <div className="shrink-0 whitespace-nowrap rounded-md border border-[var(--color-border-2)] bg-[var(--color-bg)] px-3 py-1">
                  <Checkbox
                    checked={caseSensitive}
                    onChange={(e) => setCaseSensitive(e.target.checked)}
                  >
                    {t('FilterBar.exactMatch')}
                  </Checkbox>
                </div>
              </div>
            </div>
            <div className="min-h-0 flex-1 overflow-hidden rounded-lg bg-[var(--color-bg)] p-4">
              {pageLoading ? (
                <AssetSearchResultSkeleton />
              ) : searchError ? (
                <Alert
                  type="error"
                  showIcon
                  message={t('common.loadFailed')}
                  action={(
                    <Button size="small" onClick={() => void handleSearch()}>
                      {t('common.retry')}
                    </Button>
                  )}
                />
              ) : modelStats.length ? (
                <Tabs
                  className="flex h-full min-h-0 flex-col"
                  activeKey={activeTab}
                  items={getModelTabs()}
                  onChange={onTabChange}
                />
              ) : (
                <StandardEmptyState fill description={t('AssetSearch.noMatches')} />
              )}
            </div>
          </div>
        )}
    </div>
  );
};
export default AssetSearch;
