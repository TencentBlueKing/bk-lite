'use client';

import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { message, Select } from 'antd';
import { useTranslation } from '@/utils/i18n';
import { useInstanceApi } from '@/app/cmdb/api';
import { useCommon } from '@/app/cmdb/context/common';
import { useUserInfoContext } from '@/context/userInfo';
import type { ModelItem } from '@/app/cmdb/types/assetManage';
import { resolveCmdbInstUuid } from '@/app/cmdb/utils/instUuid';
import type { RackRoomMode, ViewFocus, ViewType } from '../viewTypes';
import { viewAllowsMultiSelect } from '../viewEligibility';
import { readViewRecent } from '../viewMemory';
import {
  mergeRackRoomGroups,
  rackGroupsToSelectOptions,
  type RackPickerRoomGroup,
} from '../rackPickerGroups';
import { NODE_LIMIT } from '@/app/cmdb/(pages)/assetData/detail/relationships/networkTopo/constants';

const SEARCH_PAGE_SIZE = 20;
const SEARCH_DEBOUNCE_MS = 300;
const SELECT_SCROLL_LOAD_OFFSET = 24;

export interface ViewInstancePickerProps {
  viewType: ViewType;
  mode?: RackRoomMode;
  eligibleModelIds: string[];
  focus: ViewFocus | null;
  focuses?: ViewFocus[];
  onFocusChange: (focus: ViewFocus | null) => void;
  onFocusesChange?: (focuses: ViewFocus[]) => void;
}

interface InstanceOption {
  inst_uuid: string;
  inst_name: string;
  model_id: string;
}

interface InstancePage {
  options: InstanceOption[];
  rooms: RackPickerRoomGroup[];
  page: number;
  total: number;
}

const emptyPage: InstancePage = { options: [], rooms: [], page: 1, total: 0 };

const toOptions = (item: Partial<InstanceOption>, modelId: string): InstanceOption[] => {
  const uuid = resolveCmdbInstUuid(item.inst_uuid);
  if (!uuid) return [];
  return [{ inst_uuid: uuid, inst_name: item.inst_name || uuid, model_id: modelId }];
};

const appendOptions = (prev: InstanceOption[], next: InstanceOption[]) => {
  const seen = new Set(prev.map((item) => item.inst_uuid));
  return [...prev, ...next.filter((item) => !seen.has(item.inst_uuid))];
};

