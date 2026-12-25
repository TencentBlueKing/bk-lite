import React, { useEffect, useRef, useState } from 'react';
import { Spin, Button, Tooltip } from 'antd';
import KeywordSearch from '@/components/keyword-search';
import CompactEmptyState from '@/components/compact-empty-state';
import {
  ReloadOutlined,
  PlusOutlined,
  LeftOutlined,
  RightOutlined,
} from '@ant-design/icons';
import type {
  NetworkNodeLibraryItem,
  NetworkNodeModel,
} from '@/app/ops-analysis/types/networkTopology';
import { useTranslation } from '@/utils/i18n';
import { getIconUrl } from '@/components/model-icons/catalog';
import { buildNetworkNodeClientId } from '../utils/networkTopologyUtils';

const MODEL_TAG_ACCENTS: Record<string, string> = {
  bk_switch: '#4f46e5',
  bk_router: '#2563eb',
  bk_firewall: '#f97316',
  bk_loadbalance: '#7c3aed',
  bk_load_balancer: '#7c3aed',
};

export const getModelTagStyle = (bkObjId: string): React.CSSProperties => {
  const accent = MODEL_TAG_ACCENTS[bkObjId] ?? '#4f46e5';
  return {
    color: `color-mix(in srgb, ${accent} 78%, var(--color-text-1,#111827) 22%)`,
    background: `color-mix(in srgb, ${accent} 12%, var(--color-bg-1,#ffffff) 88%)`,
    border: `1px solid color-mix(in srgb, ${accent} 32%, var(--color-border-2,#e5e6eb) 68%)`,
  };
};

const libraryFilterActiveStyle: React.CSSProperties = {
  backgroundColor: 'var(--color-primary,#1d4ed8)',
  borderColor: 'var(--color-primary,#1d4ed8)',
  color: '#ffffff',
};

const libraryFilterInactiveStyle: React.CSSProperties = {
  backgroundColor: 'var(--color-fill-2,#f1f5f9)',
  borderColor: 'transparent',
  color: 'var(--color-text-2,#475569)',
};

export interface NetworkLibraryProps {
  models: NetworkNodeModel[];
  nodes: NetworkNodeLibraryItem[];
  loading: boolean;
  error: string | null;
  modelFilter: string | undefined;
  keyword: string;
  onModelFilterChange: (bkObjId: string | undefined) => void;
  onKeywordChange: (value: string) => void;
  onReload: () => void;
  /** 拖拽开始时调用。父级不需要参数也能正常接入(dataTransfer 由本组件内部写入)。 */
  onDragStart?: () => void;
  onAddClick: (item: NetworkNodeLibraryItem) => void;
  disabled?: boolean;
  testId?: string;
  className?: string;
  /** 侧栏收起状态,父级用 useCollapsedState 管理。 */
  collapsed?: boolean;
  /** 父级传入的切换回调。 */
  onCollapsedChange?: (collapsed: boolean) => void;
}

/**
 * 左侧设备库(design.md §7.3):
 * - 模型下拉(可选)
 * - 关键字搜索(可选)
 * - 单源设备直接添加,多源添加时由父级弹 MonitorSourcePickerModal
 * - 侧栏支持收起/展开(参考 topology/components/nodeSidebar.tsx)
 */
