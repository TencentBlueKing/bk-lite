'use client';

import { useMemo, useRef, type ReactNode } from 'react';
import { Alert, Drawer, Flex, Select, Space, Spin, Tag } from 'antd';
import type { ConfigFileItem, ConfigFileVersion } from '@/app/cmdb/types/configFile';
import { useTranslation } from '@/utils/i18n';
import { formatDateTime } from '../formatDateTime';
import {
  buildSideBySideDiffRows,
  buildInlineSegments,
  getDiffAccentClassName,
  type DiffRow,
} from './diffUtils';

interface CompareDrawerProps {
  open: boolean;
  loading: boolean;
  compareTarget: ConfigFileItem | null;
  versionList: ConfigFileVersion[];
  leftVersionId: number | undefined;
  rightVersionId: number | undefined;
  leftContent: string;
  rightContent: string;
  onClose: () => void;
  onLeftVersionChange: (id: number) => void;
  onRightVersionChange: (id: number | undefined) => void;
}

const CompareDrawer = ({
  open,
  loading,
  compareTarget,
  versionList,
  leftVersionId,
  rightVersionId,
  leftContent,
  rightContent,
  onClose,
  onLeftVersionChange,
  onRightVersionChange,
}: CompareDrawerProps) => {
  const { t } = useTranslation();
  const leftPaneRef = useRef<HTMLDivElement | null>(null);
  const rightPaneRef = useRef<HTMLDivElement | null>(null);
  const syncingScrollRef = useRef(false);

  const syncScroll = (source: 'left' | 'right') => {
    const sourcePane = source === 'left' ? leftPaneRef.current : rightPaneRef.current;
    const targetPane = source === 'left' ? rightPaneRef.current : leftPaneRef.current;
    if (!sourcePane || !targetPane || syncingScrollRef.current) return;

    syncingScrollRef.current = true;
    targetPane.scrollTop = sourcePane.scrollTop;
    targetPane.scrollLeft = sourcePane.scrollLeft;
    requestAnimationFrame(() => {
      syncingScrollRef.current = false;
    });
  };

  const versionOptions = useMemo(
    () => versionList.map((item) => ({
      label: `${item.version} | ${formatDateTime(item.created_at)}`,
      value: item.id,
    })),
    [versionList]
  );

  const diff = useMemo(() => {
    const result = buildSideBySideDiffRows(leftContent, rightContent);
    if (result.kind === 'over_budget') {
      return {
        kind: result.kind,
        left: leftContent.split(/\r?\n/),
        right: rightContent.split(/\r?\n/),
      };
    }

    const summary = { changed: 0, added: 0, removed: 0 };
    const rows = result.rows.map((row) => {
      if (row.status !== 'same') summary[row.status] += 1;
      return { ...row, segments: buildInlineSegments(row.leftText, row.rightText) };
    });
    return { kind: result.kind, rows, summary };
  }, [leftContent, rightContent]);

  const renderPane = (side: 'left' | 'right') => {
    const isLeft = side === 'left';
    const versionId = isLeft ? leftVersionId : rightVersionId;
    const version = versionList.find((item) => item.id === versionId);

    const renderLine = (
      key: string,
      number: number | null,
      content: ReactNode,
      status: DiffRow['status'] = 'same'
    ) => (
      <div key={key} className="grid grid-cols-[56px_1fr] text-xs leading-6 text-[#e2e8f0]">
        <div className="px-3 py-1 text-right font-mono text-[#64748b]">
          {number ?? ''}
        </div>
        <pre className={`overflow-x-auto px-3 py-1 whitespace-pre-wrap break-all ${getDiffAccentClassName(status, side)}`}>
          {content}
        </pre>
      </div>
    );

    return (
      <div className="flex min-h-0 flex-col overflow-hidden rounded-xl border border-[var(--color-border)] bg-[var(--color-bg)]">
        <div className="border-b border-[var(--color-border)] bg-[var(--color-fill-1)] px-4 py-3">
          <div className="text-xs text-[var(--color-text-secondary)]">
            {isLeft ? t('ConfigFile.leftVersion') : t('ConfigFile.rightVersion')}
          </div>
          <div className="mt-1 font-mono text-[13px] text-[var(--color-text-primary)]">
            {version?.version || '--'}
          </div>
          <div className="text-xs text-[var(--color-text-secondary)]">
            {version ? formatDateTime(version.created_at) : '--'}
          </div>
        </div>
        <div
          ref={isLeft ? leftPaneRef : rightPaneRef}
          onScroll={() => syncScroll(side)}
          className="min-h-0 flex-1 overflow-auto bg-[#0f172a] px-0 py-3"
        >
          {diff.kind === 'over_budget' ? (
            diff[side].map((line, index) => renderLine(`plain-${side}-${index}`, index + 1, line || ' '))
          ) : diff.rows.length ? (
            diff.rows.map((row) => renderLine(
              `${row.key}-${side}`,
              isLeft ? row.leftNumber : row.rightNumber,
              row.segments[side].map((segment, index) => (
                <span
                  key={`${row.key}-${side}-${index}`}
                  className={segment.changed ? 'rounded-sm bg-amber-300/20 px-0.5 text-amber-100' : ''}
                >
                  {segment.text || (index === 0 ? ' ' : '')}
                </span>
              )),
              row.status
            ))
          ) : (
            <div className="px-4 py-10 text-center text-sm text-[#94a3b8]">
              {t('ConfigFile.selectVersionHint')}
            </div>
          )}
        </div>
      </div>
    );
  };

  return (
    <Drawer
      title={
        compareTarget
          ? `${t('ConfigFile.versionCompare')} · ${compareTarget.file_name}`
          : t('ConfigFile.versionCompare')
      }
      placement="right"
      width={1320}
      open={open}
      onClose={onClose}
    >
      <div className="flex h-full flex-col gap-4">
        <div className="rounded-xl border border-[var(--color-border)] bg-[var(--color-bg)] p-4">
          <Flex justify="space-between" align="start" gap={16} wrap="wrap">
            <Space wrap size={12}>
              <Select
                placeholder={t('ConfigFile.selectLeftVersion')}
                value={leftVersionId}
                options={versionOptions}
                style={{ width: 330 }}
                onChange={onLeftVersionChange}
              />
              <Select
                placeholder={t('ConfigFile.selectRightVersion')}
                value={rightVersionId}
                options={versionOptions.filter(
                  (option) => option.value !== leftVersionId,
                )}
                style={{ width: 330 }}
                onChange={onRightVersionChange}
                allowClear
              />
            </Space>
            {diff.kind === 'aligned' && (
              <Space wrap size={8}>
                <Tag color="gold">
                  {t('ConfigFile.modified')} {diff.summary.changed}
                </Tag>
                <Tag color="green">
                  {t('ConfigFile.added')} {diff.summary.added}
                </Tag>
                <Tag color="red">
                  {t('ConfigFile.removed')} {diff.summary.removed}
                </Tag>
              </Space>
            )}
          </Flex>
        </div>

        {diff.kind === 'over_budget' && (
          <Alert
            type="warning"
            showIcon
            message={t('ConfigFile.diffOverBudgetHint')}
          />
        )}

        <Spin spinning={loading}>
          <div className="grid h-[calc(100vh-220px)] grid-cols-2 gap-4">
            {renderPane('left')}
            {renderPane('right')}
          </div>
        </Spin>
      </div>
    </Drawer>
  );
};

export default CompareDrawer;