const ViewInstancePicker: React.FC<ViewInstancePickerProps> = ({
  viewType,
  mode,
  eligibleModelIds,
  focus,
  focuses,
  onFocusChange,
  onFocusesChange,
}) => {
  const { t } = useTranslation();
  const { searchInstances, getRacksGroupedByRoom } = useInstanceApi();
  const common = useCommon();
  const { userId } = useUserInfoContext();
  const modelList: ModelItem[] = common?.modelList ?? [];
  const allowMultiple = viewAllowsMultiSelect(viewType, mode);
  const allowCrossModel = viewType === 'network';
  const groupByRoom = viewType === 'rack-room' && mode === 'rack';
  const selectedFocuses = useMemo(() => {
    if (focuses?.length) return focuses;
    return focus ? [focus] : [];
  }, [focuses, focus]);

  const [selectedModelId, setSelectedModelId] = useState<string | undefined>(
    focus?.model_id
  );
  const [selectedModelIds, setSelectedModelIds] = useState<string[]>([]);
  const [instances, setInstances] = useState(emptyPage);
  const { options: instanceOptions, rooms: roomGroups } = instances;
  const [loading, setLoading] = useState(false);
  const [instanceKeyword, setInstanceKeyword] = useState('');
  const [dropdownOpen, setDropdownOpen] = useState(false);

  const debounceRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const searchSeqRef = useRef(0);
  // 接口对象每次渲染都可能变化，避免下拉打开时重复请求。
  const api = useRef({ searchInstances, getRacksGroupedByRoom });
  api.current = { searchInstances, getRacksGroupedByRoom };
  const loadedQueryRef = useRef<string | null>(null);

  const models = useMemo(() => {
    const byId = new Map<string, ModelItem>();
    for (const model of modelList) {
      if (!byId.has(model.model_id)) byId.set(model.model_id, model);
    }
    return byId;
  }, [modelList]);

  const modelOptions = useMemo(
    () => eligibleModelIds.map((value) => ({
      value,
      label: models.get(value)?.model_name || value,
    })),
    [eligibleModelIds, models]
  );

  const recentItems = useMemo(() => {
    if (typeof window === 'undefined' || !userId) return [];
    if (!allowCrossModel && !selectedModelId) return [];
    const recent = readViewRecent(window.localStorage, userId, viewType);
    return recent.filter((item) => {
      if (allowCrossModel) {
        return selectedModelIds.includes(item.model_id);
      }
      if (item.model_id !== selectedModelId) return false;
      if (viewType === 'rack-room' && mode && item.mode && item.mode !== mode) {
        return false;
      }
      return true;
    });
    // Re-read when focus changes so newly pushed recent appears.
     
  }, [
    userId,
    viewType,
    selectedModelId,
    selectedModelIds,
    allowCrossModel,
    mode,
    focus?.inst_uuid,
    focus?.model_id,
  ]);

  useEffect(() => {
    if (allowCrossModel) return;
    if (focus?.model_id && eligibleModelIds.includes(focus.model_id)) {
      setSelectedModelId(focus.model_id);
      return;
    }
    if (selectedModelId && eligibleModelIds.includes(selectedModelId)) {
      return;
    }
    setSelectedModelId(eligibleModelIds[0]);
  }, [allowCrossModel, focus?.model_id, eligibleModelIds, selectedModelId]);

  useEffect(() => {
    if (!allowCrossModel || !eligibleModelIds.length) return;
    const eligible = new Set(eligibleModelIds);
    const fromFocus = [...new Set(selectedFocuses.map((item) => item.model_id))]
      .filter((modelId) => eligible.has(modelId));
    setSelectedModelIds((prev) => {
      const kept = prev.filter((modelId) => eligible.has(modelId));
      const missing = fromFocus.filter((modelId) => !kept.includes(modelId));
      if (!missing.length && kept.length === prev.length) return prev;
      return [...kept, ...missing];
    });
  }, [allowCrossModel, eligibleModelIds, selectedFocuses]);

  const query = useMemo(() => {
    const ids = allowCrossModel ? selectedModelIds : selectedModelId ? [selectedModelId] : [];
    if (!ids.length) return null;
    return {
      ids,
      keyword: instanceKeyword,
      grouped: groupByRoom,
      key: `${[...ids].sort().join(',')}::${instanceKeyword}`,
    };
  }, [allowCrossModel, selectedModelId, selectedModelIds, instanceKeyword, groupByRoom]);

  const fetchInstances = useCallback(async (page: number) => {
    if (!query) return;
    const { ids, keyword, grouped, key } = query;
    const append = page > 1;
    const seq = ++searchSeqRef.current;
    setLoading(true);
    try {
      let options: InstanceOption[];
      let rooms: RackPickerRoomGroup[] = [];
      let total = 0;

      if (grouped) {
        const data = await api.current.getRacksGroupedByRoom({
          search: keyword,
          page,
          page_size: SEARCH_PAGE_SIZE,
        });
        if (seq !== searchSeqRef.current) return;
        const groups: Partial<RackPickerRoomGroup>[] = Array.isArray(data?.groups) ? data.groups : [];
        const normalized = groups.map((group) => ({
          room_uuid: group.room_uuid || null,
          room_name: group.room_name || '',
          racks: (Array.isArray(group.racks) ? group.racks : [])
            .flatMap((rack) => toOptions(rack, rack.model_id || ids[0])),
        }));
        rooms = normalized;
        options = normalized.flatMap((group) => group.racks);
        total = Number(data?.count);
      } else {
        const load = (model_id: string) => api.current.searchInstances({
          model_id,
          query_list: keyword ? [{ field: 'inst_name', type: 'str*', value: keyword }] : [],
          page,
          page_size: SEARCH_PAGE_SIZE,
          order: '',
          role: '',
          case_sensitive: false,
        });
        const pages = ids.length === 1 ? [await load(ids[0])] : await Promise.all(ids.map(load));
        if (seq !== searchSeqRef.current) return;
        options = pages.flatMap((data, index) => {
          total += Number(data?.count) || 0;
          const items: Partial<InstanceOption>[] = Array.isArray(data?.insts) ? data.insts : [];
          return items.flatMap((item) => toOptions(item, ids[index]));
        });
      }

      // 分组接口按机房分页，其余接口按实例分页。
      const count = grouped ? rooms.length : options.length;
      setInstances((prev) => ({
        options: append ? appendOptions(prev.options, options) : options,
        rooms: grouped ? mergeRackRoomGroups(prev.rooms, rooms, append) : [],
        page,
        total: total || (append ? prev.total : count),
      }));
      if (!append) loadedQueryRef.current = key;
    } catch {
      if (seq !== searchSeqRef.current || append) return;
      setInstances((prev) => ({ ...emptyPage, page: prev.page }));
      loadedQueryRef.current = null;
    } finally {
      if (seq === searchSeqRef.current) setLoading(false);
    }
  }, [query]);

  const resetInstanceList = (keyword = '') => {
    setInstances(emptyPage);
    setInstanceKeyword(keyword);
    loadedQueryRef.current = null;
  };

  useEffect(() => {
    if (!dropdownOpen || !query || loadedQueryRef.current === query.key) return;
    void fetchInstances(1);
  }, [dropdownOpen, query, fetchInstances]);

  useEffect(
    () => () => {
      if (debounceRef.current) clearTimeout(debounceRef.current);
    },
    []
  );

  const buildFocus = (
    modelId: string,
    instId: string,
    instName?: string
  ): ViewFocus => {
    const model = models.get(modelId);
    return {
      model_id: modelId,
      inst_uuid: instId,
      inst_name: instName,
      model_name: model?.model_name,
      icn: model?.icn,
      ...(viewType === 'rack-room' && mode ? { mode } : {}),
    };
  };

  const emitFocuses = (next: ViewFocus[]) => {
    if (onFocusesChange) {
      onFocusesChange(next);
      return;
    }
    onFocusChange(next[0] ?? null);
  };

  const handleModelChange = (modelId: string) => {
    resetInstanceList();
    setSelectedModelId(modelId);
    emitFocuses([]);
  };

  const handleModelsChange = (modelIds: string[]) => {
    resetInstanceList();
    setSelectedModelIds(modelIds);
    emitFocuses(selectedFocuses.filter((item) => modelIds.includes(item.model_id)));
  };

  const handleInstanceSearch = (value: string) => {
    if (debounceRef.current) clearTimeout(debounceRef.current);
    const keyword = value.trim();
    debounceRef.current = setTimeout(() => resetInstanceList(keyword), SEARCH_DEBOUNCE_MS);
  };

  const handleInstancePopupScroll = (event: React.UIEvent<HTMLDivElement>) => {
    if (!query || loading) return;
    const loaded = groupByRoom ? roomGroups.length : instanceOptions.length;
    if (loaded >= instances.total) return;
    const target = event.currentTarget;
    if (target.scrollTop + target.offsetHeight >= target.scrollHeight - SELECT_SCROLL_LOAD_OFFSET) {
      void fetchInstances(instances.page + 1);
    }
  };

  const handleDropdownVisibleChange = (open: boolean) => {
    setDropdownOpen(open);
    if (open) return;
    if (debounceRef.current) clearTimeout(debounceRef.current);
    if (instanceKeyword) resetInstanceList();
  };

  const handleInstanceChange = (value: string | string[] | undefined) => {
    const ids = Array.isArray(value) ? value.filter(Boolean) : value ? [value] : [];
    if (allowCrossModel && ids.length > NODE_LIMIT) {
      message.warning(t('Model.networkTopoNodeLimit'));
      return;
    }

    emitFocuses(ids.flatMap((id) => {
      const found = instanceOptions.find((item) => item.inst_uuid === id);
      const recent = recentItems.find((item) => item.inst_uuid === id);
      const selected = selectedFocuses.find((item) => item.inst_uuid === id);
      const modelId = allowCrossModel
        ? found?.model_id || recent?.model_id || selected?.model_id
        : selectedModelId;
      if (!modelId) return [];
      const name = found?.inst_name || recent?.inst_name || selected?.inst_name;
      return [buildFocus(modelId, id, name)];
    }));
  };

  const selectOptions = useMemo(() => {
    const optionLabel = (modelId: string, instName: string) => {
      if (!allowCrossModel) return instName;
      const modelName = models.get(modelId)?.model_name || modelId;
      return `${modelName} / ${instName}`;
    };

    if (groupByRoom) {
      return rackGroupsToSelectOptions({
        recent: recentItems,
        groups: roomGroups,
        selected: selectedFocuses.filter((item) => item.model_id === selectedModelId),
        keyword: instanceKeyword,
        recentLabel: t('ViewsHub.recent'),
        unassociatedLabel: t('ViewsHub.unassociatedRoom'),
        rackWithRoom: t('ViewsHub.rackWithRoom'),
      });
    }

    const groups: {
      label: string;
      options: { label: string; value: string }[];
    }[] = [];

    if (recentItems.length > 0 && !instanceKeyword) {
      groups.push({
        label: t('ViewsHub.recent'),
        options: recentItems.map((item) => ({
          label: optionLabel(item.model_id, item.inst_name || item.inst_uuid),
          value: item.inst_uuid,
        })),
      });
    }

    const recentIds = new Set(instanceKeyword ? [] : recentItems.map((item) => item.inst_uuid));
    const loadedIds = new Set(instanceOptions.map((item) => item.inst_uuid));
    const modelIds = allowCrossModel ? selectedModelIds : [selectedModelId];

    for (const modelId of modelIds) {
      const options = instanceOptions
        .filter((item) =>
          (!allowCrossModel || item.model_id === modelId) && !recentIds.has(item.inst_uuid)
        )
        .map((item) => ({
          label: optionLabel(item.model_id, item.inst_name),
          value: item.inst_uuid,
        }));

      for (const item of selectedFocuses) {
        if (item.model_id !== modelId || recentIds.has(item.inst_uuid) || loadedIds.has(item.inst_uuid)) {
          continue;
        }
        options.unshift({
          label: optionLabel(item.model_id, item.inst_name || item.inst_uuid),
          value: item.inst_uuid,
        });
      }
      if (allowCrossModel && !options.length) continue;
      const label = allowCrossModel && modelId
        ? models.get(modelId)?.model_name || modelId
        : t('ViewsHub.selectInstance');
      groups.push({ label, options });
    }

    return groups;
  }, [
    allowCrossModel,
    groupByRoom,
    roomGroups,
    recentItems,
    instanceOptions,
    selectedFocuses,
    selectedModelId,
    selectedModelIds,
    models,
    instanceKeyword,
    t,
  ]);

  const matchingFocuses = allowCrossModel
    ? selectedFocuses.filter((item) => selectedModelIds.includes(item.model_id))
    : selectedFocuses.filter((item) => item.model_id === selectedModelId);
  const selectValue = allowMultiple
    ? matchingFocuses.map((item) => item.inst_uuid)
    : matchingFocuses[0]?.inst_uuid;

  return (
    <div className="flex items-center gap-2 flex-wrap min-w-0">
      <Select
        className={allowCrossModel ? 'min-w-[220px] w-[360px]' : 'w-[180px]'}
        mode={allowCrossModel ? 'multiple' : undefined}
        maxTagCount={allowCrossModel ? 'responsive' : undefined}
        placeholder={
          allowCrossModel ? t('ViewsHub.selectModelMultiple') : t('ViewsHub.selectModel')
        }
        value={allowCrossModel ? selectedModelIds : selectedModelId}
        options={modelOptions}
        onChange={(value) => {
          if (allowCrossModel) {
            handleModelsChange((Array.isArray(value) ? value : []) as string[]);
            return;
          }
          handleModelChange(value as string);
        }}
        showSearch
        optionFilterProp="label"
        disabled={eligibleModelIds.length === 0}
      />
      <Select
        key={allowMultiple ? 'multi' : 'single'}
        className={allowMultiple ? 'min-w-[280px] w-[420px]' : 'min-w-[240px] w-[320px]'}
        placeholder={
          allowCrossModel
            ? t('ViewsHub.selectNetworkInstances')
            : groupByRoom
              ? t('ViewsHub.selectInstanceGrouped')
              : allowMultiple
                ? t('ViewsHub.selectInstanceMultiple')
                : t('ViewsHub.selectInstance')
        }
        mode={allowMultiple ? 'multiple' : undefined}
        maxTagCount={allowMultiple ? 'responsive' : undefined}
        value={selectValue}
        options={selectOptions}
        loading={loading}
        showSearch
        filterOption={false}
        optionLabelProp={groupByRoom ? 'selectedLabel' : 'label'}
        onSearch={handleInstanceSearch}
        onPopupScroll={handleInstancePopupScroll}
        onOpenChange={handleDropdownVisibleChange}
        allowClear
        disabled={allowCrossModel ? selectedModelIds.length === 0 : !selectedModelId}
        onChange={(value) => handleInstanceChange(value as string | string[] | undefined)}
        notFoundContent={loading ? null : undefined}
      />
    </div>
  );
};

export default ViewInstancePicker;
