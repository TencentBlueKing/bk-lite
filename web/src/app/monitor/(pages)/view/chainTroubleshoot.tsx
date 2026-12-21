'use client';

import React, { useEffect, useState } from 'react';
import { Button } from 'antd';
import {
  AimOutlined,
  ApiOutlined,
  ArrowRightOutlined,
  BellOutlined,
  CloudServerOutlined,
  ExportOutlined,
  LineChartOutlined,
} from '@ant-design/icons';
import { useTranslation } from '@/utils/i18n';
import { useLocalizedTime } from '@/hooks/useLocalizedTime';
import useViewApi from '@/app/monitor/api/view';
import { StatusToneBadge, StatusTone } from '@/app/monitor/utils/statusTone';
import { scanReasonText } from '@/app/monitor/utils/scanResult';
import { useMenus } from '@/context/menus';
import {
  adviceLinkIsVisible,
  adviceLinkLabel,
  type ChainAdviceLink,
} from './chainAdviceLink';

interface ChainHop {
  key: string;
  state: string;
  summary: string;
  reason?: string;
  next_step?: string;
  advice_kind?: 'action' | 'check' | 'wait' | '';
  advice_items?: string[];
  advice_links?: ChainAdviceLink[];
  evidence?: {
    lost_plugins?: string[];
    policies?: Array<Record<string, unknown>>;
    alerts?: Array<Record<string, unknown>>;
    reported_instance_ids?: string[];
  };
}

interface ChainPayload {
  diagnosed_at?: string | null;
  data_cached_at?: string | null;
  hops?: ChainHop[];
}

const HOP_TONE: Record<string, StatusTone> = {
  pass: 'success',
  warn: 'warning',
  stop: 'fail',
  na: 'neutral',
  pending: 'neutral',
  unchecked: 'neutral',
};

const SUMMARY_PREFIX: Record<string, string> = {
  access: '停在 接入 · ',
  collector: '停在 采集器 · ',
  data: '停在 数据 · ',
  scan: '停在 扫描 · ',
  notice: '停在 通知 · ',
};

const HOP_ICON: Record<string, React.ComponentType<{ className?: string }>> = {
  access: ApiOutlined,
  collector: CloudServerOutlined,
  data: LineChartOutlined,
  scan: AimOutlined,
  notice: BellOutlined,
};

const MARKER_TONE: Record<string, string> = {
  pass: 'border-[color-mix(in_srgb,var(--color-success)_32%,var(--color-border-1))] bg-[color-mix(in_srgb,var(--color-success)_14%,var(--color-bg))] text-[var(--color-success)]',
  warn: 'border-[color-mix(in_srgb,var(--color-warning)_36%,var(--color-border-1))] bg-[color-mix(in_srgb,var(--color-warning)_16%,var(--color-bg))] text-[var(--color-warning)]',
  stop: 'border-[color-mix(in_srgb,var(--color-fail)_36%,var(--color-border-1))] bg-[color-mix(in_srgb,var(--color-fail)_12%,var(--color-bg))] text-[var(--color-fail)]',
};

const PLATE_TONE: Record<string, string> = {
  stop: 'bg-[color-mix(in_srgb,var(--color-fail)_8%,var(--color-bg))]',
  warn: 'bg-[color-mix(in_srgb,var(--color-warning)_12%,var(--color-bg))]',
};

const PLATE_ICON_TONE: Record<string, string> = {
  stop: 'bg-[color-mix(in_srgb,var(--color-fail)_14%,var(--color-bg))] text-[var(--color-fail)]',
  warn: 'bg-[color-mix(in_srgb,var(--color-warning)_18%,var(--color-bg))] text-[var(--color-warning)]',
};

const CHIP_TONE: Record<string, string> = {
  stop: 'bg-[color-mix(in_srgb,var(--color-fail)_10%,var(--color-bg))] text-[var(--color-fail)]',
  warn: 'bg-[color-mix(in_srgb,var(--color-warning)_14%,var(--color-bg))] text-[var(--color-warning)]',
};

