'use client';

import React, { useEffect, useRef, useState } from 'react';
import { Button, Input, Modal, Radio, Tag } from 'antd';
import { SearchOutlined } from '@ant-design/icons';
import EllipsisWithTooltip from '@/components/ellipsis-with-tooltip';
import { useTranslation } from '@/utils/i18n';
import type { CommittedMerge } from '@/app/ops-analysis/composedLineBar/merge';

export const MERGE_PICKER_SEARCH_AFTER = 5;

export interface MergePickerCandidate {
  id: string;
  title: string;
  chartType: 'line' | 'bar';
  unit?: string;
}

export type MergePickerAssessment =
  | { kind: 'ready'; committed: CommittedMerge }
  | { kind: 'confirm'; messages: string[]; committed: CommittedMerge }
  | { kind: 'refuse'; message: string };

/** 滚动到画布上的卡片外壳。 */
export const scrollDashboardWidgetIntoView = (node: HTMLElement | null) => {
  if (!node) return;
  const shell = node.closest<HTMLElement>('[data-node-kind="widget"]') ?? node;
  shell.scrollIntoView({ block: 'center', inline: 'nearest' });
};

const chartTypeLabel = (
  chartType: MergePickerCandidate['chartType'],
  t: (id: string) => string,
) => t(chartType === 'bar' ? 'dashboard.mergeChartBar' : 'dashboard.mergeChartLine');

export const MergeChartPicker: React.FC<{
  open: boolean;
  initiatorTitle: string;
  candidates: MergePickerCandidate[];
  onAssess: (partnerId: string) => Promise<MergePickerAssessment>;
  onCommit: (committed: CommittedMerge) => void;
  onLocate: (partnerId: string) => void;
  onClose: () => void;
}> = ({
  open,
  initiatorTitle,
  candidates,
  onAssess,
  onCommit,
  onLocate,
  onClose,
}) => {
  const { t } = useTranslation();
  const [query, setQuery] = useState('');
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [checking, setChecking] = useState(false);
  const [assessment, setAssessment] = useState<MergePickerAssessment | null>(null);
  const requestRef = useRef(0);
  const mountedRef = useRef(true);
  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);
  useEffect(() => {
    if (open) return;
    requestRef.current += 1;
    setQuery('');
    setSelectedId(null);
    setChecking(false);
    setAssessment(null);
  }, [open]);
  const showSearch = candidates.length > MERGE_PICKER_SEARCH_AFTER;
  const needle = query.trim().toLowerCase();
  const visible = showSearch && needle
    ? candidates.filter((item) => item.title.toLowerCase().includes(needle))
    : candidates;
  const canMerge = !checking && (assessment?.kind === 'ready' || assessment?.kind === 'confirm');

  const clearSelection = () => {
    requestRef.current += 1;
    setSelectedId(null);
    setChecking(false);
    setAssessment(null);
  };

  const selectCandidate = (id: string) => {
    const request = requestRef.current + 1;
    requestRef.current = request;
    setSelectedId(id);
    setChecking(true);
    void onAssess(id).then((result) => {
      if (!mountedRef.current || requestRef.current !== request) return;
      setAssessment(result);
      setChecking(false);
    }).catch(() => {
      if (!mountedRef.current || requestRef.current !== request) return;
      setAssessment({ kind: 'refuse', message: t('dashboard.mergeQueryFailed') });
      setChecking(false);
    });
  };

  const toggleCandidate = (id: string) => {
    if (selectedId === id) {
      clearSelection();
      return;
    }
    selectCandidate(id);
  };

  const commit = () => {
    if (checking || !assessment || assessment.kind === 'refuse') return;
    onCommit(assessment.committed);
  };

  const feedback = assessment?.kind === 'refuse' || assessment?.kind === 'confirm';

  return (
    <Modal
      open={open}
      centered
      width={520}
      destroyOnHidden
      title={t('dashboard.mergeSelectTitle', undefined, { name: initiatorTitle })}
      okText={t('dashboard.mergeConfirm')}
      cancelText={t('common.cancel')}
      okButtonProps={{ disabled: !canMerge, loading: checking }}
      onOk={commit}
      onCancel={onClose}
      styles={{
        body: { paddingBottom: 4 },
        footer: { marginTop: 16 },
      }}
    >
      {candidates.length === 0 ? (
        <p className="m-0 text-(--color-text-1)">{t('dashboard.mergeNoEligible')}</p>
      ) : (
        <div className="flex flex-col gap-3">
          {showSearch && (
            <Input
              allowClear
              prefix={<SearchOutlined className="text-(--color-text-3)" />}
              placeholder={t('dashboard.mergeSearch')}
              value={query}
              onChange={(event) => setQuery(event.target.value)}
            />
          )}
          {visible.length === 0 ? (
            <p className="m-0 text-(--color-text-1)">{t('dashboard.mergeSearchEmpty')}</p>
          ) : (
            <div
              data-testid="merge-chart-list"
              className="flex max-h-80 flex-col overflow-y-auto pb-1"
              role="radiogroup"
            >
              {visible.map((candidate) => {
                const selected = selectedId === candidate.id;
                return (
                  <div
                    key={candidate.id}
                    tabIndex={0}
                    onClick={() => toggleCandidate(candidate.id)}
                    onKeyDown={(event) => {
                      if (event.key === 'Enter' || event.key === ' ') {
                        event.preventDefault();
                        toggleCandidate(candidate.id);
                      }
                    }}
                    className={
                      selected
                        ? 'flex min-w-0 cursor-pointer items-center gap-2 rounded-md bg-(--color-primary-bg) px-2 py-1.5'
                        : 'flex min-w-0 cursor-pointer items-center gap-2 rounded-md px-2 py-1.5 hover:bg-(--color-fill-2)'
                    }
                  >
                    <Radio
                      checked={selected}
                      aria-label={candidate.title}
                      tabIndex={-1}
                      onClick={(event) => {
                        event.preventDefault();
                        event.stopPropagation();
                        toggleCandidate(candidate.id);
                      }}
                    />
                    <EllipsisWithTooltip
                      text={candidate.title}
                      className="min-w-0 flex-1 truncate text-(--color-text-1)"
                    />
                    <Tag className="m-0 shrink-0">{chartTypeLabel(candidate.chartType, t)}</Tag>
                    {candidate.unit ? (
                      <Tag className="m-0 shrink-0">
                        {t('dashboard.mergeCandidateUnit', undefined, { unit: candidate.unit })}
                      </Tag>
                    ) : null}
                    <Button
                      type="link"
                      size="small"
                      className="shrink-0 !h-auto !px-0 !text-(--color-text-3)"
                      onClick={(event) => {
                        event.stopPropagation();
                        onLocate(candidate.id);
                        selectCandidate(candidate.id);
                      }}
                    >
                      {t('dashboard.mergeLocate')}
                    </Button>
                  </div>
                );
              })}
            </div>
          )}
          {feedback && (
            <div data-testid="merge-chart-feedback" className="shrink-0">
              {assessment?.kind === 'refuse' && (
                <p className="m-0 text-(--color-error)" role="alert">
                  {assessment.message}
                </p>
              )}
              {assessment?.kind === 'confirm' && (
                <div className="flex flex-col gap-2" role="status">
                  {assessment.messages.map((message) => (
                    <p key={message} className="m-0 text-(--color-text-1)">{message}</p>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </Modal>
  );
};

export default MergeChartPicker;
