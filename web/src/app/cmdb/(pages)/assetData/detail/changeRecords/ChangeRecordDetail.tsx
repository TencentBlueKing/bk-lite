'use client';

import React, { useState } from 'react';
import { Button } from 'antd';
import { CloseOutlined, LeftOutlined, RightOutlined } from '@ant-design/icons';
import { useTranslation } from '@/utils/i18n';
import styles from './index.module.scss';
import { ChangeRecordScenarioTag } from './ChangeRecordScenarioTag';
import { SCENARIO_COLORS } from './changeRecordView';
import type { ChangeRecordRelationInfo } from './changeRecordView';
import type { ChangeRecord, ChangeRecordDiffRow } from './changeRecordTypes';
import TableFieldDiffView from './TableFieldDiffView';
import { localizedModelObject } from '@/app/cmdb/utils/changeRecordLabel';

function snapshotInstName(data?: Record<string, unknown>): string {
  const value = data?.inst_name;
  return typeof value === 'string' && value ? value : '';
}

const sectionTitle = (title: string) => (
  <div className={styles.sectionTitle}>
    <span className={styles.sectionBar} />
    {title}
  </div>
);

const infoItem = (label: string, value: React.ReactNode) => (
  <>
    <span className={styles.infoLabel}>{label}</span>
    <span className={styles.infoValue}>{value}</span>
  </>
);

