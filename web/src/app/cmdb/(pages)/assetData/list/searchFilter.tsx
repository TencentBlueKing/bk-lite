import React, { useState, useEffect, useMemo } from 'react';
import type { CheckboxProps, SelectProps } from 'antd';
import searchFilterStyle from './searchFilter.module.scss';
import EllipsisWithTooltip from '@/components/ellipsis-with-tooltip';
import GroupTreeSelector from '@/components/group-tree-select';
import { Select, InputNumber, Checkbox, DatePicker, message, Tooltip } from 'antd';
import KeywordSearch from '@/components/keyword-search';
import { SearchOutlined } from '@ant-design/icons';
import { UserItem } from '@/app/cmdb/types/assetManage';
import { useTranslation } from '@/utils/i18n';
import { SearchFilterProps } from '@/app/cmdb/types/assetData';
import { useAssetDataStore, type FilterItem } from '@/app/cmdb/store';
import { getTagOptions } from '@/app/cmdb/utils/fieldUtils';
import {
  buildCloudRegionQueryCondition,
  isCloudRegionAttr,
  toCloudSelectValue,
} from '@/app/cmdb/utils/cloudRegion';
import { cloudRegionOptions } from '@/app/cmdb/components/cloudRegionOptions';
import { visibleSearchableFilterAttrs } from '../searchFilterAttrs';
import {
  applyMultiIpPaste,
  collectMultiIpSearchNotices,
  isMultiIpSearchAttr,
  parseMultiIpSearchInput,
  resolveMultiIpSearch,
} from './multiIpSearch';
import dayjs from 'dayjs';
import customParseFormat from 'dayjs/plugin/customParseFormat';

dayjs.extend(customParseFormat);

export function toTagSearchCondition(
  field: string,
  selectedValues: string[],
): { field: string; type: 'list_any[]'; value: string[]; accurate: true } {
  return {
    field,
    type: 'list_any[]',
    value: selectedValues,
    accurate: true,
  };
}

const TEXT_VALUE_FLEX = 'value w-60 min-w-[120px] max-w-60 shrink';
const MULTI_IP_VALUE_FLEX = 'value w-[300px] min-w-[160px] max-w-[300px] shrink';
const TIME_VALUE_FLEX = 'value w-[360px] min-w-[320px] max-w-[360px] shrink';
const TAG_VALUE_FLEX = 'value w-[260px] min-w-[160px] max-w-[260px] shrink';

function valueClass(allowShrink: boolean, fixedClassName: string, flexClassName: string) {
  return allowShrink ? flexClassName : fixedClassName;
}

