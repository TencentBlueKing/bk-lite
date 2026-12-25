'use client';

import React, { useRef, useState } from 'react';
import useCurrentEffect from '@/hooks/useCurrentEffect';
import { Spin, Alert, message } from 'antd';
import { useScreenAwareRouter } from '@/console-layout';
import StandardEmptyState from '@/components/standard-empty-state';
import { useTranslation } from '@/utils/i18n';
import { useThemeMode } from '@/theme';
import { useInstanceApi } from '@/app/cmdb/api/instance';
import usePermissions from '@/hooks/usePermissions';
import type { RackLayoutData, RackDevice } from '@/app/cmdb/types/rackRoom';
import { resolveCmdbInstUuid } from '@/app/cmdb/utils/instUuid';
import { RACK_TOP, U_PX, deviceColor, deviceTypeName, TECH } from '@/app/cmdb/utils/rackRoomLayout';
import LayoutPlaceModal, { type LayoutPlaceModalRef } from './layoutPlaceModal';
import {
  RACK_ROOM_ASSET_PERMISSION_PATH,
  canPlaceOnEmpty,
  occupiedUSet,
} from './rackRoomEdit';

interface Props {
  modelId: string;
  instUuid: string;
  embedded?: boolean;
  compare?: boolean;
  onDeviceClick?: (d: RackDevice) => void;
}

const FRAME_X = 58;
const FRAME_W = 366;
const INNER_X = FRAME_X + 28;
const INNER_W = FRAME_W - 56;
const DEV_X = INNER_X + 12;
const DEV_W = INNER_W - 24;
const SVG_W = FRAME_X + FRAME_W + 44;