const NetworkLibrary: React.FC<NetworkLibraryProps> = ({
  models,
  nodes,
  loading,
  error,
  modelFilter,
  keyword,
  onModelFilterChange,
  onKeywordChange,
  onReload,
  onDragStart,
  onAddClick,
  disabled = false,
  testId,
  className,
  collapsed = false,
  onCollapsedChange,
}) => {
  const { t } = useTranslation();
  const [keywordDraft, setKeywordDraft] = useState(keyword);
  const nodeCount = nodes?.length ?? 0;
  const handleToggleCollapsed = () => onCollapsedChange?.(!collapsed);

  useEffect(() => {
    setKeywordDraft(keyword);
  }, [keyword]);

  // 编辑/只读切换时自动同步侧栏状态(参考 topology/components/nodeSidebar):
  // - 切到只读(disabled=true): 收起
  // - 切到编辑(disabled=false): 展开
  // 只在 disabled 真变的时候才同步 —— 如果把 collapsed 也放进依赖,
  // 用户点按钮收起后 effect 会立刻跑,又把它强制展开(死循环)。
  const prevDisabledRef = useRef(disabled);
  useEffect(() => {
    if (prevDisabledRef.current !== disabled) {
      prevDisabledRef.current = disabled;
      onCollapsedChange?.(disabled);
    }
  }, [disabled, onCollapsedChange]);

  return (
    <>
      <section
        className={`relative flex h-full min-h-0 shrink-0 flex-col transition-[width] duration-300 ${
          collapsed ? 'w-0' : 'w-72'
        } ${className ?? ''}`}
        data-testid={testId ?? 'network-library'}
        aria-hidden={collapsed}
      >
        <Button
          type="text"
          icon={collapsed ? <RightOutlined /> : <LeftOutlined />}
          onClick={handleToggleCollapsed}
          className="absolute top-5 z-10 rounded-full border border-[var(--color-border-1)] bg-[var(--color-bg-1)] shadow-sm hover:bg-[var(--color-fill-2)] hover:shadow-md"
          style={{
            width: 24,
            height: 24,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            padding: 0,
            right: collapsed ? '-12px' : '-12px',
            borderRadius: collapsed ? '0 50% 50% 0' : '50%',
          }}
          data-testid="network-library-collapse-toggle"
          aria-label={collapsed ? 'expand' : 'collapse'}
        />
        {!collapsed && (
          <div className="flex h-full min-h-0 w-72 flex-col overflow-hidden border-r border-[var(--color-border-1)]">
            <div className="flex min-h-0 flex-1 flex-col gap-2 p-3">
              <div className="flex shrink-0 items-center gap-2">
                <strong className="flex-1 text-[13px] font-semibold text-[var(--color-text-1)]">
                  {t('opsAnalysis.networkTopology.library.title')}
                </strong>
                <Tooltip
                  title={t(
                    'opsAnalysis.networkTopology.library.refreshTooltip',
                  )}
                >
                  <Button
                    size="small"
                    icon={<ReloadOutlined />}
                    onClick={onReload}
                    data-testid="network-library-refresh"
                  />
                </Tooltip>
              </div>
              <KeywordSearch
                size="small"
                allowClear
                placeholder={t(
                  'opsAnalysis.networkTopology.library.keywordPlaceholder',
                )}
                value={keywordDraft}
                onChange={(e) => {
                  const nextKeyword = e.target.value;
                  setKeywordDraft(nextKeyword);
                  if (!nextKeyword) {
                    onKeywordChange('');
                  }
                }}
                onSearch={(v) => onKeywordChange(v.trim())}
                className="w-full"
                data-testid="network-library-keyword"
              />
              {/* 设备类型筛选 chip(参考 spec HTML .filter-chips)。
                用 inline style + CSS 变量保证选中态视觉明显:
                - 选中:实色蓝底白字
                - 未选中:浅灰底深字 + hover 加深
                不用 Tailwind 任意值类,避免 JIT 漏掉 hex 色。 */}
              <div
                className="mt-1 flex shrink-0 flex-wrap gap-1.5"
                data-testid="network-library-model-filter"
              >
                <span
                  role="button"
                  tabIndex={0}
                  onClick={() => onModelFilterChange(undefined)}
                  className="cursor-pointer rounded-full border px-2.5 py-0.5 text-[11px] transition-colors"
                  style={
                    !modelFilter
                      ? libraryFilterActiveStyle
                      : libraryFilterInactiveStyle
                  }
                >
                  {t('opsAnalysis.networkTopology.library.allModels')}
                </span>
                {models.map((m) => {
                  const active = modelFilter === m.bk_obj_id;
                  return (
                    <span
                      key={m.bk_obj_id}
                      role="button"
                      tabIndex={0}
                      onClick={() =>
                        onModelFilterChange(active ? undefined : m.bk_obj_id)
                      }
                      className="cursor-pointer rounded-full border px-2.5 py-0.5 text-[11px] transition-colors"
                      style={
                        active
                          ? libraryFilterActiveStyle
                          : libraryFilterInactiveStyle
                      }
                    >
                      {m.display_name}
                    </span>
                  );
                })}
              </div>
              {loading ? (
                <div className="flex min-h-0 flex-1 justify-center overflow-y-auto p-6">
                  <Spin />
                </div>
              ) : error ? (
                <div className="min-h-0 flex-1 overflow-y-auto" data-testid="network-library-error">
                  <CompactEmptyState description={error} />
                </div>
              ) : nodeCount === 0 ? (
                <div className="min-h-0 flex-1 overflow-y-auto" data-testid="network-library-empty">
                  <CompactEmptyState description={t('opsAnalysis.networkTopology.library.empty')} />
                </div>
              ) : (
                <div
                  className="flex min-h-0 flex-1 flex-col gap-2 overflow-y-auto"
                  data-testid="network-library-list"
                >
                  {(nodes ?? []).map((item) => (
                    <div
                      key={buildNetworkNodeClientId(item)}
                      draggable={!disabled}
                      onDragStart={(event) => {
                        if (disabled) return;
                        event.dataTransfer.setData(
                          'application/json',
                          JSON.stringify(item),
                        );
                        event.dataTransfer.effectAllowed = 'copy';
                        onDragStart?.();
                      }}
                      className={`rounded border border-[var(--color-border-1)] bg-[var(--color-bg-1)] px-3 py-2.5 transition-colors ${
                        disabled
                          ? 'cursor-not-allowed opacity-60'
                          : 'cursor-grab hover:border-[var(--color-border-2)] hover:bg-[var(--color-fill-2)] active:cursor-grabbing'
                      }`}
                      data-testid="network-library-item"
                    >
                      <div className="flex items-start gap-2">
                        <div className="min-w-0 flex-1">
                          <div className="flex min-w-0 items-center gap-1.5">
                            {/* 设备模型图标:本地资源(icons-realistic),复用 CMDB
                              getIconUrl 的内置模型映射(bk_switch→cc-switch2 等),
                              未命中时回落到 cc-default_默认。 */}
                            <img
                              src={getIconUrl({
                                icn: undefined,
                                model_id: item.bk_obj_id,
                              })}
                              alt=""
                              width={26}
                              height={26}
                              draggable={false}
                              className="shrink-0"
                            />
                            <span className="min-w-0 flex-1 truncate text-[12px] font-semibold text-[var(--color-text-1)]">
                              {item.bk_inst_name}
                            </span>
                          </div>
                          {/* pl-8 = 图标 26px + gap 6px,让 IP 与上方实例名左对齐 */}
                          <div className="flex min-w-0 items-center gap-1.5 pl-8">
                            <span className="min-w-0 truncate text-[11px] text-[var(--color-text-3)]">
                              {item.ip_addr || item.bk_obj_id}
                            </span>
                          </div>
                        </div>
                        <Button
                          size="small"
                          type="text"
                          icon={<PlusOutlined />}
                          disabled={disabled}
                          onClick={(event) => {
                            event.stopPropagation();
                            onAddClick(item);
                          }}
                          data-testid="network-library-add"
                        >
                          {t('opsAnalysis.networkTopology.library.add')}
                        </Button>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        )}
      </section>
    </>
  );
};

export default NetworkLibrary;
