'use client';
import React, { useState, useCallback, useRef, useEffect } from 'react';
import { Select, Button, Card, Checkbox, DatePicker } from 'antd';
import { SearchOutlined } from '@ant-design/icons';
import dayjs, { type Dayjs } from 'dayjs';
import { useTranslation } from '@/utils/i18n';
import {
  SearchCombinationProps,
  FieldConfig,
  SearchFilters,
} from './types';
const { Option } = Select;
const { RangePicker } = DatePicker;

const tagParts = (tag: string) => {
  const separator = tag.indexOf(': ');
  if (separator < 0) {
    return null;
  }
  return {
    label: tag.slice(0, separator),
    value: tag.slice(separator + 2),
  };
};

const SearchCombination: React.FC<SearchCombinationProps> = ({
  className = '',
  onChange,
  fieldConfigs = [],
  fieldWidth = 120,
  selectWidth = 200,
}) => {
  const { t } = useTranslation();
  const [selectedField, setSelectedField] = useState<string>(
    fieldConfigs[0]?.name || ''
  );
  const [tags, setTags] = useState<string[]>([]);
  const [showEnumOptions, setShowEnumOptions] = useState(false);
  const [showBooleanOptions, setShowBooleanOptions] = useState(false);
  const [showRangeOptions, setShowRangeOptions] = useState(false);
  const [tempEnumValues, setTempEnumValues] = useState<string[]>([]);
  const [tempBooleanValue, setTempBooleanValue] = useState<string>('');
  const [tempSingleValue, setTempSingleValue] = useState('');
  const [tempRange, setTempRange] = useState<[Dayjs, Dayjs] | null>(null);
  const [inputValue, setInputValue] = useState('');
  const [isFocused, setIsFocused] = useState(false);
  const wrapperRef = useRef<HTMLDivElement>(null);
  const enumDropdownRef = useRef<HTMLDivElement>(null);
  const booleanDropdownRef = useRef<HTMLDivElement>(null);
  const rangeDropdownRef = useRef<HTMLDivElement>(null);
  const selectRef = useRef<any>(null);
  const isClearing = useRef(false);

  useEffect(() => {
    if (fieldConfigs && fieldConfigs.length > 0) {
      const initialTags: string[] = [];
      fieldConfigs.forEach((config) => {
        if (config.value) {
          if (config.lookup_expr === 'in' && Array.isArray(config.value)) {
            const displayNames = config.value
              .map(
                (id) => config.options?.find((opt) => opt.id === id)?.name || id
              )
              .join(', ');
            initialTags.push(`${config.label}: ${displayNames}`);
          } else if (config.lookup_expr === 'eq' && typeof config.value === 'string' && config.value) {
            const displayName = config.options?.find((opt) => opt.id === config.value)?.name || config.value;
            initialTags.push(`${config.label}: ${displayName}`);
          } else if (typeof config.value === 'string' && config.value) {
            initialTags.push(`${config.label}: ${config.value}`);
          }
        }
      });
      setTags(initialTags);
    }
  }, []);

  useEffect(() => {
    const handleClickOutside = (event: MouseEvent) => {
      const target = event.target as Node;
      const insidePanel = [enumDropdownRef, booleanDropdownRef, rangeDropdownRef].some((ref) =>
        ref.current?.contains(target)
      );
      const insideDatePanel = target instanceof Element && Boolean(target.closest('.ant-picker-dropdown'));
      if (
        wrapperRef.current &&
        !wrapperRef.current.contains(target) &&
        !insidePanel &&
        !insideDatePanel
      ) {
        setIsFocused(false);
        setShowEnumOptions(false);
        setShowBooleanOptions(false);
        setShowRangeOptions(false);
      }
    };

    document.addEventListener('mousedown', handleClickOutside);
    return () => {
      document.removeEventListener('mousedown', handleClickOutside);
    };
  }, []);

  const getFieldConfigs = useCallback((): FieldConfig[] => {
    return fieldConfigs;
  }, [fieldConfigs]);

  const currentFieldConfig = getFieldConfigs().find(
    (config) => config.name === selectedField
  );
  const isEnumField = currentFieldConfig?.lookup_expr === 'in';
  const isBooleanField = currentFieldConfig?.lookup_expr === 'bool';
  const isSingleChoice = currentFieldConfig?.lookup_expr === 'eq';
  const isRangeField = currentFieldConfig?.lookup_expr === 'range';
  const isExactField = currentFieldConfig?.lookup_expr === 'exact';
  const opensPanel = isEnumField || isBooleanField || isSingleChoice || isRangeField;

  const buildFiltersFromTags = useCallback(
    (nextTags: string[]) => {
      const filters: SearchFilters = {};
      nextTags.forEach((tag) => {
        const parts = tagParts(tag);
        if (!parts) return;
        const { label: fieldPart, value: valuePart } = parts;
        const fieldConfig = getFieldConfigs().find(
          (config) => config.label === fieldPart
        );
        if (!fieldConfig) return;
        const fieldName = fieldConfig.name;
        if (!filters[fieldName]) {
          filters[fieldName] = [];
        }
        if (fieldConfig.lookup_expr === 'in') {
          const displayNames = valuePart.split(', ');
          const ids = displayNames
            .map(
              (name: string) =>
                fieldConfig.options?.find(
                  (opt: { id: string; name: string }) => opt.name === name
                )?.id
            )
            .filter(Boolean) as string[];

          filters[fieldName].push({
            lookup_expr: 'in',
            value: ids,
          });
        } else if (fieldConfig.lookup_expr === 'bool') {
          const boolValue = valuePart === t('common.yes');
          filters[fieldName].push({
            lookup_expr: 'exact',
            value: boolValue,
          });
        } else if (fieldConfig.lookup_expr === 'eq') {
          const id = fieldConfig.options?.find((opt) => opt.name === valuePart)?.id || valuePart;
          filters[fieldName].push({
            lookup_expr: 'eq',
            value: id,
          });
        } else {
          filters[fieldName].push({
            lookup_expr: fieldConfig.lookup_expr,
            value: valuePart,
          });
        }
      });
      return filters;
    },
    [getFieldConfigs, t]
  );

  const closePanels = useCallback(() => {
    setShowEnumOptions(false);
    setShowBooleanOptions(false);
    setShowRangeOptions(false);
    setIsFocused(false);
    selectRef.current?.blur();
  }, []);

  const tagsWithoutField = useCallback((fieldLabel: string) => {
    return tags.filter((tag) => tagParts(tag)?.label !== fieldLabel);
  }, [tags]);

  const handleFieldChange = useCallback((value: string) => {
    setSelectedField(value);
    setShowEnumOptions(false);
    setShowBooleanOptions(false);
    setShowRangeOptions(false);
    setTempEnumValues([]);
    setTempBooleanValue('');
    setTempSingleValue('');
    setTempRange(null);
    setInputValue('');
    setTimeout(() => {
      selectRef.current?.focus();
    }, 0);
  }, []);

  const handleTagsChange = useCallback(
    (newTags: string[]) => {
      const formattedTags = newTags.map((tag) => {
        if (tag.includes(': ')) {
          return tag;
        }
        const fieldLabel = currentFieldConfig?.label || selectedField;
        return `${fieldLabel}: ${tag}`;
      });
      const uniqueTags = Array.from(new Set(formattedTags));
      setTags(uniqueTags);
      // 如果是清空操作且是枚举字段,保持下拉框打开
      if (uniqueTags.length === 0 && isEnumField && isClearing.current) {
        isClearing.current = false;
        setTimeout(() => {
          setShowEnumOptions(true);
          setIsFocused(true);
          selectRef.current?.focus();
        }, 0);
      }
      // 如果是清空操作且是布尔字段,保持下拉框打开
      if (uniqueTags.length === 0 && isBooleanField && isClearing.current) {
        isClearing.current = false;
        setTimeout(() => {
          setShowBooleanOptions(true);
          setIsFocused(true);
          selectRef.current?.focus();
        }, 0);
      }
      if (uniqueTags.length === 0 && (isSingleChoice || isRangeField) && isClearing.current) {
        isClearing.current = false;
        setTimeout(() => {
          if (isRangeField) {
            setShowRangeOptions(true);
          } else {
            setShowEnumOptions(true);
          }
          setIsFocused(true);
          selectRef.current?.focus();
        }, 0);
      }
      onChange?.(buildFiltersFromTags(uniqueTags));
    },
    [buildFiltersFromTags, selectedField, onChange, currentFieldConfig, isEnumField, isBooleanField, isSingleChoice, isRangeField]
  );

  const handleEnumConfirm = useCallback(() => {
    if (tempEnumValues.length === 0) {
      setShowEnumOptions(false);
      setIsFocused(false);
      selectRef.current?.blur();
      return;
    }
    const fieldLabel = currentFieldConfig?.label || selectedField;
    const selectedOptions = tempEnumValues
      .map(
        (val: string) =>
          currentFieldConfig?.options?.find(
            (opt: { id: string; name: string }) => opt.id === val
          )?.name
      )
      .filter(Boolean)
      .join(', ');
    const newTag = `${fieldLabel}: ${selectedOptions}`;
    const newTags = [...tags, newTag];
    handleTagsChange(newTags);
    setTempEnumValues([]);
    setShowEnumOptions(false);
    setIsFocused(false);
    selectRef.current?.blur();
  }, [
    tempEnumValues,
    currentFieldConfig,
    selectedField,
    tags,
    handleTagsChange,
  ]);

  const handleEnumCancel = useCallback(() => {
    setTempEnumValues([]);
    setShowEnumOptions(false);
    setIsFocused(false);
    selectRef.current?.blur();
  }, []);

  const handleBooleanConfirm = useCallback(() => {
    if (!tempBooleanValue) {
      setShowBooleanOptions(false);
      setIsFocused(false);
      selectRef.current?.blur();
      return;
    }
    const fieldLabel = currentFieldConfig?.label || selectedField;
    const displayValue =
      tempBooleanValue === 'true' ? t('common.yes') : t('common.no');
    const newTag = `${fieldLabel}: ${displayValue}`;
    const newTags = [...tags, newTag];
    handleTagsChange(newTags);
    setTempBooleanValue('');
    setShowBooleanOptions(false);
    setIsFocused(false);
    selectRef.current?.blur();
  }, [
    tempBooleanValue,
    currentFieldConfig,
    selectedField,
    tags,
    handleTagsChange,
    t,
  ]);

  const handleBooleanCancel = useCallback(() => {
    setTempBooleanValue('');
    setShowBooleanOptions(false);
    setIsFocused(false);
    selectRef.current?.blur();
  }, []);

  const handleSingleConfirm = useCallback(() => {
    const fieldLabel = currentFieldConfig?.label || selectedField;
    if (!tempSingleValue) {
      closePanels();
      return;
    }
    const displayName = currentFieldConfig?.options?.find((opt) => opt.id === tempSingleValue)?.name || tempSingleValue;
    handleTagsChange([...tagsWithoutField(fieldLabel), `${fieldLabel}: ${displayName}`]);
    setTempSingleValue('');
    closePanels();
  }, [closePanels, currentFieldConfig, handleTagsChange, selectedField, tagsWithoutField, tempSingleValue]);

  const applyRange = useCallback((next: [Dayjs, Dayjs] | null) => {
    const fieldLabel = currentFieldConfig?.label || selectedField;
    const kept = tagsWithoutField(fieldLabel);
    const nextTags = next
      ? [...kept, `${fieldLabel}: ${next[0].format('YYYY-MM-DD')} ~ ${next[1].format('YYYY-MM-DD')}`]
      : kept;
    if (nextTags.join('\n') !== tags.join('\n')) {
      handleTagsChange(nextTags);
    }
    setTempRange(null);
    closePanels();
  }, [closePanels, currentFieldConfig, handleTagsChange, selectedField, tags, tagsWithoutField]);

  const handleSelectFocus = useCallback(() => {
    setIsFocused(true);
    const label = currentFieldConfig?.label || '';
    const current = tags.map(tagParts).find((parts) => parts?.label === label);
    if (isRangeField) {
      const [start, end] = (current?.value || '').split(' ~ ');
      const from = dayjs(start);
      const to = dayjs(end);
      setTempRange(start && end && from.isValid() && to.isValid() ? [from, to] : null);
      setShowRangeOptions(true);
      setShowEnumOptions(false);
      setShowBooleanOptions(false);
      return;
    }
    if (isEnumField || isSingleChoice) {
      if (isSingleChoice) {
        setTempSingleValue(currentFieldConfig?.options?.find((opt) => opt.name === current?.value)?.id || '');
      }
      setShowEnumOptions(true);
      setShowBooleanOptions(false);
      setShowRangeOptions(false);
      return;
    }
    if (isBooleanField) {
      setShowBooleanOptions(true);
      setShowEnumOptions(false);
      setShowRangeOptions(false);
    }
  }, [currentFieldConfig, isBooleanField, isEnumField, isRangeField, isSingleChoice, tags]);

  const handleSelectBlur = useCallback((e: React.FocusEvent) => {
    const relatedTarget = e.relatedTarget as Node;
    const inside = (ref: React.RefObject<HTMLDivElement | null>) =>
      Boolean(ref.current && relatedTarget && ref.current.contains(relatedTarget));
    if (inside(enumDropdownRef) || inside(booleanDropdownRef) || inside(rangeDropdownRef)) {
      return;
    }
    const active = document.activeElement;
    if (
      !enumDropdownRef.current?.contains(active) &&
      !booleanDropdownRef.current?.contains(active) &&
      !rangeDropdownRef.current?.contains(active)
    ) {
      setIsFocused(false);
    }
  }, []);

  const handleCustomTagRender = useCallback((value: string) => {
    if (!value) {
      return '';
    }
    return value;
  }, []);

  const handleConfirm = useCallback(() => {
    if (isEnumField) {
      handleEnumConfirm();
      return;
    }
    if (isSingleChoice) {
      handleSingleConfirm();
      return;
    }
    handleBooleanConfirm();
  }, [handleBooleanConfirm, handleEnumConfirm, handleSingleConfirm, isEnumField, isSingleChoice]);

  const handleCancel = useCallback(() => {
    if (isEnumField) {
      handleEnumCancel();
      return;
    }
    if (isSingleChoice) {
      setTempSingleValue('');
      closePanels();
      return;
    }
    handleBooleanCancel();
  }, [closePanels, handleBooleanCancel, handleEnumCancel, isEnumField, isSingleChoice]);

  const handleSearchSubmit = useCallback(() => {
    if (opensPanel) {
      onChange?.(buildFiltersFromTags(tags));
      return;
    }

    const trimmedValue = inputValue.trim();
    if (!trimmedValue) {
      return;
    }

    const fieldLabel = currentFieldConfig?.label || selectedField;
    const kept = isExactField ? tagsWithoutField(fieldLabel) : tags;
    handleTagsChange([...kept, `${fieldLabel}: ${trimmedValue}`]);
    setInputValue('');
    selectRef.current?.blur();
  }, [
    buildFiltersFromTags,
    currentFieldConfig,
    handleTagsChange,
    inputValue,
    isExactField,
    onChange,
    opensPanel,
    selectedField,
    tags,
    tagsWithoutField,
  ]);

  const optionsDropdown = (
    <Card
      size="small"
      variant="borderless"
      style={{
        marginTop: 4,
      }}
      styles={{ body: { padding: 8 } }}
      onMouseDown={(e) => {
        e.preventDefault();
      }}
    >
      <div style={{ marginBottom: 12, maxHeight: 400, overflow: 'auto' }}>
        {currentFieldConfig?.options?.map(
          (option: { id: string; name: string }) => (
            <div
              key={option.id}
              style={{
                display: 'flex',
                alignItems: 'center',
                padding: '4px 6px',
                cursor: 'pointer',
                borderRadius: '4px',
              }}
              className="enum-option-item"
              onClick={() => {
                if (isEnumField) {
                  if (tempEnumValues.includes(option.id)) {
                    setTempEnumValues(
                      tempEnumValues.filter((val) => val !== option.id)
                    );
                    return;
                  }
                  setTempEnumValues([...tempEnumValues, option.id]);
                  return;
                }
                if (isSingleChoice) {
                  setTempSingleValue(option.id);
                  return;
                }
                setTempBooleanValue(option.id);
              }}
            >
              <Checkbox
                checked={
                  isEnumField
                    ? tempEnumValues.includes(option.id)
                    : isSingleChoice
                      ? tempSingleValue === option.id
                      : tempBooleanValue === option.id
                }
                style={{ marginRight: '8px' }}
              />
              <span style={{ fontSize: '12px' }}>{option.name}</span>
            </div>
          )
        )}
      </div>

      <div
        style={{
          borderTop: '1px solid var(--color-border-1)',
          paddingTop: '8px',
          display: 'flex',
          justifyContent: 'flex-end',
          gap: '8px',
        }}
      >
        <Button
          size="small"
          onClick={handleCancel}
          style={{ minWidth: '60px' }}
        >
          {t('common.cancel')}
        </Button>
        <Button
          type="primary"
          size="small"
          onClick={handleConfirm}
          style={{ minWidth: '60px' }}
        >
          {t('common.confirm')}
        </Button>
      </div>
    </Card>
  );

  const rangeDropdown = (
    <div
      className="mt-1 rounded-md border border-(--color-border-1) bg-(--color-bg-1) p-2 shadow-md"
      onMouseDown={(event) => event.preventDefault()}
    >
      <RangePicker
        open={showRangeOptions}
        allowClear
        className="w-60"
        value={tempRange}
        onCalendarChange={(dates) => {
          if (dates?.[0] && dates[1]) {
            setTempRange([dates[0], dates[1]]);
          }
        }}
        onChange={(next) => {
          if (next?.[0] && next[1]) {
            applyRange([next[0], next[1]]);
            return;
          }
          if (!next) {
            applyRange(null);
          }
        }}
        onOpenChange={() => undefined}
      />
    </div>
  );

  return (
    <>
      <style>
        {`
          .search-combination-base {
            position: relative;
            display: inline-block;
          }

          .search-combination-wrapper {
            position: relative;
            z-index: 99;
          }

          .search-combination-controls {
            display: flex;
            height: 32px;
          }

          .search-combination-middle {
            border-radius: 0 !important;
          }

          .search-combination-middle .ant-select-selector {
            border-radius: 0 !important;
          }

          .search-combination-search-button {
            border-top-left-radius: 0 !important;
            border-bottom-left-radius: 0 !important;
            height: 32px;
            padding-inline: 12px;
          }

          .search-combination-wrapper .search-combination-left .ant-select-selector {
            border-top-right-radius: 0 !important;
            border-bottom-right-radius: 0 !important;
          }

          .search-combination-right-wrapper {
            position: absolute;
            top: 0;
            z-index: 99;
          }

          .search-combination-wrapper .search-combination-right .ant-select-selector {
            border-top-left-radius: 0 !important;
            border-bottom-left-radius: 0 !important;
            max-height: 200px;
            overflow-y: auto;
          }

          .enum-options-dropdown {
            position: absolute;
            top: 100%;
            left: 0;
            z-index: 99;
            margin-top: 4px;
          }

          .enum-option-item:hover {
            background-color: var(--color-fill-2) !important;
          }

          .enum-options-dropdown .ant-card-body {
            position: fixed;
            background-color: var(--color-bg-1);
            min-width: 200px;
            box-shadow: rgba(0, 0, 0, 0.08) 0px 6px 16px 0px, rgba(0, 0, 0, 0.12) 0px 3px 6px -4px, rgba(0, 0, 0, 0.05) 0px 9px 28px 8px;
          }
        `}
      </style>
      <div
        className={`search-combination-base ${className}`}
        style={{
          width: fieldWidth + selectWidth + 68,
          height: 32,
        }}
      >
        <div className="search-combination-wrapper" ref={wrapperRef}>
          <div className="search-combination-controls">
            <Select
              style={{ width: fieldWidth }}
              value={selectedField}
              onChange={handleFieldChange}
              className="search-combination-left"
              showSearch
              allowClear={false}
              optionFilterProp="children"
              filterOption={(input, option) =>
                (option?.children as any)
                  ?.toLowerCase()
                  .includes(input.toLowerCase())
              }
            >
              {getFieldConfigs().map((option) => (
                <Option key={option.name} value={option.name}>
                  {option.label}
                </Option>
              ))}
            </Select>

            <div
              className="search-combination-right-wrapper"
              style={{ left: fieldWidth }}
            >
              <div className="search-combination-controls">
                <Select
                  ref={selectRef}
                  mode="tags"
                  allowClear
                  style={{ width: selectWidth }}
                  placeholder={opensPanel ? t('common.select') : t('common.searchKeywordPlaceholder')}
                  value={tags}
                  searchValue={inputValue}
                  onSearch={setInputValue}
                  onChange={handleTagsChange}
                  onMouseDown={handleSelectFocus}
                  onFocus={handleSelectFocus}
                  onBlur={handleSelectBlur}
                  onClear={() => {
                    setInputValue('');
                    if (opensPanel) {
                      isClearing.current = true;
                    }
                  }}
                  onInputKeyDown={(e) => {
                    if (e.key === 'Enter') {
                      e.preventDefault();
                      handleSearchSubmit();
                      return;
                    }

                    if (opensPanel) {
                      if (e.key !== 'Backspace' && e.key !== 'Delete') {
                        e.preventDefault();
                      }
                    }
                  }}
                  suffixIcon={null}
                  open={false}
                  tokenSeparators={isEnumField ? [] : [',']}
                  className="search-combination-right search-combination-middle"
                  tagRender={({ value, onClose }) => {
                    if (!value) {
                      return <span style={{ display: 'none' }}></span>;
                    }
                    const currentIndex = tags.indexOf(value);
                    if (!isFocused && tags.length > 1) {
                      if (currentIndex === 0) {
                      } else if (currentIndex === 1) {
                        return (
                          <span
                            style={{
                              display: 'inline-flex',
                              alignItems: 'center',
                              padding: '2px 8px',
                              background: 'var(--color-fill-2)',
                              borderRadius: '4px',
                              fontSize: '12px',
                              marginRight: '4px',
                              marginBottom: '2px',
                              color: 'var(--color-primary)',
                              fontWeight: 500,
                            }}
                          >
                            +{tags.length - 1}
                          </span>
                        );
                      } else {
                        return <span style={{ display: 'none' }}></span>;
                      }
                    }
                    const tagMaxWidth = String(value).includes(' ~ ') ? 240 : 125;
                    return (
                      <span
                        style={{
                          display: 'inline-flex',
                          alignItems: 'center',
                          padding: '2px 8px',
                          marginBottom: '2px',
                          background: 'var(--color-fill-2)',
                          borderRadius: '4px',
                          fontSize: '12px',
                          marginRight: '4px',
                          maxWidth: tagMaxWidth,
                        }}
                        title={handleCustomTagRender(value)}
                      >
                        <span
                          style={{
                            overflow: 'hidden',
                            textOverflow: 'ellipsis',
                            whiteSpace: 'nowrap',
                            maxWidth: tagMaxWidth,
                          }}
                        >
                          {handleCustomTagRender(value)}
                        </span>
                        <span
                          style={{
                            marginLeft: '4px',
                            cursor: 'pointer',
                            flexShrink: 0,
                          }}
                          onClick={onClose}
                        >
                          ×
                        </span>
                      </span>
                    );
                  }}
                />
                <Button
                  type="primary"
                  icon={<SearchOutlined />}
                  className="search-combination-search-button"
                  onClick={handleSearchSubmit}
                >
                  {t('common.search')}
                </Button>
              </div>
              {(showEnumOptions && (isEnumField || isSingleChoice)) ||
              (showBooleanOptions && isBooleanField) ? (
                  <div
                    className="enum-options-dropdown"
                    ref={isBooleanField ? booleanDropdownRef : enumDropdownRef}
                  >
                    {optionsDropdown}
                  </div>
                ) : null}
              {showRangeOptions && isRangeField ? (
                <div className="enum-options-dropdown" ref={rangeDropdownRef}>
                  {rangeDropdown}
                </div>
              ) : null}
            </div>
          </div>
        </div>
      </div>
    </>
  );
};

export default SearchCombination;