function AttributeDiffTable({ rows, compact = false }: {
  rows: ChangeRecordDiffRow[];
  compact?: boolean;
}) {
  const { t } = useTranslation();
  const text = 'whitespace-pre-wrap break-words';
  const normal = 'text-[var(--color-text-1)]';
  const removed = compact ? normal : 'text-[#F04438] line-through opacity-60';
  const added = compact ? 'text-[#12B76A]' : 'font-medium text-[#12B76A]';
  const unchanged = compact ? normal : 'font-normal text-[var(--color-text-1)]';
  const valueCell = (value: string, tone: string) => compact ? (
    <td><span className={`${text} ${tone}`}>{value}</span></td>
  ) : (
    <td className={`${text} ${tone}`}>{value}</td>
  );

  return (
    <div className="overflow-x-auto">
      <table className={styles.diffTable}>
        <thead>
          <tr>
            <th className="w-[22%]">{compact ? null : t('Model.attribute')}</th>
            <th>{t('Model.beforeTheChange')}</th>
            <th>{t('Model.afterTheChange')}</th>
            <th>{t('Model.changeRecord.current')}</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.attrId}>
              <td className={styles.attrCell}>{row.attr}</td>
              {row.table ? (
                <td colSpan={3} className="p-2">
                  <TableFieldDiffView diff={row.table} compact={compact} />
                </td>
              ) : (
                <>
                  <td className={`${text} ${row.changed ? removed : normal}`}>
                    {row.before}
                  </td>
                  {valueCell(row.after, row.changed ? added : unchanged)}
                  {valueCell(row.current, row.currentDiff
                    ? 'font-medium text-[#F79009]'
                    : 'font-normal text-[var(--color-text-1)]'
                  )}
                </>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function ChangeRecordDetail({
  record,
  diffRows,
  relationInfo,
  scenarioLabel,
  showModelName,
  onClose,
  onPrev,
  onNext,
  canPrev = false,
  canNext = false,
}: {
  record: ChangeRecord | null;
  diffRows: ChangeRecordDiffRow[];
  relationInfo: ChangeRecordRelationInfo | null;
  scenarioLabel: (key: string) => string;
  showModelName: (id: string) => string;
  onClose?: () => void;
  onPrev?: () => void;
  onNext?: () => void;
  canPrev?: boolean;
  canNext?: boolean;
}) {
  const { t } = useTranslation();
  const [activeTab, setActiveTab] = useState<
    'summary' | 'attr_diff' | 'relation_diff'
  >('summary');

  if (!record) {
    return (
      <div className={styles.detailEmpty}>{t('Model.changeRecord.selectTip')}</div>
    );
  }

  const instName =
    snapshotInstName(record.after_data) || snapshotInstName(record.before_data);

  const adding = relationInfo?.kind === 'add';
  const relationMarker = (
    <span className={`font-semibold ${adding ? 'text-[#12B76A]' : 'text-[#F04438]'}`}>
      {adding ? '+' : '−'}
    </span>
  );
  const relationLabel = relationInfo && (adding
    ? t('Model.changeRecord.addRelation')
    : t('Model.changeRecord.removeRelation'));

  return (
    <>
      <div className={styles.detailHeader}>
        <div className={styles.detailHeaderRow}>
          <div className={styles.detailHeaderLeft}>
            <span
              className="h-2 w-2 rounded-full"
              style={{
                background: SCENARIO_COLORS[record.scenario]?.dot || '#155AEF',
              }}
            />
            <span className="whitespace-nowrap text-xs font-medium">
              {record.created_at}
            </span>
            <ChangeRecordScenarioTag
              scenario={record.scenario}
              label={scenarioLabel(record.scenario)}
            />
            <span className="text-xs text-[var(--color-text-3)]">
              {record.operator}
            </span>
          </div>
          {(onPrev || onNext || onClose) ? (
            <div className="flex items-center gap-1">
              {onPrev ? (
                <Button
                  size="small"
                  disabled={!canPrev}
                  icon={<LeftOutlined />}
                  onClick={onPrev}
                />
              ) : null}
              {onNext ? (
                <Button
                  size="small"
                  disabled={!canNext}
                  icon={<RightOutlined />}
                  onClick={onNext}
                />
              ) : null}
              {onClose ? (
                <Button size="small" icon={<CloseOutlined />} onClick={onClose} />
              ) : null}
            </div>
          ) : null}
        </div>
      </div>

      <div className={styles.detailTabs}>
        {(
          [
            ['summary', t('Model.changeRecord.summary')],
            ['attr_diff', t('Model.changeRecord.attrCompare')],
            ['relation_diff', t('Model.changeRecord.relationCompare')],
          ] as const
        ).map(([key, label]) => (
          <div
            key={key}
            className={`${styles.detailTab} ${
              activeTab === key ? styles.tabActive : ''
            }`}
            onClick={() => setActiveTab(key)}
          >
            {label}
          </div>
        ))}
      </div>

      <div className={styles.detailBody}>
        {activeTab === 'summary' && (
          <>
            <div className={styles.section}>
              {sectionTitle(t('Model.baseInfo'))}
              <div className={styles.infoGrid}>
                {infoItem(t('Model.changeRecord.changeObject'), (
                  <>
                    {localizedModelObject(t, record.model_object) || showModelName(record.model_id)}
                    {instName ? ` / ${instName}` : ''}
                  </>
                ))}
                {infoItem(t('Model.changeRecord.changeType'), scenarioLabel(record.scenario))}
                {infoItem(t('Model.changeRecord.operatorLabel'), record.operator)}
                {infoItem(t('Model.changeRecord.changeTime'), record.created_at)}
                {record.message ? infoItem(t('Model.changeRecord.message'), record.message) : null}
              </div>
            </div>

            {record.label === 'instance' && diffRows.length > 0 ? (
              <div className={styles.section}>
                {sectionTitle(t('Model.changeRecord.changeSummary'))}
                <AttributeDiffTable rows={diffRows} compact />
              </div>
            ) : null}

            {relationInfo ? (
              <div className={styles.section}>
                {sectionTitle(t('Model.changeRecord.relationSummary'))}
                <div className={styles.relationBox}>
                  {relationMarker}
                  <span className="font-medium">{relationLabel}：</span>
                  <span className="text-[var(--color-primary)]">
                    {relationInfo.dst}
                  </span>
                </div>
              </div>
            ) : null}

            {diffRows.length === 0 && !relationInfo ? (
              <div className={styles.section}>
                {sectionTitle(t('Model.changeRecord.changeSummary'))}
                <div className={styles.emptyTip}>
                  {t('Model.changeRecord.noChangeContent')}
                </div>
              </div>
            ) : null}
          </>
        )}

        {activeTab === 'attr_diff' && (
          <>
            {sectionTitle(t('Model.changeRecord.attrCompare'))}
            {diffRows.length > 0 ? (
              <AttributeDiffTable rows={diffRows} />
            ) : (
              <div className={styles.emptyTip}>
                {t('Model.changeRecord.noAttrDiff')}
              </div>
            )}
          </>
        )}

        {activeTab === 'relation_diff' && (
          <>
            {sectionTitle(t('Model.changeRecord.relationCompare'))}
            {relationInfo ? (
              <div className={styles.relationBox}>
                <div>
                  <div className="mb-2 flex items-center gap-2">
                    {relationMarker}
                    <span>{relationLabel}</span>
                  </div>
                  <div className="ml-5 text-[var(--color-text-2)]">
                    {relationInfo.src} → {relationInfo.dst}
                  </div>
                </div>
              </div>
            ) : (
              <div className={styles.emptyTip}>
                {t('Model.changeRecord.noRelationDiff')}
              </div>
            )}
          </>
        )}
      </div>
    </>
  );
}