const SHORT_CONCLUSION = 16;

const ADVICE_TITLE: Record<string, string> = {
  action: 'monitor.views.chainAdviceAction',
  check: 'monitor.views.chainAdviceCheck',
  wait: 'monitor.views.chainAdviceWait',
};

export function hopConclusion(summary: string, hopKey: string) {
  const prefix = SUMMARY_PREFIX[hopKey];
  if (prefix && summary.startsWith(prefix)) {
    return summary.slice(prefix.length);
  }
  return summary;
}

function hasEvidence(hop: ChainHop) {
  const evidence = hop.evidence;
  if (!evidence) return false;
  return Boolean(
    evidence.lost_plugins?.length ||
      evidence.policies?.length ||
      evidence.alerts?.length ||
      evidence.reported_instance_ids?.length
  );
}

export function adviceView(hop: ChainHop) {
  const listed = (hop.advice_items || []).map((item) => item.trim()).filter(Boolean);
  const items = listed.length ? listed : hop.next_step?.trim() ? [hop.next_step.trim()] : [];
  if (!items.length) return null;
  const kind = hop.advice_kind === 'check' || hop.advice_kind === 'wait' || hop.advice_kind === 'action'
    ? hop.advice_kind
    : items.length > 1
      ? 'check'
      : 'action';
  return { kind, items };
}

export function hopIsExpanded(hop: ChainHop) {
  if (hop.state === 'pending' || hop.state === 'unchecked') return false;
  if (hop.state === 'stop' || hop.state === 'warn') return true;
  return adviceView(hop) !== null || hasEvidence(hop);
}

function sentenceLinks(links: ChainAdviceLink[], index: number) {
  return links.filter((link) => (
    (link.item_index ?? 0) === index && link.kind !== 'policy' && link.kind !== 'channel'
  ));
}

function policyLinkFor(links: ChainAdviceLink[], policyId: unknown) {
  return links.find((link) => (
    link.kind === 'policy' && String(link.policy_id ?? '') === String(policyId ?? '')
  ));
}

function NewTabLink({ href, label, className }: { href: string; label: string; className: string }) {
  const { t } = useTranslation();
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener"
      title={t('monitor.views.chainAdviceNewTab')}
      className={className}
    >
      <span className="min-w-0">{label}</span>
      <ExportOutlined aria-hidden className="text-[11px]" />
    </a>
  );
}

function AdviceAnchors({ links }: { links: ChainAdviceLink[] }) {
  const { t } = useTranslation();
  const { configMenus } = useMenus();
  const visible = links.flatMap((link, index) => {
    const href = adviceLinkIsVisible(link, configMenus);
    const label = adviceLinkLabel(link, t);
    if (!href || !label) return [];
    return [{
      href,
      label,
      key: [link.kind, link.purpose, link.item_index, link.node_id, link.policy_id, index].join(':'),
    }];
  });
  if (!visible.length) return null;
  return (
    <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1">
      {visible.map((item) => (
        <NewTabLink
          key={item.key}
          href={item.href}
          label={item.label}
          className="inline-flex min-w-0 items-center gap-1 text-[13px] leading-5 text-[var(--color-primary)] hover:underline"
        />
      ))}
    </div>
  );
}

function visibleLabel(name: unknown, rawId: unknown) {
  const text = String(name || '').trim();
  const raw = String(rawId ?? '').trim();
  if (!text || text === raw) return '—';
  return text;
}

function focusLabel(hop: ChainHop, policyId?: string, alertId?: string) {
  if (hop.key === 'scan' && policyId) {
    const policy = (hop.evidence?.policies || []).find((item) => String(item.id) === String(policyId));
    const name = String(policy?.name || '').trim();
    return name && name !== String(policy?.id ?? '') ? name : '';
  }
  if (hop.key === 'notice' && alertId) {
    const alert = (hop.evidence?.alerts || []).find((item) => String(item.alert_id) === String(alertId));
    const title = String(alert?.title || '').trim();
    return title && title !== String(alertId) ? title : '';
  }
  return '';
}

