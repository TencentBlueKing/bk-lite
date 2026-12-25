'use client';

import React from 'react';
import Image from 'next/image';
import { Empty, Tooltip } from 'antd';
import { useTranslation } from '@/utils/i18n';
import type { TaskStatusMap, TreeNode } from '@/app/cmdb/types/autoDiscovery';
import {
  cleanPluginName,
  countPluginTasks,
  filterCatalogCategories,
  getCollectionIconSrc,
  getTaskStatusStats,
} from '../pluginCatalog';

interface PluginCatalogViewProps {
  categories: TreeNode[];
  taskStatus: TaskStatusMap;
  keyword: string;
  onSelectPlugin: (pluginId: string) => void;
}

const PluginCatalogView: React.FC<PluginCatalogViewProps> = ({
  categories,
  taskStatus,
  keyword,
  onSelectPlugin,
}) => {
  const { t } = useTranslation();
  const groups = filterCatalogCategories(categories, keyword);

  if (!groups.length) {
    return (
      <div className="flex flex-1 items-center justify-center py-16">
        <Empty description={t('Collection.catalog.empty')} />
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-3 pb-6">
      {groups.map(({ category, plugins }) => {
        return (
          <section
            key={category.id}
            className="flex flex-col rounded-lg border border-[var(--color-border)] bg-[var(--color-bg)] p-4"
          >
            {/* 分类行标题：纯文字排版，名字 + 数量药丸，不加logo */}
            <div className="flex items-center gap-2 pb-3">
              <h2 className="m-0 text-[14.5px] font-semibold leading-[22px] text-[var(--color-text-1)]">
                {category.name}
              </h2>
              <span className="inline-flex items-center justify-center rounded-full bg-[var(--color-fill-2)] px-2 py-0.5 text-xs font-semibold tabular-nums text-[var(--color-text-3)]">
                {plugins.length}
              </span>
              <div className="h-px flex-1 bg-[var(--color-border-1)]" />
            </div>

            {/* 插件自适应平铺网格：全量平铺，展示图标、名称、标签与任务状态 */}
            <div className="grid grid-cols-[repeat(auto-fill,minmax(230px,1fr))] gap-3">
              {plugins.map((plugin) => {
                const stats = getTaskStatusStats(taskStatus, plugin);
                const total = countPluginTasks(stats);
                const failed = stats?.failed || 0;
                const { cleanName, isBeta } = cleanPluginName(plugin.name);
                const iconSrc = getCollectionIconSrc(plugin);
                const displayTags = (plugin.tag || []).filter(
                  (t) => t.toLowerCase() !== 'beta',
                );

                const tooltipTitle = (
                  <div className="flex flex-col gap-1 text-xs">
                    <div className="font-semibold">{plugin.name}</div>
                    {plugin.desc && (
                      <div className="text-white/80">{plugin.desc}</div>
                    )}
                    <div className="mt-1 flex items-center gap-2 border-t border-white/20 pt-1">
                      <span>{t('Collection.statusLabel.running')}: {stats?.running || 0}</span>
                      <span>{t('Collection.statusLabel.syncSuccess')}: {stats?.success || 0}</span>
                      <span className={failed > 0 ? 'font-semibold text-[var(--color-fail)]' : ''}>
                        {t('Collection.statusLabel.syncFailed')}: {failed}
                      </span>
                    </div>
                  </div>
                );

                return (
                  <Tooltip key={plugin.id} title={tooltipTitle} placement="top">
                    <button
                      type="button"
                      className="group relative flex min-w-0 cursor-pointer items-start gap-3 rounded-lg border border-[var(--color-border)] bg-[var(--color-fill-1)] p-3 text-left transition-colors duration-200 hover:border-[var(--color-primary)] hover:bg-[var(--color-bg)] focus:outline-none focus:ring-2 focus:ring-[var(--color-primary-bg-active)]"
                      onClick={() => onSelectPlugin(plugin.id)}
                    >
                      {/* Apple 风格图标容器底座 */}
                      <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg border border-[var(--color-border-1)] bg-[var(--color-bg)] p-1.5">
                        <Image
                          src={iconSrc}
                          alt=""
                          width={26}
                          height={26}
                          unoptimized
                          className="object-contain"
                        />
                      </div>

                      {/* 标题、标签与任务信息 */}
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-1.5">
                          <span className="block truncate text-[14.5px] font-semibold leading-[22px] text-[var(--color-text-1)] transition-colors group-hover:text-[var(--color-primary)]">
                            {cleanName}
                          </span>
                          {isBeta && (
                            <span className="shrink-0 rounded-full border border-[var(--color-warning)] bg-[var(--color-fill-1)] px-1.5 py-0.5 text-[10px] font-bold leading-none text-[var(--color-warning)]">
                              BETA
                            </span>
                          )}
                        </div>

                        {/* 插件标签（Tags） */}
                        {displayTags.length > 0 && (
                          <div className="mt-1.5 flex flex-wrap gap-1">
                            {displayTags.map((tag) => (
                              <span
                                key={tag}
                                className="inline-flex items-center rounded-md bg-[var(--color-fill-2)] px-1.5 py-0.5 text-[10px] font-medium leading-none text-[var(--color-text-3)]"
                              >
                                {tag}
                              </span>
                            ))}
                          </div>
                        )}

                        {/* 任务状态指示灯与数量 */}
                        <div className="mt-2 flex items-center gap-1.5">
                          <span
                            className={`h-1.5 w-1.5 shrink-0 rounded-full ${
                              failed > 0
                                ? 'bg-[var(--color-fail)]'
                                : total > 0
                                  ? 'bg-[var(--color-success)]'
                                  : 'bg-[var(--color-text-4)]'
                            }`}
                          />
                          <span
                            className={`text-xs tabular-nums leading-none ${
                              failed > 0
                                ? 'font-semibold text-[var(--color-fail)]'
                                : total > 0
                                  ? 'font-medium text-[var(--color-text-2)]'
                                  : 'text-[var(--color-text-4)]'
                            }`}
                          >
                            {total > 0
                              ? t('Collection.catalog.taskCount', '', { n: total })
                              : t('Collection.catalog.noTask')}
                          </span>
                        </div>
                      </div>
                    </button>
                  </Tooltip>
                );
              })}
            </div>
          </section>
        );
      })}
    </div>
  );
};

export default PluginCatalogView;
