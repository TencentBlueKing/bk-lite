'use client';

import { Fragment, Suspense, useCallback, useEffect, useMemo, useReducer, useRef, useState, type ReactNode } from 'react';
import { createLatestRequest } from '@/utils/latestRequest';
import { Dialog, InfiniteScroll, Popup, Tabs, Toast } from 'antd-mobile';
import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import MobilePageHeader from '@/components/mobile-page-header';
import { MobileResult, MobileSkeleton } from '@/components/mobile-feedback';
import MobileSearchBar from '@/components/mobile-search-bar';
import { useAuth } from '@/context/auth';
import { useLocale } from '@/context/locale';
import { useMobileAvailability } from '@/platform/availability/context';
import { formatAccountDateTime } from '@/platform/preferences/dateTime';
import { getAlert, listAlertChanges, listAlertEvents, listAlertLevels, listAssignees, listRelatedAlerts, performAlertAction } from '@/features/todo/adapter';
import {
  alertNotifyStatusKey,
  alertRequestErrorKind,
  availableAlertActions,
  displayPlaceholder,
  formatAlertNotifyLabel,
  formatAlertObjectDisplay,
  INITIAL_ALERT_EVENT_PAGINATION_STATE,
  isAlertPrimaryKey,
  isPermissionDenied,
  isStaleAlertScopedResponse,
  joinDisplayList,
  mergePage,
  primaryAlertAction,
  reduceAlertEventPagination,
  relatedAlertSectionErrorKind,
  type AlertAction,
  type AlertAssignee,
  type AlertChange,
  type AlertLevel,
  type RelatedAlertsResult,
  type TodoAlert,
} from '@/features/todo/model';
import { RelatedAlertsPanel } from '@/features/todo/related-alerts';
import { invalidateMobileViewSnapshots } from '@/navigation/mobile-view-cache';
import { useTranslation } from '@/utils/i18n';
import styles from '@/features/todo/todo.module.css';

type DetailStatus = 'loading' | 'ready' | 'error' | 'forbidden' | 'missing';