const SearchFilter: React.FC<SearchFilterProps> = ({
  attrList,
  userList,
  proxyOptions,
  showExactSearch = true,
  displayFieldKeys,
  allowShrink = false,
  syncSearchAttr = true,
  onSearch,
}) => {
  const searchAttr_store = useAssetDataStore((state) => state.searchAttr);
  const [searchAttr, setSearchAttr] = useState<string>("");
  const [searchValue, setSearchValue] = useState<any>('');
  const [isExactSearch, setIsExactSearch] = useState<boolean>(false);
  const { t } = useTranslation();
  const { RangePicker } = DatePicker;

  const notifyMultiIpParse = (
    resolution: ReturnType<typeof resolveMultiIpSearch>,
  ) => {
    collectMultiIpSearchNotices(resolution).forEach((notice) => {
      message.warning(t(notice.id, undefined, notice.values));
    });
  };

  // 空间不足时缩写精确匹配
  const [isCompact, setIsCompact] = useState<boolean>(false);

  // 列表头记住当前字段。关联弹窗不读这份缓存，避免把列表字段拉进来。
  useEffect(() => {
    if (!syncSearchAttr) return;
    if (searchAttr_store !== searchAttr) {
      setSearchAttr(searchAttr_store);
    }
  }, [syncSearchAttr, searchAttr_store, searchAttr]);

  const searchableAttrs = useMemo(
    () => visibleSearchableFilterAttrs(attrList, displayFieldKeys),
    [attrList, displayFieldKeys],
  );

  useEffect(() => {
    if (!searchableAttrs.length) return;
    if (searchableAttrs.some((attr) => attr.attr_id === searchAttr)) return;
    const nextAttr = searchableAttrs[0].attr_id;
    setSearchAttr(nextAttr);
    if (!syncSearchAttr) return;
    useAssetDataStore.setState((state) => ({
      ...state,
      searchAttr: nextAttr,
    }));
  }, [searchAttr, searchableAttrs, syncSearchAttr]);

  // 关联弹窗的外置复选框仍按视口宽度缩写。
  useEffect(() => {
    if (allowShrink) return;
    if (typeof window === 'undefined') return;
    const mediaQuery = window.matchMedia('(max-width: 1430px)');
    const updateCompact = () => setIsCompact(mediaQuery.matches);
    updateCompact();
    mediaQuery.addEventListener('change', updateCompact);
    return () => mediaQuery.removeEventListener('change', updateCompact);
  }, [allowShrink]);

  const onSearchValueChange = (value: any, isExact?: boolean) => {
    setSearchValue(value);
    if (isMultiIpSearchAttr(searchAttr)) {
      const resolution = resolveMultiIpSearch(searchAttr, value, isExact);
      notifyMultiIpParse(resolution);
      if (resolution.action === 'reject') return;
      onSearch(resolution.condition as FilterItem, value);
      return;
    }
    const selectedAttr = attrList.find((attr) => attr.attr_id === searchAttr);
    let condition: any = {
      field: searchAttr,
      type: selectedAttr?.attr_type,
      value,
    };
    // 排除布尔类型的false || 多选框没选时的空数组
      if (
        (!value && value !== false && value !== 0) ||
      (Array.isArray(value) && !value.length) ||
      (selectedAttr?.attr_type === 'time' && !(value?.[0] && value?.[1]))
      ) {
      // condition 为 null 时，传递字段信息用于删除对应筛选项
        condition = { field: searchAttr } as any;
      } else if (isCloudRegionAttr(selectedAttr?.attr_id)) {
        const cloudCondition = buildCloudRegionQueryCondition(searchAttr, value);
        if (!cloudCondition) {
          condition = { field: searchAttr } as any;
        } else {
          condition = cloudCondition;
        }
      } else {
        switch (selectedAttr?.attr_type) {
          case 'enum':
            condition.type = 'list_any[]';
            condition.value = Array.isArray(value) ? value : [value];
            break;
          case 'str':
            condition.type = isExact ? 'str=' : 'str*';
            break;
          case 'user':
            condition.type = 'list[]';
            condition.value = Array.isArray(value) ? value : [value];
            break;
          case 'int':
            condition.type = 'int=';
            condition.value = +condition.value;
            break;
          case 'organization':
            condition.type = 'list[]';
            break;
          case 'tag':
            condition = toTagSearchCondition(
              searchAttr,
              Array.isArray(value) ? value : value ? [value] : [],
            );
            break;
          case 'time':
            delete condition.value;
            condition.start = value.at(0);
            condition.end = value.at(-1);
            break;
        }
      }
    onSearch(condition, value);
  };

  const applySearchValue = (value: unknown) => {
    onSearchValueChange(value, isExactSearch);
  };

  const onSearchAttrChange = (attr: string) => {
    setSearchValue('');
    if (syncSearchAttr) {
      useAssetDataStore.setState((state) => ({
        ...state,
        searchAttr: attr,
      }));
    }
    setSearchAttr(attr);
  };

  const onExactSearchChange: CheckboxProps['onChange'] = (e) => {
    const checked = e.target.checked;
    setIsExactSearch(checked);
    if (!syncSearchAttr) return;
    useAssetDataStore.setState((state) => ({
      ...state,
      case_sensitive: checked,
    }));
  };

  const selectedAttr = attrList.find((attr) => attr.attr_id === searchAttr);
  const multipleIps = isMultiIpSearchAttr(searchAttr) && parseMultiIpSearchInput(searchValue).ips.length > 1;
  const showToolbarExact = allowShrink && showExactSearch && selectedAttr?.attr_type === 'str' && !isCloudRegionAttr(searchAttr);

  const multipleProps: SelectProps = {
    mode: 'multiple',
    allowClear: true,
    showSearch: true,
    className: valueClass(allowShrink, 'value min-w-[200px]', TEXT_VALUE_FLEX),
    value: Array.isArray(searchValue) ? searchValue : searchValue ? [searchValue] : [],
    onChange: applySearchValue,
    onClear: () => applySearchValue([]),
    maxTagCount: allowShrink ? 'responsive' : 2,
    maxTagPlaceholder: (omitted) => `+${omitted.length}`,
  };

  const singleProps: SelectProps = {
    allowClear: true,
    className: valueClass(allowShrink, 'value w-60', TEXT_VALUE_FLEX),
    value: searchValue,
    onChange: applySearchValue,
    onClear: () => applySearchValue(''),
  };

  const renderSearchInput = () => {
    // 特殊处理-主机的云区域为下拉选项
    if (isCloudRegionAttr(selectedAttr?.attr_id) && proxyOptions.length) {
      return (
        <Select
          {...singleProps}
          placeholder={t('common.selectTip')}
          showSearch
          value={toCloudSelectValue(searchValue)}
        >
          {cloudRegionOptions(proxyOptions)}
        </Select>
      );
    }
    switch (selectedAttr?.attr_type) {
      case 'user':
        return (
          // 筛选项搜索框中，用户字段为多选
          <Select
            {...multipleProps}
            filterOption={(input, opt: any) => {
              if (typeof opt?.children?.props?.text === 'string') {
                return opt?.children?.props?.text
                  ?.toLowerCase()
                  .includes(input.toLowerCase());
              }
              return true;
            }}
          >
            {userList.map((opt: UserItem) => (
              <Select.Option key={opt.id} value={opt.id}>
                <EllipsisWithTooltip
                  text={`${opt.display_name}(${opt.username})`}
                  className="whitespace-nowrap overflow-hidden text-ellipsis break-all"
                />
              </Select.Option>
            ))}
          </Select>
        );
      case 'enum':
        const enumOpts = Array.isArray(selectedAttr.option) ? selectedAttr.option : [];
        const isMultipleEnum = selectedAttr.enum_select_mode === 'multiple';
        return (
          <Select
            {...(isMultipleEnum ? multipleProps : singleProps)}
            showSearch
            filterOption={(input, opt) => {
              const label: unknown = opt?.children;
              return typeof label !== 'string' || label.toLowerCase().includes(input.toLowerCase());
            }}
          >
            {enumOpts.map((opt) => (
              <Select.Option key={opt.id} value={opt.id}>
                {opt.name}
              </Select.Option>
            ))}
          </Select>
        );
      case 'tag':
        return (
          <Select
            {...multipleProps}
            className={valueClass(allowShrink, 'value min-w-[260px]', TAG_VALUE_FLEX)}
            options={getTagOptions(selectedAttr)}
          />
        );
      case 'bool':
        return (
          <Select {...singleProps}>
            {[
              { id: true, name: 'Yes' },
              { id: false, name: 'No' },
            ].map((opt) => (
              <Select.Option key={opt.id.toString()} value={opt.id}>
                {opt.name}
              </Select.Option>
            ))}
          </Select>
        );
      case 'organization':
        return (
          <GroupTreeSelector
            style={allowShrink ? { width: 200, minWidth: 140, maxWidth: 200, flex: '0 1 200px' } : { width: 200 }}
            value={searchValue}
            onChange={applySearchValue}
          />
        );
      case 'time':
        // 将字符串数组转换为 dayjs 对象数组，用于 RangePicker
        const getTimeValue = () => {
          if (!searchValue || !Array.isArray(searchValue)) {
            return [null, null];
          }
          // 如果已经是 dayjs 对象，直接使用
          if (searchValue[0] && typeof searchValue[0].isValid === 'function') {
            return [searchValue[0], searchValue[1] || null];
          }
          // 如果是字符串，转换为 dayjs 对象
          const start = searchValue[0] ? dayjs(searchValue[0], 'YYYY-MM-DD HH:mm', true) : null;
          const end = searchValue[1] ? dayjs(searchValue[1], 'YYYY-MM-DD HH:mm', true) : null;
          // 如果严格模式解析失败，尝试自动解析
          return [
            start && start.isValid() ? start : (searchValue[0] ? dayjs(searchValue[0]) : null),
            end && end.isValid() ? end : (searchValue[1] ? dayjs(searchValue[1]) : null),
          ];
        };
        return (
          <RangePicker
            allowClear
            className={valueClass(allowShrink, 'w-[320px]', TIME_VALUE_FLEX)}
            showTime={{ format: 'HH:mm' }}
            format="YYYY-MM-DD HH:mm"
            value={getTimeValue() as any}
            onChange={(value, dateString) => {
              onSearchValueChange(dateString, isExactSearch);
            }}
          />
        );
      case 'int':
        return (
          <InputNumber
            className={valueClass(allowShrink, 'value w-60', TEXT_VALUE_FLEX)}
            value={searchValue}
            onChange={(val) => {
              setSearchValue(val);
              if (val === undefined || val === null) {
                onSearchValueChange('', isExactSearch);
              }
            }}
            onKeyDown={(e) => {
              if (e.key === 'Enter') {
                onSearchValueChange(searchValue, isExactSearch);
              }
            }}
            suffix={(
              <button
                type="button"
                aria-label={t('common.search')}
                className="inline-flex cursor-pointer items-center border-0 bg-transparent p-0 text-[var(--color-text-3)] hover:text-[var(--color-primary)]"
                onMouseDown={(event) => event.preventDefault()}
                onClick={() => onSearchValueChange(searchValue, isExactSearch)}
              >
                <SearchOutlined aria-hidden="true" />
              </button>
            )}
          />
        );
      default: {
        const multiIp = isMultiIpSearchAttr(searchAttr);
        return (
          <KeywordSearch
            allowClear
            className={valueClass(
              allowShrink,
              multiIp ? 'value w-[300px]' : 'value w-60 shrink-0',
              multiIp && showToolbarExact ? MULTI_IP_VALUE_FLEX : TEXT_VALUE_FLEX,
            )}
            value={searchValue}
            placeholder={multiIp ? t('FilterBar.multiIpPlaceholder') : t('common.searchKeywordPlaceholder')}
            aria-label={multiIp ? t('FilterBar.multiIpPlaceholder') : t('common.searchKeywordPlaceholder')}
            onChange={(e) => setSearchValue(e.target.value)}
            onPaste={(e) => {
              if (!multiIp) return;
              e.preventDefault();
              const current = String(searchValue ?? '');
              const start = e.currentTarget.selectionStart ?? current.length;
              const end = e.currentTarget.selectionEnd ?? current.length;
              setSearchValue(
                applyMultiIpPaste(
                  current,
                  e.clipboardData.getData('text'),
                  start,
                  end,
                ),
              );
            }}
            onSearch={(value) => onSearchValueChange(value, isExactSearch)}
          />
        );
      }
    }
  };

  const rootClassName = allowShrink
    ? `${searchFilterStyle.searchFilter} flex min-w-0 shrink items-center gap-2 ${searchFilterStyle.toolbarSearch}`
    : `${searchFilterStyle.searchFilter} flex shrink-0 items-center`;
  const joinedClassName = allowShrink
    ? `${searchFilterStyle.joinedSearch} flex min-w-0 shrink items-center`
    : `${searchFilterStyle.joinedSearch} flex shrink-0 items-center`;

  return (
    <div
      data-toolbar-cluster={allowShrink ? 'true' : undefined}
      className={rootClassName}
    >
      <div
        data-toolbar-cluster={allowShrink ? 'true' : undefined}
        className={joinedClassName}
      >
        <Select
          className={`${searchFilterStyle.attrList} w-[120px] min-w-[120px] max-w-[120px] shrink-0`}
          value={searchAttr}
          popupMatchSelectWidth={false}
          onChange={onSearchAttrChange}
        >
          {searchableAttrs.map((attr) => (
            <Select.Option key={attr.attr_id} value={attr.attr_id}>
              {attr.attr_name}
            </Select.Option>
          ))}
        </Select>
        {renderSearchInput()}
      </div>
      {showToolbarExact && (
        <Checkbox
          className="shrink-0"
          aria-label={t('Model.isExactSearch')}
          disabled={multipleIps}
          checked={multipleIps || isExactSearch}
          onChange={onExactSearchChange}
        >
          <span className="@max-[1280px]/asset-toolbar:hidden">{t('Model.isExactSearch')}</span>
          <span className="hidden @max-[1280px]/asset-toolbar:inline">{t('Model.isExactSearch_abbreviation')}</span>
        </Checkbox>
      )}
      {!allowShrink && showExactSearch && searchAttr !== 'tag' && (
        <Tooltip trigger={['hover', 'focus']} title={isCompact ? t('Model.isExactSearch') : undefined}>
          <span className="shrink-0">
            <Checkbox checked={isExactSearch} onChange={onExactSearchChange}>
              {isCompact ? t('Model.isExactSearch_abbreviation') : t('Model.isExactSearch')}
            </Checkbox>
          </span>
        </Tooltip>
      )}
    </div>
  );
};

export default SearchFilter;