const RackElevation: React.FC<Props> = ({ modelId, instUuid, embedded, compare, onDeviceClick }) => {
  const { t } = useTranslation();
  const { mode } = useThemeMode();
  const router = useScreenAwareRouter();
  const { getRackLayout } = useInstanceApi();
  const { hasPermission } = usePermissions(RACK_ROOM_ASSET_PERMISSION_PATH);
  const placeRef = useRef<LayoutPlaceModalRef>(null);
  const [loading, setLoading] = useState(false);
  const [data, setData] = useState<RackLayoutData | null>(null);
  const [reloadNonce, setReloadNonce] = useState(0);
  const isDark = mode === 'dark';
  const hasAdd = hasPermission(['Add']);
  const hasEdit = hasPermission(['Edit']);
  const canPlace = canPlaceOnEmpty({ hasAdd, hasEdit });

  useCurrentEffect(({ isCurrent }) => {
    if (!modelId || !instUuid) return;
    setLoading(true);
    getRackLayout(modelId, instUuid)
      .then((res: RackLayoutData) => isCurrent() && setData(res))
      .catch(() => isCurrent() && setData(null))
      .finally(() => isCurrent() && setLoading(false));
     
  }, [modelId, instUuid, reloadNonce]);

  const onDevice = (d: RackDevice) => {
    if (onDeviceClick) { onDeviceClick(d); return; }
    const deviceUuid = resolveCmdbInstUuid(d.inst_uuid);
    if (!deviceUuid) {
      message.warning('实例缺少合法 inst_uuid，请先完成 UUID 存量清洗');
      return;
    }
    const params = new URLSearchParams({
      icn: '', model_name: d.model_id, model_id: d.model_id,
      classification_id: '', inst_uuid: deviceUuid, inst_name: d.inst_name,
    }).toString();
    router.push(`/cmdb/assetData/detail/baseInfo?${params}`);
  };

  if (loading) {
    return (
      <div
        className="p-10 text-center"
        style={{ background: isDark ? '#141820' : TECH.bg1 }}
      >
        <Spin spinning />
      </div>
    );
  }
  if (!data || !data.u_count) {
    return <StandardEmptyState fill description={t('Model.noRackLayout')} />;
  }

  const u = data.u_count;
  const uPx = U_PX;
  const svgH = u * uPx + RACK_TOP * 2 + 8;
  const overlapIds = new Set(data.overlaps.flat());
  const yFor = (uStart: number, uSize: number) =>
    RACK_TOP + (u - (uStart + uSize - 1)) * uPx;
  const ruler = Array.from({ length: u }, (_, i) => i + 1);

  // 冲突设备分道：U 位重叠的设备改为并排半幅显示，互不完全遮挡
  const lane: Record<string, number> = {};
  const active: { end: number; lane: number }[] = [];
  [...data.placed].sort((a, b) => a.rack_u_start - b.rack_u_start).forEach((d) => {
    for (let i = active.length - 1; i >= 0; i--) {
      if (active[i].end < d.rack_u_start) active.splice(i, 1);
    }
    const used = new Set(active.map((x) => x.lane));
    let l = 0;
    while (used.has(l)) l += 1;
    lane[d.inst_uuid] = l;
    active.push({ end: d.u_end, lane: l });
  });

  const usedU = u - data.free_u;
  const occupied = occupiedUSet(data.placed);
  const svgId = (name: string) =>
    `rk-${name}-${instUuid.replace(/[^a-zA-Z0-9_-]/g, '')}`;
  const alerts = (
    <>
      {data.overlaps.length > 0 && (
        <Alert className="rk-alert" banner type="error" showIcon
          message={t('Model.rackUConflict')} />
      )}
      {data.unplaced.length > 0 && (
        <Alert className="rk-alert" banner type="warning" showIcon
          message={`${t('Model.rackUnplaced')}: ${data.unplaced.map((d) => d.inst_name).join('、')}`} />
      )}
    </>
  );

  return (
    <div className="rk-wrap" style={{ background: isDark ? '#141820' : TECH.bg1 }}>
      {/* 概览：总U / 已用 / 空闲 / 连续空闲U位 */}
      <div className="rk-ov">
        <span className="rk-ov-i"><b>{u}</b><i>{t('Model.rackTotalU')}</i></span>
        <span className="rk-ov-i"><b>{usedU}</b><i>{t('Model.rackUsedU')}</i></span>
        <span className="rk-ov-i"><b>{data.free_u}</b><i>{t('Model.rackFreeU')}</i></span>
        <span className="rk-ov-i hl"><b>{data.max_free_u}</b><i>{t('Model.rackContiguousFree')}</i></span>
      </div>
      {compare ? alerts : null}
      <div className="rk-scroll">
        <svg width={SVG_W} height={svgH} style={{ display: 'block', margin: '0 auto' }}>
          <defs>
            <linearGradient id={svgId('Frame')} x1="0" y1="0" x2="1" y2="0">
              <stop offset="0" stopColor={isDark ? '#18222e' : '#eef4fb'} />
              <stop offset="0.16" stopColor={isDark ? '#202b38' : '#f6f9fd'} />
              <stop offset="0.5" stopColor={isDark ? '#273342' : '#ffffff'} />
              <stop offset="0.84" stopColor={isDark ? '#202b38' : '#f6f9fd'} />
              <stop offset="1" stopColor={isDark ? '#18222e' : '#eef4fb'} />
            </linearGradient>
            <linearGradient id={svgId('Rail')} x1="0" y1="0" x2="1" y2="0">
              <stop offset="0" stopColor={isDark ? '#253241' : '#e3ebf5'} />
              <stop offset="0.5" stopColor={isDark ? '#151c26' : '#f8fafc'} />
              <stop offset="1" stopColor={isDark ? '#253241' : '#dce6f2'} />
            </linearGradient>
            <linearGradient id={svgId('Dev')} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0" stopColor={isDark ? '#1b2430' : '#ffffff'} />
              <stop offset="1" stopColor={isDark ? '#151d27' : '#f8fafc'} />
            </linearGradient>
            <linearGradient id={svgId('Inner')} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0" stopColor={isDark ? '#16202b' : '#ffffff'} />
              <stop offset="1" stopColor={isDark ? '#111821' : '#f6f9fd'} />
            </linearGradient>
            <filter id={svgId('SoftShadow')} x="-30%" y="-30%" width="160%" height="160%">
              <feDropShadow dx="0" dy={isDark ? '7' : '5'} stdDeviation={isDark ? '8' : '6'}
                floodColor={isDark ? '#000000' : '#1f334f'} floodOpacity={isDark ? '0.20' : '0.045'} />
            </filter>
          </defs>

          {/* 机柜外框 */}
          <rect x={FRAME_X - 6} y={RACK_TOP - 6} width={FRAME_W + 12} height={u * uPx + 12}
            rx={16} fill={`url(#${svgId('Frame')})`} stroke={isDark ? 'rgba(148,163,184,0.13)' : 'rgba(43,63,96,0.08)'}
            strokeWidth={0.8} filter={`url(#${svgId('SoftShadow')})`} />
          <rect x={INNER_X} y={RACK_TOP - 2} width={INNER_W} height={u * uPx + 4}
            rx={9} fill={`url(#${svgId('Inner')})`} stroke={isDark ? 'rgba(148,163,184,0.14)' : 'rgba(43,63,96,0.09)'} strokeWidth={0.75} />
          <rect x={DEV_X} y={RACK_TOP - 7} width={DEV_W} height={2}
            rx={2} fill={isDark ? 'rgba(148,163,184,0.16)' : 'rgba(43, 63, 96, 0.10)'} />
          <rect x={DEV_X} y={RACK_TOP + u * uPx + 7} width={DEV_W} height={2}
            rx={2} fill={isDark ? 'rgba(148,163,184,0.16)' : 'rgba(43, 63, 96, 0.10)'} />

          {/* 立柱导轨 + U 孔 */}
          <rect x={INNER_X} y={RACK_TOP} width={10} height={u * uPx} rx={3} fill={`url(#${svgId('Rail')})`} opacity={0.78} />
          <rect x={INNER_X + INNER_W - 10} y={RACK_TOP} width={10} height={u * uPx} rx={3} fill={`url(#${svgId('Rail')})`} opacity={0.78} />
          {Array.from({ length: u + 1 }).map((_, i) => (
            <line key={`line${i}`} x1={DEV_X} x2={DEV_X + DEV_W} y1={RACK_TOP + i * uPx} y2={RACK_TOP + i * uPx}
              stroke={isDark ? 'rgba(148,163,184,0.10)' : 'rgba(43,63,96,0.065)'} />
          ))}
          {Array.from({ length: u }).map((_, i) => (
            <g key={`h${i}`}>
              <circle cx={INNER_X + 5} cy={RACK_TOP + i * uPx + uPx / 2} r={1.4}
                fill={isDark ? '#8ea0b8' : '#9aa7bd'} opacity={isDark ? 0.34 : 0.38} />
              <circle cx={INNER_X + INNER_W - 5} cy={RACK_TOP + i * uPx + uPx / 2} r={1.4}
                fill={isDark ? '#8ea0b8' : '#9aa7bd'} opacity={isDark ? 0.34 : 0.38} />
            </g>
          ))}

          {/* U 标尺 */}
          {ruler.map((n) => (
            <text key={`u${n}`} x={INNER_X - 10} y={yFor(n, 1) + uPx / 2 + 3}
              textAnchor="end" fontSize={10} fill={isDark ? '#90a0b5' : TECH.textDim}
              style={{ fontFamily: 'ui-monospace, monospace' }}>{n}</text>
          ))}

          {/* 空 U 位 */}
          {canPlace && Array.from({ length: u }, (_, i) => i + 1).map((n) => {
            if (occupied.has(n)) return null;
            const y = yFor(n, 1);
            return (
              <rect
                key={`empty-u-${n}`}
                x={DEV_X}
                y={y + 1.5}
                width={DEV_W}
                height={Math.max(uPx - 3, 8)}
                rx={6}
                fill="transparent"
                style={{ cursor: 'pointer' }}
                onClick={() => {
                  placeRef.current?.show({
                    scope: 'rack',
                    containerInstUuid: instUuid,
                    uStart: n,
                  });
                }}
              />
            );
          })}

          {/* 设备 */}
          {data.placed.map((d) => {
            const y = yFor(d.rack_u_start, d.u_size);
            const bad = d.overflow || overlapIds.has(d.inst_uuid);
            const conflicted = overlapIds.has(d.inst_uuid);
            const l = lane[d.inst_uuid] || 0;
            const dx = conflicted ? DEV_X + (l % 2) * (DEV_W / 2) : DEV_X;
            const wDev = conflicted ? DEV_W / 2 - 2 : DEV_W;
            const tx = dx + 22;
            const c = deviceColor(d.model_id);
            const h = Math.max(d.u_size * uPx - 3, 8);
            const cy = y + h / 2;
            const lim = Math.max(5, Math.floor((wDev - 38) / 6.6));
            const clip = (s: string) => (s.length > lim ? `${s.slice(0, lim - 1)}…` : s);
            const twoLine = h > 30;
            return (
              <g key={d.inst_uuid} className="rk-dev" style={{ cursor: 'pointer' }}
                onClick={() => onDevice(d)}>
                <rect x={dx} y={y + 1.5} width={wDev} height={h} rx={6}
                  fill={`url(#${svgId('Dev')})`} stroke={bad ? TECH.danger : (isDark ? 'rgba(148,163,184,0.16)' : 'rgba(23,54,106,0.15)')}
                  strokeWidth={bad ? 1.5 : 0.8} />
                <rect x={dx + 5} y={y + 4} width={wDev - 10} height={Math.max(3, h * 0.28)} rx={5}
                  fill={isDark ? 'rgba(255,255,255,0.035)' : 'rgba(255,255,255,0.42)'} />
                <circle cx={dx + 12} cy={cy} r={3.4} fill={bad ? TECH.danger : c} opacity={0.16} />
                <circle cx={dx + 12} cy={cy} r={1.9} fill={bad ? TECH.danger : c} />
                <text x={tx} y={cy - (twoLine ? 4 : -3.5)} fontSize={11}
                  fill={isDark ? '#e5edf8' : TECH.text} dominantBaseline="middle">{clip(d.inst_name)}</text>
                {twoLine && (
                  <text x={tx} y={cy + 9} fontSize={9.5} fill={isDark ? '#90a0b5' : TECH.textDim}>
                    {clip(`${deviceTypeName(d.model_id, d.model_name)} · U${d.rack_u_start}-${d.u_end}`)}
                  </text>
                )}
              </g>
            );
          })}
        </svg>
      </div>

      {!compare ? alerts : null}

      <LayoutPlaceModal
        ref={placeRef}
        hasAdd={hasAdd}
        hasEdit={hasEdit}
        onPlaced={() => setReloadNonce((n) => n + 1)}
      />

      <style jsx>{`
        .rk-wrap {
          border-radius: ${embedded ? '0' : '10px'};
          border: ${embedded ? 'none' : `1px solid ${TECH.line}`};
          display: flex; flex-direction: column;
          overflow: hidden;
          color: ${isDark ? '#e5edf8' : TECH.text};
          box-shadow: ${embedded ? 'none' : (isDark ? '0 16px 36px rgba(0,0,0,0.22)' : '0 14px 34px rgba(31, 47, 75, 0.045)')};
          ${embedded ? '' : 'max-width: 420px; margin: 12px auto;'}
        }
        .rk-scroll {
          padding: 13px 8px 14px;
          background:
            linear-gradient(90deg, ${isDark ? 'rgba(140,160,190,0.075)' : 'rgba(58,83,125,0.045)'} 1px, transparent 1px),
            linear-gradient(0deg, ${isDark ? 'rgba(140,160,190,0.075)' : 'rgba(58,83,125,0.045)'} 1px, transparent 1px),
            ${isDark ? '#111821' : '#f9fcff'};
          background-size: 28px 28px;
        }
        .rk-ov {
          display: flex; gap: 8px; padding: 10px 14px;
          border-bottom: 1px solid ${isDark ? 'rgba(148,163,184,0.14)' : TECH.line};
          background: ${isDark ? '#141820' : '#ffffff'};
        }
        .rk-ov-i {
          flex: 1; display: flex; flex-direction: column; align-items: center;
          gap: 2px; padding: 7px 4px; border-radius: 8px;
          background: ${isDark ? 'rgba(255,255,255,0.035)' : '#f8fafc'};
          border: 1px solid ${isDark ? 'rgba(148,163,184,0.14)' : TECH.line};
        }
        .rk-ov-i :global(b) { font-size: 17px; font-weight: 760; color: ${isDark ? '#e5edf8' : TECH.text};
          font-family: ui-monospace, monospace; line-height: 1.1; }
        .rk-ov-i :global(i) { font-size: 11px; color: ${isDark ? '#90a0b5' : TECH.textDim}; font-style: normal; }
        .rk-ov-i.hl {
          background: ${isDark ? 'rgba(77,130,255,0.13)' : 'rgba(43,101,217,0.08)'};
          border-color: ${isDark ? 'rgba(122,168,255,0.28)' : 'rgba(43,101,217,0.32)'};
        }
        .rk-ov-i.hl :global(b) { color: ${isDark ? '#7aa8ff' : TECH.cyan}; }
        .rk-dev :global(rect),
        .rk-dev :global(text) { transition: fill .15s ease, stroke .15s ease; }
        .rk-dev:hover :global(text) { fill: ${TECH.cyan}; }
        .rk-alert {
          margin: 10px 12px 12px;
          border-radius: 8px;
        }
      `}</style>
    </div>
  );
};

export default RackElevation;
