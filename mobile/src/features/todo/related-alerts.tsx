'use client';

import { MobileResult, MobileSkeleton } from '@/components/mobile-feedback';
import {
  groupRelatedAlerts,
  isAlertPrimaryKey,
  relatedMatchReasonKey,
  type AlertLevel,
  type RelatedAlertItem,
  type RelatedAlertsResult,
} from '@/features/todo/model';
import { useTranslation } from '@/utils/i18n';
import styles from '@/features/todo/todo.module.css';

type RelatedAlertsStatus = 'idle' | 'loading' | 'ready' | 'error' | 'forbidden' | 'missing';

interface RelatedAlertsPanelProps {
  status: RelatedAlertsStatus;
  data: RelatedAlertsResult | null;
  levelMap: Map<string, AlertLevel>;
  disabled?: boolean;
  onRetry: () => void;
  onOpen: (id: number) => void;
}

function RelatedAlertCard({
  item,
  level,
  disabled,
  onOpen,
}: {
  item: RelatedAlertItem;
  level?: AlertLevel;
  disabled?: boolean;
  onOpen: (id: number) => void;
}) {
  const { t } = useTranslation();
  const reasonKey = relatedMatchReasonKey(item.matchReason);
  const reasonLabel = reasonKey
    ? t(`todo.matchReason.${reasonKey}`, item.matchReason)
    : (item.matchReason || '--');

  return (
    <button
      type="button"
      className={styles.relatedCard}
      disabled={disabled}
      onClick={() => {
        if (disabled) return;
        if (!isAlertPrimaryKey(item.id)) return;
        onOpen(item.id);
      }}
    >
      <span className={styles.relatedCardTop}>
        <strong className={styles.relatedTitle}>{item.title || '--'}</strong>
        <span className={styles.relatedScore}>{`${t('todo.related.similarity')} ${item.similarityScore}%`}</span>
      </span>
      <span className={styles.relatedMeta}>
        <span
          className={styles.relatedLevel}
          style={level?.color ? { color: level.color } : undefined}
        >
          {`${t('todo.fields.level')} ${level?.displayName || (item.levelId ? `L${item.levelId}` : '--')}`}
        </span>
        <span className={styles.relatedStatusPill}>{`${t('todo.fields.status')} ${t(`todo.status.${item.status}`, item.status || '--')}`}</span>
      </span>
      <span className={styles.relatedReason}>
        <span className={styles.relatedReasonLabel}>{t('todo.related.reason')}</span>
        <span>{reasonLabel}</span>
      </span>
    </button>
  );
}

function RelatedAlertGroup({
  title,
  count,
  items,
  levelMap,
  disabled,
  onOpen,
}: {
  title: string;
  count: number;
  items: RelatedAlertItem[];
  levelMap: Map<string, AlertLevel>;
  disabled?: boolean;
  onOpen: (id: number) => void;
}) {
  if (!items.length) return null;
  return (
    <section className={styles.relatedGroup}>
      <h2 className={styles.relatedGroupTitle}>{`${title} (${count})`}</h2>
      <div className={styles.relatedList}>
        {items.map((item) => (
          <RelatedAlertCard
            key={item.id}
            item={item}
            level={levelMap.get(item.levelId)}
            disabled={disabled}
            onOpen={onOpen}
          />
        ))}
      </div>
    </section>
  );
}

export function RelatedAlertsPanel({
  status,
  data,
  levelMap,
  disabled = false,
  onRetry,
  onOpen,
}: RelatedAlertsPanelProps) {
  const { t } = useTranslation();

  if (status === 'idle' || status === 'loading') {
    return <MobileSkeleton label={t('common.loading')} variant="list" rows={3} compact />;
  }
  if (status === 'forbidden' || status === 'missing') {
    return (
      <MobileResult
        kind="permission"
        title={status === 'forbidden' ? t('todo.detailForbidden') : t('todo.detailMissing')}
        compact
      />
    );
  }
  if (status === 'error') {
    return (
      <MobileResult
        kind="error"
        title={t('todo.sectionLoadFailed')}
        description={t('todo.retryHint')}
        actionLabel={t('common.retry')}
        onAction={onRetry}
        compact
      />
    );
  }

  const items = data?.items || [];
  if (!items.length) {
    return <MobileResult kind="empty" title={t('todo.noRelatedAlerts')} compact />;
  }

  const groups = groupRelatedAlerts(items);
  return (
    <div className={styles.relatedPanel}>
      <RelatedAlertGroup
        title={t('todo.related.clearlyRelated')}
        count={groups.clearlyRelated.length}
        items={groups.clearlyRelated}
        levelMap={levelMap}
        disabled={disabled}
        onOpen={onOpen}
      />
      <RelatedAlertGroup
        title={t('todo.related.maybeRelated')}
        count={groups.maybeRelated.length}
        items={groups.maybeRelated}
        levelMap={levelMap}
        disabled={disabled}
        onOpen={onOpen}
      />
    </div>
  );
}