function alertChannels(alert: Record<string, unknown>) {
  const result = alert.notice_result;
  if (!result || typeof result !== 'object') return [];
  const channels = (result as { channels?: unknown }).channels;
  if (!Array.isArray(channels)) return [];
  return channels.filter((item): item is Record<string, unknown> => Boolean(item) && typeof item === 'object');
}

function ChainTimelineSkeleton() {
  return (
    <div className="grid grid-cols-5 gap-2" aria-hidden>
      {Array.from({ length: 5 }, (_, index) => (
        <div key={index} className="flex flex-col items-center gap-2">
          <span className="h-8 w-8 animate-neutral-pulse rounded-full bg-[var(--color-fill-2)]" />
          <span className="h-3 w-8 animate-neutral-pulse rounded bg-[var(--color-fill-2)]" />
        </div>
      ))}
    </div>
  );
}

function trackEndIndex(hops: ChainHop[]) {
  const blocked = hops.findIndex(
    (hop) => hop.state === 'stop' || hop.state === 'warn' || hop.state === 'pending' || hop.state === 'unchecked'
  );
  if (blocked === -1) return Math.max(hops.length - 1, 0);
  return blocked;
}

const ChainTroubleshoot: React.FC<{
  monitorObject: React.Key;
  instanceId: string;
  focusHop?: string;
  policyId?: string;
  alertId?: string;
}> = ({ monitorObject, instanceId, focusHop, policyId, alertId }) => {
  const { t } = useTranslation();
  const { convertToLocalizedTime } = useLocalizedTime();
  const { getInstanceChain, diagnoseInstanceChain } = useViewApi();
  const [payload, setPayload] = useState<ChainPayload | null>(null);
  const [loading, setLoading] = useState(false);
  const [diagnosing, setDiagnosing] = useState(false);
  const [failed, setFailed] = useState(false);
  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {
    if (!instanceId) return undefined;
    let cancelled = false;
    setLoading(true);
    setFailed(false);
    const sourceHop = (focusHop === 'scan' && policyId) || (focusHop === 'notice' && alertId) ? focusHop : undefined;
    getInstanceChain(monitorObject, instanceId, sourceHop)
      .then((data: ChainPayload) => {
        if (!cancelled) setPayload(data);
      })
      .catch(() => {
        if (!cancelled) {
          setPayload(null);
          setFailed(true);
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [getInstanceChain, instanceId, monitorObject, focusHop, policyId, alertId, reloadKey]);

  const hops = payload?.hops || [];
  const blocked = hops.some(
    (hop) => (hop.key === 'access' || hop.key === 'collector') && hop.state === 'stop'
  );

  const diagnose = async () => {
    setDiagnosing(true);
    try {
      setPayload(await diagnoseInstanceChain(monitorObject, instanceId));
    } finally {
      setDiagnosing(false);
    }
  };

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-auto">
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0">
          <p className="m-0 text-pretty text-[13px] leading-5 text-[var(--color-text-3)]">
            {blocked ? t('monitor.views.chainIntroBlocked') : t('monitor.views.chainIntro')}
          </p>
          {payload?.diagnosed_at ? (
            <p className="m-0 mt-1 text-[12px] tabular-nums text-[var(--color-text-4)]">
              {t('monitor.views.chainDiagnosedAt')} {convertToLocalizedTime(payload.diagnosed_at)}
              {payload.data_cached_at
                ? ` · ${t('monitor.views.chainCachedAt')} ${convertToLocalizedTime(payload.data_cached_at)}`
                : ''}
            </p>
          ) : null}
        </div>
        <Button
          type="primary"
          size="small"
          autoInsertSpace={false}
          className="shrink-0"
          disabled={blocked || loading}
          loading={diagnosing}
          onClick={diagnose}
        >
          {t('monitor.views.chainDiagnose')}
        </Button>
      </div>
      {loading && !payload ? <ChainTimelineSkeleton /> : null}
      {!loading && failed && !payload ? (
        <div className="flex items-center justify-between gap-3 rounded-md bg-[var(--color-fill-1)]/35 px-3 py-2">
          <span className="text-[13px] text-[var(--color-text-2)]">{t('monitor.views.chainLoadFailed')}</span>
          <Button size="small" autoInsertSpace={false} onClick={() => setReloadKey((value) => value + 1)}>
            {t('monitor.views.chainRetry')}
          </Button>
        </div>
      ) : null}
      {hops.length ? (
        <ChainTrack hops={hops} label={t('monitor.views.chainTroubleshoot')} />
      ) : null}
      {hops.some(hopIsExpanded) ? (
        <div className="flex flex-col gap-3">
          {hops.filter(hopIsExpanded).map((hop) => (
            <ChainHopCard
              key={hop.key}
              hop={hop}
              focused={focusHop === hop.key}
              policyId={policyId}
              alertId={alertId}
            />
          ))}
        </div>
      ) : null}
    </div>
  );
};

function HopGlyph({ hopKey, state, compact = false }: { hopKey: string; state: string; compact?: boolean }) {
  const Icon = HOP_ICON[hopKey] || ApiOutlined;
  const box = compact ? 'h-6 w-6' : 'h-8 w-8';
  const tone = MARKER_TONE[state] || 'border-[var(--color-border-2)] bg-[var(--color-bg)] text-[var(--color-text-4)]';
  return (
    <span className={`relative z-10 flex shrink-0 items-center justify-center rounded-full border ${box} ${tone}`}>
      <Icon className={compact ? 'text-[12px]' : 'text-[15px]'} />
    </span>
  );
}

function ChainTrack({ hops, label }: { hops: ChainHop[]; label: string }) {
  const { t } = useTranslation();
  const endIndex = trackEndIndex(hops);
  const lineWidth = hops.length > 1 ? (endIndex / (hops.length - 1)) * 80 : 0;

  return (
    <ol className="relative m-0 grid list-none grid-cols-5 p-0" aria-label={label}>
      <span aria-hidden className="absolute left-[10%] top-4 z-0 h-0.5 w-[80%] bg-[var(--color-border-2)]/80" />
      {lineWidth > 0 ? (
        <span
          aria-hidden
          className="absolute left-[10%] top-4 z-0 h-0.5 bg-[var(--color-success)]"
          style={{ width: `${lineWidth}%` }}
        />
      ) : null}
      {hops.map((hop) => {
        const expanded = hopIsExpanded(hop);
        const quiet = hop.state === 'pending' || hop.state === 'unchecked';
        const conclusion = hopConclusion(hop.summary, hop.key);
        const shortConclusion = conclusion.length > 0 && conclusion.length <= SHORT_CONCLUSION;
        const caption = quiet
          ? ''
          : expanded && shortConclusion
            ? conclusion
            : expanded
              ? t(`monitor.views.chainState.${hop.state}`)
              : hop.summary;
        const captionTone =
          hop.state === 'stop'
            ? 'font-medium text-[var(--color-fail)]'
            : hop.state === 'warn'
              ? 'font-medium text-[var(--color-warning)]'
              : 'text-[var(--color-text-3)]';
        return (
          <li
            key={hop.key}
            data-hop={hop.key}
            data-expanded={expanded ? 'true' : 'false'}
            aria-current={hop.state === 'stop' ? 'step' : undefined}
            className="relative flex flex-col items-center px-0.5 text-center"
          >
            <HopGlyph hopKey={hop.key} state={hop.state} />
            <span
              className={`mt-1.5 text-[12px] leading-4 ${
                quiet ? 'text-[var(--color-text-3)]' : 'font-medium text-[var(--color-text-1)]'
              }`}
            >
              {t(`monitor.views.chainHop.${hop.key}`)}
            </span>
            {caption ? (
              <span className={`mt-0.5 line-clamp-3 text-[11px] leading-4 ${captionTone}`}>{caption}</span>
            ) : (
              <span className="sr-only">{t(`monitor.views.chainState.${hop.state}`)}</span>
            )}
          </li>
        );
      })}
    </ol>
  );
}

function ChainHopCard({
  hop,
  focused,
  policyId,
  alertId,
}: {
  hop: ChainHop;
  focused: boolean;
  policyId?: string;
  alertId?: string;
}) {
  const { t } = useTranslation();
  const { configMenus } = useMenus();
  const adviceLinks = hop.advice_links || [];
  const name = t(`monitor.views.chainHop.${hop.key}`);
  const conclusion = hopConclusion(hop.summary, hop.key);
  const lostPlugins = (hop.evidence?.lost_plugins || []).filter(Boolean);
  const pluginText = lostPlugins.join('、');
  const showReason = Boolean(hop.reason) && hop.reason !== hop.summary && hop.reason !== conclusion && hop.reason !== pluginText;
  const showPlugins = Boolean(pluginText) && pluginText !== conclusion && pluginText !== hop.reason;
  const shortFinding = conclusion.length > 0 && conclusion.length <= SHORT_CONCLUSION && !showReason && !showPlugins;
  const advice = adviceView(hop);
  const marker = focusLabel(hop, policyId, alertId);
  const plate = PLATE_TONE[hop.state] || 'bg-[color-mix(in_srgb,var(--color-primary)_8%,var(--color-bg))]';
  const plateIcon = PLATE_ICON_TONE[hop.state] || 'bg-[color-mix(in_srgb,var(--color-primary)_14%,var(--color-bg))] text-[var(--color-primary)]';

  return (
    <section
      className={`overflow-hidden rounded-lg border border-[var(--color-border-1)] bg-[var(--color-bg)] shadow-[0_1px_3px_rgba(0,0,0,0.03)] ${
        focused ? 'ring-1 ring-[var(--color-primary)]' : ''
      }`}
    >
      <div className="flex items-center justify-between gap-2 border-b border-[var(--color-border-1)] bg-[var(--color-fill-1)]/35 px-3 py-2">
        <span className="flex min-w-0 items-center gap-2">
          <HopGlyph hopKey={hop.key} state={hop.state} compact />
          <span className="truncate text-[13px] font-semibold text-[var(--color-text-1)]">{name}</span>
        </span>
        <span className="flex shrink-0 items-center gap-2">
          {marker ? <span className="text-[12px] tabular-nums text-[var(--color-text-3)]">{marker}</span> : null}
          <StatusToneBadge tone={HOP_TONE[hop.state] || 'neutral'} label={t(`monitor.views.chainState.${hop.state}`)} />
        </span>
      </div>
      <div className="px-3 py-3">
        {shortFinding ? (
          <span
            className={`inline-flex items-center rounded-md px-2 py-0.5 text-[12px] font-medium ${
              CHIP_TONE[hop.state] || 'bg-[var(--color-fill-1)]/60 text-[var(--color-text-1)]'
            }`}
          >
            {conclusion}
          </span>
        ) : conclusion ? (
          <p className="m-0 text-[13px] leading-5 text-[var(--color-text-1)]">{conclusion}</p>
        ) : null}
        {showReason ? <p className="m-0 mt-2 text-[13px] leading-5 text-[var(--color-text-2)]">{hop.reason}</p> : null}
        {showPlugins ? <p className="m-0 mt-2 text-[13px] leading-5 text-[var(--color-text-2)]">{pluginText}</p> : null}
        {hop.evidence?.policies?.length ? (
          <div className="mt-2 flex flex-col gap-1">
            {hop.evidence.policies.map((policy) => {
              const linked = policyLinkFor(adviceLinks, policy.id);
              const href = linked ? adviceLinkIsVisible(linked, configMenus) : null;
              const policyName = visibleLabel(policy.name, policy.id);
              const detail = policy.last_scan_detail;
              const reason = linked && String(policy.last_scan_result || '') === 'failed'
                ? scanReasonText(
                  detail && typeof detail === 'object' ? detail as Record<string, unknown> : {},
                  (key) => t(key)
                )
                : '';
              return (
                <div
                  key={String(policy.id)}
                  className="rounded-md bg-[var(--color-fill-1)]/35 px-3 py-1.5 text-[12px] leading-5 text-[var(--color-text-2)]"
                >
                  {href ? (
                    <NewTabLink
                      href={href}
                      label={policyName}
                      className="inline-flex items-center gap-1 font-medium text-[var(--color-primary)] hover:underline"
                    />
                  ) : (
                    <span className="text-[var(--color-text-1)]">{policyName}</span>
                  )}
                  {' · '}
                  {policy.last_scan_result ? t(`monitor.events.scanResult.${String(policy.last_scan_result)}`) : '--'}
                  {reason && reason !== '--' ? (
                    <span className="mt-0.5 block text-[var(--color-text-3)]">{reason}</span>
                  ) : null}
                </div>
              );
            })}
          </div>
        ) : null}
        {hop.evidence?.alerts?.length ? (
          <div className="mt-2 flex flex-col gap-1">
            {hop.evidence.alerts.map((alert) => (
              <NoticeAlert key={String(alert.alert_id)} alert={alert} />
            ))}
          </div>
        ) : null}
        {advice ? (
          <div className={`flex gap-2.5 rounded-lg px-3 py-2.5 ${conclusion || showReason || showPlugins ? 'mt-3' : ''} ${plate}`}>
            <span className={`mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full ${plateIcon}`}>
              <ArrowRightOutlined className="text-[12px]" />
            </span>
            <div className="min-w-0">
              <div className="text-[11px] font-medium text-[var(--color-text-3)]">{t(ADVICE_TITLE[advice.kind])}</div>
              {advice.kind === 'check' ? (
                <ol className="m-0 mt-0.5 list-decimal space-y-1 pl-4 text-[13px] font-medium leading-5 text-[var(--color-text-1)]">
                  {advice.items.map((item, index) => (
                    <li key={`${index}-${item}`}>
                      {item}
                      <AdviceAnchors links={sentenceLinks(adviceLinks, index)} />
                    </li>
                  ))}
                </ol>
              ) : (
                <div className="mt-0.5 text-[13px] font-medium leading-5 text-[var(--color-text-1)]">
                  {advice.items[0]}
                  <AdviceAnchors links={sentenceLinks(adviceLinks, 0)} />
                </div>
              )}
            </div>
          </div>
        ) : null}
        <AdviceAnchors links={adviceLinks.filter((link) => link.kind === 'channel').slice(0, 1)} />
      </div>
    </section>
  );
}

function NoticeAlert({ alert }: { alert: Record<string, unknown> }) {
  const { t } = useTranslation();
  const channels = alertChannels(alert);
  const title = String(alert.title || '').trim();
  const state = alert.notice_state ? t(`monitor.events.noticeState.${String(alert.notice_state)}`) : '';
  const heading = [title && title !== String(alert.alert_id ?? '') ? title : '', state].filter(Boolean).join(' · ');
  return (
    <div className="rounded-md bg-[var(--color-fill-1)]/35 px-3 py-1.5 text-[12px] leading-5">
      {heading ? <div className="text-[var(--color-text-1)]">{heading}</div> : null}
      {channels.map((channel, index) => (
        <div key={String(channel.channel_id ?? index)} className="text-[var(--color-text-2)]">
          {String(channel.name || '')} {t(`monitor.events.noticeChannelStatus.${String(channel.status)}`)}
          {channel.next_step ? <span className="text-[var(--color-text-3)]"> · {String(channel.next_step)}</span> : null}
        </div>
      ))}
    </div>
  );
}

export default ChainTroubleshoot;