function TodoAlertDetailContent() {
  const { t } = useTranslation();
  const { locale } = useLocale();
  const { userInfo, organizationScope } = useAuth();
  const { canAccess } = useMobileAvailability();
  const router = useRouter();
  const params = useSearchParams();
  const id = Number(params.get('id'));
  const cacheScope = organizationScope;
  const [alert, setAlert] = useState<TodoAlert | null>(null);
  const [levels, setLevels] = useState<AlertLevel[]>([]);
  const [status, setStatus] = useState<DetailStatus>('loading');
  const [activeTab, setActiveTab] = useState('summary');
  const [eventState, dispatchEvent] = useReducer(
    reduceAlertEventPagination,
    INITIAL_ALERT_EVENT_PAGINATION_STATE,
  );
  const [changes, setChanges] = useState<AlertChange[]>([]);
  const [changeStatus, setChangeStatus] = useState<'idle' | 'loading' | 'ready' | 'error' | 'forbidden'>('idle');
  const [related, setRelated] = useState<RelatedAlertsResult | null>(null);
  const [relatedStatus, setRelatedStatus] = useState<'idle' | 'loading' | 'ready' | 'error' | 'forbidden' | 'missing'>('idle');
  const [pickerAction, setPickerAction] = useState<'assign' | 'reassign' | null>(null);
  const [assignees, setAssignees] = useState<AlertAssignee[]>([]);
  const [assigneeSearch, setAssigneeSearch] = useState('');
  const [assigneeKeyword, setAssigneeKeyword] = useState('');
  const [assigneeCount, setAssigneeCount] = useState(0);
  const [assigneePage, setAssigneePage] = useState(0);
  const [selectedAssignees, setSelectedAssignees] = useState<string[]>([]);
  const [assigneeLoading, setAssigneeLoading] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const eventGenerationRef = useRef(0);
  const eventControllerRef = useRef<AbortController | null>(null);
  const relatedGenerationRef = useRef(0);
  const changeGenerationRef = useRef(0);
  const currentIdRef = useRef(id);
  const detailScrollRef = useRef<HTMLDivElement | null>(null);
  const [renderedId, setRenderedId] = useState(id);
  const [detailRequest] = useState(createLatestRequest);
  const [relatedRequest] = useState(createLatestRequest);
  const [changeRequest] = useState(createLatestRequest);
  const [assigneeRequest] = useState(createLatestRequest);
  currentIdRef.current = id;
  const preferences = { locale: userInfo?.locale || 'en', timezone: userInfo?.timezone || 'Asia/Shanghai' };
  const levelMap = useMemo(() => new Map(levels.map((level) => [String(level.levelId), level])), [levels]);

  const closePicker = useCallback(() => {
    setPickerAction(null);
    setSelectedAssignees([]);
    setAssigneeSearch('');
    setAssigneeKeyword('');
    setAssignees([]);
    setAssigneeCount(0);
    setAssigneePage(0);
    assigneeRequest.cancel();
  }, [assigneeRequest]);

  const dismissPicker = useCallback(() => {
    if (!pickerAction || submitting) return false;
    closePicker();
    return true;
  }, [closePicker, pickerAction, submitting]);

  const loadDetail = useCallback(async (options?: { quiet?: boolean }) => {
    if (!Number.isInteger(id) || id <= 0) {
      setAlert(null);
      setStatus('missing');
      return null;
    }
    if (currentIdRef.current !== id) return null;
    if (!options?.quiet) setStatus('loading');
    const signal = detailRequest.start();
    try {
      const [detail, levelResult] = await Promise.all([getAlert(id, signal), listAlertLevels(signal).catch(() => [])]);
      if (signal.aborted || currentIdRef.current !== id) return null;
      setAlert(detail);
      setLevels(levelResult);
      setStatus('ready');
      return detail;
    } catch (error) {
      if (signal.aborted || currentIdRef.current !== id) return null;
      setAlert(null);
      setStatus(alertRequestErrorKind(error));
      return null;
    }
  }, [detailRequest, id]);

  useEffect(() => { void loadDetail(); }, [loadDetail]);

  useEffect(() => () => {
    detailRequest.cancel();
    changeRequest.cancel();
    relatedRequest.cancel();
  }, [changeRequest, detailRequest, relatedRequest]);

  const loadEvents = useCallback(async (targetPage = 1, append = false) => {
    if (!alert) return;
    const generation = eventGenerationRef.current;
    eventControllerRef.current?.abort();
    const controller = new AbortController();
    eventControllerRef.current = controller;
    dispatchEvent({ type: 'load-started', generation, page: targetPage, append });
    try {
      const result = await listAlertEvents(alert.id, targetPage, controller.signal);
      if (controller.signal.aborted || generation !== eventGenerationRef.current) return;
      dispatchEvent({ type: 'load-succeeded', generation, page: targetPage, append, result });
    } catch {
      if (controller.signal.aborted || generation !== eventGenerationRef.current) return;
      dispatchEvent({ type: 'load-failed', generation, page: targetPage, append });
    }
  }, [alert]);

  const invalidateEventRequests = useCallback(() => {
    const generation = eventGenerationRef.current + 1;
    eventGenerationRef.current = generation;
    eventControllerRef.current?.abort();
    return generation;
  }, []);

  useEffect(() => () => {
    invalidateEventRequests();
  }, [invalidateEventRequests]);

  const loadChanges = useCallback(async (alertId?: string) => {
    const targetId = alertId || alert?.alertId;
    if (!targetId) return;
    const requestAlertPk = currentIdRef.current;
    const generation = changeGenerationRef.current;
    const signal = changeRequest.start();
    setChangeStatus('loading');
    try {
      const result = await listAlertChanges(targetId, signal);
      if (isStaleAlertScopedResponse(
        { aborted: signal.aborted, generation, alertPk: requestAlertPk },
        { generation: changeGenerationRef.current, alertPk: currentIdRef.current },
      )) return;
      setChanges(result.items);
      setChangeStatus('ready');
    } catch (error) {
      if (isStaleAlertScopedResponse(
        { aborted: signal.aborted, generation, alertPk: requestAlertPk },
        { generation: changeGenerationRef.current, alertPk: currentIdRef.current },
      )) return;
      setChangeStatus(isPermissionDenied(error) ? 'forbidden' : 'error');
    }
  }, [alert, changeRequest]);

  const loadRelated = useCallback(async () => {
    if (!alert) return;
    const requestAlertPk = currentIdRef.current;
    const generation = relatedGenerationRef.current;
    const signal = relatedRequest.start();
    setRelatedStatus('loading');
    try {
      const result = await listRelatedAlerts(alert.id, signal);
      if (isStaleAlertScopedResponse(
        { aborted: signal.aborted, generation, alertPk: requestAlertPk },
        { generation: relatedGenerationRef.current, alertPk: currentIdRef.current },
      )) return;
      setRelated(result);
      setRelatedStatus('ready');
    } catch (error) {
      if (isStaleAlertScopedResponse(
        { aborted: signal.aborted, generation, alertPk: requestAlertPk },
        { generation: relatedGenerationRef.current, alertPk: currentIdRef.current },
      )) return;
      setRelated(null);
      setRelatedStatus(relatedAlertSectionErrorKind(error));
    }
  }, [alert, relatedRequest]);

  if (renderedId !== id) {
    setRenderedId(id);
    setActiveTab('summary');
    setAlert(null);
    setStatus(Number.isInteger(id) && id > 0 ? 'loading' : 'missing');
    setChanges([]);
    setChangeStatus('idle');
    setRelated(null);
    setRelatedStatus('idle');
    setSubmitting(false);
  }

  useEffect(() => {
    const nextEventGeneration = invalidateEventRequests();
    dispatchEvent({ type: 'reset', generation: nextEventGeneration });
    relatedGenerationRef.current += 1;
    relatedRequest.cancel();
    changeGenerationRef.current += 1;
    changeRequest.cancel();
    closePicker();
    if (detailScrollRef.current) detailScrollRef.current.scrollTop = 0;
  }, [changeRequest, closePicker, id, invalidateEventRequests, relatedRequest]);

  useEffect(() => {
    if (detailScrollRef.current) detailScrollRef.current.scrollTop = 0;
  }, [id, status]);

  useEffect(() => {
    if (activeTab === 'events' && eventState.status === 'idle') void loadEvents();
    if (activeTab === 'changes' && changeStatus === 'idle') void loadChanges();
    if (activeTab === 'related' && relatedStatus === 'idle') void loadRelated();
  }, [activeTab, changeStatus, eventState.status, loadChanges, loadEvents, loadRelated, relatedStatus]);

  const loadAssignees = useCallback(async (search: string, targetPage = 1, append = false) => {
    const signal = assigneeRequest.start();
    if (!append) setAssigneeLoading(true);
    try {
      const result = await listAssignees(search, targetPage, signal);
      if (signal.aborted) return;
      setAssignees((current) => append
        ? mergePage(current, result.items, (item) => item.username)
        : result.items);
      setAssigneeCount(result.count);
      setAssigneePage(targetPage);
    } catch {
      if (signal.aborted) return;
      if (!append) setAssignees([]);
      Toast.show({ icon: 'fail', content: t('todo.assigneeLoadFailed') });
    } finally {
      if (!signal.aborted) setAssigneeLoading(false);
    }
  }, [assigneeRequest, t]);

  useEffect(() => () => {
    assigneeRequest.cancel();
  }, [assigneeRequest]);

  const submitAssigneeSearch = (value: string) => {
    const next = value.trim();
    setAssigneeSearch(value);
    setAssigneeKeyword(next);
    setAssignees([]);
    setAssigneeCount(0);
    setAssigneePage(0);
    void loadAssignees(next, 1);
  };

  const clearAssigneeSearch = () => {
    setAssigneeSearch('');
    setAssigneeKeyword('');
    setAssignees([]);
    setAssigneeCount(0);
    setAssigneePage(0);
    void loadAssignees('', 1);
  };

  const runAction = async (action: AlertAction, selected: string[] = []) => {
    if (!alert || submitting) return;
    setSubmitting(true);
    const actionAlertPk = currentIdRef.current;
    const alertId = alert.alertId;
    const stillOnActionAlert = () => currentIdRef.current === actionAlertPk;
    try {
      const message = await performAlertAction(action, alertId, selected);
      invalidateMobileViewSnapshots(cacheScope, ['todo-root']);
      if (!stillOnActionAlert()) return;
      Toast.show({ icon: 'success', content: message || t('todo.actionSuccess') });
      closePicker();
      // 静默刷新详情，并立刻重拉变更记录（不依赖当前 Tab）
      if (!stillOnActionAlert()) return;
      const nextEventGeneration = invalidateEventRequests();
      await loadDetail({ quiet: true });
      if (!stillOnActionAlert()) return;
      dispatchEvent({ type: 'reset', generation: nextEventGeneration });
      relatedGenerationRef.current += 1;
      relatedRequest.cancel();
      setRelated(null);
      setRelatedStatus('idle');
      await loadChanges(alertId);
    } catch (error) {
      if (!stillOnActionAlert()) return;
      Toast.show({ icon: 'fail', content: error instanceof Error ? error.message : t('todo.actionFailed') });
      if (!stillOnActionAlert()) return;
      await loadDetail({ quiet: true });
    } finally {
      if (stillOnActionAlert()) setSubmitting(false);
    }
  };

  const handleAction = async (action: AlertAction) => {
    if (action === 'assign' || action === 'reassign') {
      setAssigneeSearch('');
      setAssigneeKeyword('');
      setSelectedAssignees([]);
      setAssignees([]);
      setAssigneeCount(0);
      setAssigneePage(0);
      setPickerAction(action);
      void loadAssignees('', 1);
      return;
    }
    if (action === 'acknowledge') {
      const confirmed = await Dialog.confirm({ content: t('todo.acknowledgeConfirm'), confirmText: t('todo.actions.acknowledge'), cancelText: t('common.cancel') });
      if (!confirmed) return;
    }
    if (action === 'close') {
      const confirmed = await Dialog.confirm({ content: t('todo.closeConfirm'), confirmText: t('todo.actions.close'), cancelText: t('common.cancel') });
      if (!confirmed) return;
    }
    await runAction(action);
  };

  const header = (
    <MobilePageHeader
      title={t('todo.detailTitle')}
      backHref="/todo"
      onBeforeBack={dismissPicker}
    />
  );

  if (status === 'loading') {
    return (
      <main className={styles.page}>
        {header}
        <MobileSkeleton label={t('common.loading')} variant="detail" rows={4} />
      </main>
    );
  }

  if (status !== 'ready' || !alert) {
    const recoverable = status === 'error';
    return (
      <main className={styles.page}>
        {header}
        <MobileResult
          kind={recoverable ? 'error' : 'permission'}
          title={
            status === 'forbidden'
              ? t('todo.detailForbidden')
              : status === 'missing'
                ? t('todo.detailMissing')
                : t('todo.detailLoadFailed')
          }
          description={recoverable ? t('todo.retryHint') : ''}
          actionLabel={recoverable ? t('common.retry') : undefined}
          onAction={recoverable ? () => void loadDetail() : undefined}
          action={!recoverable ? <Link className={styles.retry} href="/todo">{t('todo.backToTodo')}</Link> : undefined}
        />
      </main>
    );
  }

  const actions = availableAlertActions(alert, userInfo?.username || '', canAccess('todo', 'Edit'));
  const primaryAction = primaryAlertAction(actions);
  const secondaryActions = actions.filter((action) => action !== primaryAction);
  const level = levelMap.get(alert.levelId);
  const formatTime = (value: string) => value ? formatAccountDateTime(value, preferences) : '--';
  const objectDisplay = formatAlertObjectDisplay(alert, locale);
  const resource = objectDisplay.objectLines.join(locale.toLowerCase().startsWith('en') ? ', ' : '、') || '--';
  const operator = displayPlaceholder(alert.operatorDisplay);
  const owners = joinDisplayList(alert.owners, locale);
  const sourceNames = joinDisplayList(alert.sourceNames, locale);
  const pushSourceIds = joinDisplayList(alert.pushSourceIds, locale);
  const summaryStrip = [alert.duration || '--', resource, operator === '--' ? '' : operator].filter(Boolean).join(' · ');
  const notifyKey = alertNotifyStatusKey(alert.notifyStatus);
  const notifyLabel = formatAlertNotifyLabel(
    alert.notifyStatus,
    alert.notifyTotal,
    (key, fallback) => t(key, fallback),
    (count) => t('todo.notifyCount', undefined, { count }),
  );
  const detailFields: Array<[string, ReactNode]> = [
    [t('todo.fields.firstEvent'), formatTime(alert.firstEventTime)],
    [t('todo.fields.lastEvent'), formatTime(alert.lastEventTime)],
    [t('todo.fields.duration'), alert.duration || '--'],
    [t('todo.fields.operator'), operator],
    [t('todo.fields.owners'), owners],
    [t('todo.fields.notifyStatus'), (
      <span key="notifyStatus" className={styles.notifyStatusTag} data-status={notifyKey}>
        {notifyLabel}
      </span>
    )],
    [t('todo.fields.source'), sourceNames],
    [t('todo.fields.monitorSource'), pushSourceIds],
    ...(objectDisplay.hideObjectType ? [] : [[t('todo.fields.resourceType'), objectDisplay.objectType] as [string, ReactNode]]),
    [t('todo.fields.resourceName'), (
      <span key="object" className={styles.objectLines}>
        {objectDisplay.objectLines.map((line, index) => <span key={`${index}-${line}`}>{line}</span>)}
      </span>
    )],
  ];

  const sectionState = (sectionStatus: string, retry: () => void, forbidden = false) => (
    <MobileResult kind={forbidden ? 'permission' : 'error'} title={forbidden ? t('todo.noChangePermission') : t('todo.sectionLoadFailed')} description={forbidden ? '' : t('todo.retryHint')} actionLabel={forbidden ? undefined : t('common.retry')} onAction={forbidden ? undefined : retry} compact />
  );

  return (
    <main className={styles.page}>
      {header}
      <div className={styles.detailScroll} ref={detailScrollRef}>
        <section
          className={styles.summaryCard}
          data-status={alert.status}
        >
          <div className={styles.detailHeroTop}>
            <span
              className={styles.levelBadge}
              style={level?.color ? { color: level.color } : undefined}
            >
              <span className={styles.levelDot} />
              {level?.displayName || `L${alert.levelId}`}
            </span>
            <span className={styles.statusText}>{t(`todo.status.${alert.status}`, alert.status)}</span>
          </div>
          <h1 className={styles.detailTitle}>{alert.title}</h1>
          <div className={styles.detailFacts} aria-label={t('todo.sections.alertInfo')}>
            <span className={styles.summaryStrip}>{summaryStrip}</span>
          </div>
          <div className={styles.detailMeta}>
            <span className={styles.detailMetaItem}>
              <span className={styles.detailMetaLabel}>{t('todo.fields.source')}</span>
              <span className={styles.detailMetaValue}>{sourceNames}</span>
            </span>
            <span className={styles.detailMetaItem}>
              <span className={styles.detailMetaLabel}>{t('todo.fields.alertId')}</span>
              <span className={styles.detailMetaValue}>{alert.alertId}</span>
            </span>
          </div>
        </section>
        <Tabs className={styles.detailTabs} activeKey={activeTab} onChange={setActiveTab} stretch={false}>
          <Tabs.Tab key="summary" title={t('todo.sections.summary')} />
          <Tabs.Tab key="events" title={`${t('todo.sections.events')} (${alert.eventCount})`} />
          <Tabs.Tab key="changes" title={t('todo.sections.changes')} />
          <Tabs.Tab key="related" title={t('todo.sections.related')} />
        </Tabs>
        {activeTab === 'summary' && <section className={styles.sectionCard} aria-label={t('todo.sections.alertInfo')}><div className={styles.detailGrid}>{detailFields.map(([label, value]) => <Fragment key={label}><span className={styles.detailLabel}>{label}</span><span className={styles.detailValue}>{value}</span></Fragment>)}</div><div className={styles.contentBlock}><span className={styles.contentLabel}>{t('todo.fields.content')}</span>{alert.content || '--'}</div></section>}
        {activeTab === 'events' && (
          eventState.status === 'loading' ? (
            <MobileSkeleton label={t('common.loading')} variant="list" rows={3} compact />
          ) : eventState.status === 'error' ? (
            sectionState(eventState.status, () => void loadEvents(1, false))
          ) : eventState.items.length === 0 ? (
            <MobileResult kind="empty" title={t('todo.noEvents')} compact />
          ) : (
            <section className={styles.sectionCard}>
              <div className={styles.timeline}>
                {eventState.items.map((event) => (
                  <article className={styles.timelineItem} key={event.id}>
                    <strong className={styles.timelineTitle}>{event.title || event.eventId}</strong>
                    <span className={styles.timelineMeta}>{formatTime(event.receivedAt || event.startTime)} · {event.sourceName || '--'}</span>
                    <span className={styles.timelineBody}>{event.description || event.resourceName || '--'}</span>
                  </article>
                ))}
              </div>
              {eventState.failedPage !== null ? (
                <div className={styles.timelineLoadError} role="alert">
                  <span>{t('todo.sectionLoadFailed')}</span>
                  <button
                    type="button"
                    className={styles.timelineRetry}
                    disabled={eventState.loadingMore}
                    onClick={() => void loadEvents(eventState.failedPage!, true)}
                  >
                    {t('common.retry')}
                  </button>
                </div>
              ) : (
                <InfiniteScroll
                  hasMore={eventState.items.length < eventState.count}
                  loadMore={() => loadEvents(eventState.page + 1, true)}
                />
              )}
            </section>
          )
        )}
        {activeTab === 'changes' && (changeStatus === 'loading' ? <MobileSkeleton label={t('common.loading')} variant="list" rows={3} compact /> : changeStatus === 'forbidden' ? sectionState(changeStatus, () => undefined, true) : changeStatus === 'error' ? sectionState(changeStatus, () => void loadChanges()) : changes.length === 0 ? <MobileResult kind="empty" title={t('todo.noChanges')} compact /> : <section className={styles.sectionCard}><div className={styles.timeline}>{changes.map((change) => <article className={styles.timelineItem} key={change.id}><strong className={styles.timelineTitle}>{change.operatorObject || change.action}</strong><span className={styles.timelineMeta}>{formatTime(change.createdAt)} · {change.operator}</span><span className={styles.timelineBody}>{change.overview || '--'}</span></article>)}</div></section>)}
        {activeTab === 'related' && (
          <RelatedAlertsPanel
            status={relatedStatus}
            data={related}
            levelMap={levelMap}
            disabled={submitting}
            onRetry={() => void loadRelated()}
            onOpen={(relatedId) => {
              if (submitting) return;
              if (!isAlertPrimaryKey(relatedId)) return;
              router.push(`/todo/alerts/detail?id=${relatedId}`);
            }}
          />
        )}
      </div>
      {actions.length > 0 && primaryAction && (
        <div className={styles.actionBar}>
          <button
            type="button"
            disabled={submitting}
            className={`${styles.actionButton} ${styles.actionButtonPrimary}`}
            onClick={() => void handleAction(primaryAction)}
          >
            {t(`todo.actions.${primaryAction}`)}
          </button>
          {secondaryActions.length > 0 && (
            <div className={styles.secondaryActions} aria-label={t('todo.moreActions')}>
              {secondaryActions.map((action, index) => (
                <Fragment key={action}>
                  {index > 0 ? <span className={styles.secondaryActionSep} aria-hidden="true">·</span> : null}
                  <button
                    type="button"
                    disabled={submitting}
                    className={styles.secondaryActionLink}
                    onClick={() => void handleAction(action)}
                  >
                    {t(`todo.actions.${action}`)}
                  </button>
                </Fragment>
              ))}
            </div>
          )}
        </div>
      )}
      <Popup visible={Boolean(pickerAction)} onMaskClick={() => !submitting && closePicker()} bodyStyle={{ background: 'transparent' }}>
        <div className={styles.popup}>
          <div className={styles.popupHeader}><strong className={styles.popupTitle}>{t(`todo.actions.${pickerAction || 'assign'}`)}</strong><button type="button" className={styles.popupClose} onClick={closePicker} aria-label={t('common.cancel')}>{t('common.cancel')}</button></div>
          <div className={styles.popupSearch}>
            <MobileSearchBar
              size="page"
              value={assigneeSearch}
              onChange={setAssigneeSearch}
              onSearch={submitAssigneeSearch}
              onClear={clearAssigneeSearch}
              placeholder={t('todo.searchAssignee')}
            />
          </div>
          <div className={styles.assigneeList}>
            {assigneeLoading && assignees.length === 0 ? (
              <MobileSkeleton label={t('common.loading')} variant="list" rows={3} compact />
            ) : assignees.length === 0 ? (
              <MobileResult kind="empty" title={t('common.noData')} compact />
            ) : (
              <>
                {assignees.map((person) => (
                  <label className={styles.assigneeRow} key={person.username}>
                    <input
                      type="checkbox"
                      checked={selectedAssignees.includes(person.username)}
                      onChange={(event) => setSelectedAssignees((current) => event.target.checked
                        ? [...current, person.username]
                        : current.filter((username) => username !== person.username))}
                    />
                    <span className={styles.assigneeCopy}>
                      <span className={styles.assigneeName}>{person.displayName}</span>
                      <span className={styles.assigneeUsername}>{person.username}</span>
                    </span>
                  </label>
                ))}
                <InfiniteScroll
                  hasMore={assignees.length < assigneeCount}
                  loadMore={() => loadAssignees(assigneeKeyword, assigneePage + 1, true)}
                />
              </>
            )}
          </div>
          <div className={styles.popupFooter}><button type="button" className={`${styles.actionButton} ${styles.actionButtonPrimary}`} disabled={!selectedAssignees.length || submitting} onClick={() => pickerAction && void runAction(pickerAction, selectedAssignees)}>{submitting ? t('todo.submitting') : t('common.confirm')}</button></div>
        </div>
      </Popup>
    </main>
  );
}

export default function TodoAlertDetailPage() {
  const { t } = useTranslation();
  return <Suspense fallback={<MobileSkeleton label={t('common.loading')} variant="detail" rows={4} />}><TodoAlertDetailContent /></Suspense>;
}
