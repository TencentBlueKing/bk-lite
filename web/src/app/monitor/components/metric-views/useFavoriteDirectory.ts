'use client';

import { useEffect, useRef, useState } from 'react';
import useCurrentEffect from '@/hooks/useCurrentEffect';
import { Modal, message } from 'antd';
import { useTranslation } from '@/utils/i18n';
import type { IndexViewItem, MetricItem } from '@/app/monitor/types';
import {
  canQueryDirectoryMetrics,
  countEffectiveFavorites,
  favoriteHabitKey,
  favoritesOnAfterCatalogChange,
  isFavoriteOverLimit,
  parseFavoriteHabit,
  resolveFavoriteToggle,
  selectionIncludesUnfavorited,
  type FavoriteHabit,
} from './metricFavorites';

function catalogIdentityOf(objectId: string, pluginId: string, instanceId: string): string {
  return `${objectId}\0${pluginId}\0${instanceId}`;
}

/** 目录身份变了就重新等待；只有 settle 同一个身份才算目录已经落地。 */
export function useCatalogGate(identity: string) {
  const [settledIdentity, setSettledIdentity] = useState('');
  const settleCatalog = (id: string) => {
    setSettledIdentity(id);
  };
  return {
    catalogPending: settledIdentity !== identity,
    settleCatalog,
  };
}

export function useFavoriteDirectory(input: {
  favoriteObjectId: string;
  pluginId: string;
  /** 完整目录。搜索下拉选中后的 metricData 不能拿来计数，否则数量会跟着选中项跳动。 */
  groups: IndexViewItem[];
  catalogBusy: boolean;
  instanceId: string;
  getUserHabit: (habitKey: string) => Promise<unknown>;
  saveUserHabit: (habitKey: string, habitValue: Record<string, unknown>) => Promise<unknown>;
}) {
  const { t } = useTranslation();
  const tRef = useRef(t);
  tRef.current = t;
  const [favoriteKeys, setFavoriteKeys] = useState<string[]>([]);
  const [favoritesOn, setFavoritesOn] = useState(false);
  const [favoritesReady, setFavoritesReady] = useState(false);
  const [favoritesLoadFailed, setFavoritesLoadFailed] = useState(false);
  const [habitObjectId, setHabitObjectId] = useState('');
  const [decisionIdentity, setDecisionIdentity] = useState('');
  const favoriteStateRef = useRef({ keys: [] as string[], favoritesOn: false });
  const favoriteAckedRef = useRef({ keys: [] as string[], favoritesOn: false });
  const favoriteSaveQueueRef = useRef(Promise.resolve());
  const dismissedRef = useRef(false);
  const groupsRef = useRef(input.groups);
  const pluginIdRef = useRef(input.pluginId);
  groupsRef.current = input.groups;
  pluginIdRef.current = input.pluginId;
  const catalogIdentity = catalogIdentityOf(input.favoriteObjectId, input.pluginId, input.instanceId);
  const identityRef = useRef(catalogIdentity);
  if (identityRef.current !== catalogIdentity) {
    const previous = identityRef.current.split('\0');
    const next = catalogIdentity.split('\0');
    if (previous[0] !== next[0] || previous[2] !== next[2]) {
      dismissedRef.current = false;
    }
    identityRef.current = catalogIdentity;
  }
  const favoriteKeySet = new Set(favoriteKeys);
  const effectiveFavoriteCount = countEffectiveFavorites({
    groups: input.groups,
    pluginId: input.pluginId,
    favoriteKeys: favoriteKeySet,
  });
  const habitReady = favoritesReady && habitObjectId === input.favoriteObjectId;
  const queriesReady = canQueryDirectoryMetrics({
    favoriteObjectId: input.favoriteObjectId,
    favoritesReady: habitReady,
    bootstrapReady: decisionIdentity === catalogIdentity,
  });

  useCurrentEffect(({ isCurrent }) => {
    dismissedRef.current = false;
    if (!input.favoriteObjectId) {
      setFavoriteKeys([]);
      setFavoritesOn(false);
      setFavoritesReady(false);
      setFavoritesLoadFailed(false);
      setHabitObjectId('');
      favoriteStateRef.current = { keys: [], favoritesOn: false };
      return;
    }
    setFavoriteKeys([]);
    setFavoritesOn(false);
    setFavoritesReady(false);
    setFavoritesLoadFailed(false);
    setHabitObjectId('');
    favoriteStateRef.current = { keys: [], favoritesOn: false };
    favoriteAckedRef.current = { keys: [], favoritesOn: false };
    const habitKey = favoriteHabitKey(input.favoriteObjectId);
    input.getUserHabit(habitKey)
      .then((raw) => {
        if (!isCurrent()) {
          return;
        }
        const parsed = parseFavoriteHabit(raw);
        favoriteStateRef.current = { keys: parsed.keys, favoritesOn: false };
        favoriteAckedRef.current = { keys: parsed.keys.slice(), favoritesOn: false };
        setFavoriteKeys(parsed.keys);
        setFavoritesOn(false);
        setHabitObjectId(input.favoriteObjectId);
        setFavoritesReady(true);
      })
      .catch(() => {
        if (!isCurrent()) {
          return;
        }
        setFavoritesLoadFailed(true);
        setHabitObjectId(input.favoriteObjectId);
        setFavoritesReady(true);
        message.error(tRef.current('common.operationFailed', '操作失败'));
      });
  }, [input.favoriteObjectId, input.getUserHabit]);

  useEffect(() => {
    if (!input.favoriteObjectId || !favoritesReady || habitObjectId !== input.favoriteObjectId || input.catalogBusy) {
      return;
    }
    if (decisionIdentity === catalogIdentity) {
      return;
    }
    const count = favoritesLoadFailed
      ? 0
      : countEffectiveFavorites({
        groups: input.groups,
        pluginId: input.pluginId,
        favoriteKeys: new Set(favoriteKeys),
      });
    const nextOn = !favoritesLoadFailed && !dismissedRef.current && count > 0;
    favoriteStateRef.current = {
      keys: favoriteStateRef.current.keys.slice(),
      favoritesOn: nextOn,
    };
    setFavoritesOn(nextOn);
    setDecisionIdentity(catalogIdentity);
  }, [
    catalogIdentity,
    decisionIdentity,
    input.favoriteObjectId,
    input.catalogBusy,
    input.groups,
    input.pluginId,
    favoritesReady,
    favoritesLoadFailed,
    habitObjectId,
    favoriteKeys,
  ]);

  const queueFavoriteSave = (snapshot: FavoriteHabit) => {
    const habitKey = favoriteHabitKey(input.favoriteObjectId);
    favoriteSaveQueueRef.current = favoriteSaveQueueRef.current
      .catch(() => undefined)
      .then(async () => {
        try {
          await input.saveUserHabit(habitKey, {
            version: snapshot.version,
            keys: snapshot.keys,
            favoritesOn: snapshot.favoritesOn,
          });
          favoriteAckedRef.current = {
            keys: snapshot.keys.slice(),
            favoritesOn: snapshot.favoritesOn,
          };
        } catch {
          const current = favoriteStateRef.current;
          const same = current.favoritesOn === snapshot.favoritesOn
            && current.keys.join('\0') === snapshot.keys.join('\0');
          if (same) {
            const acked = favoriteAckedRef.current;
            favoriteStateRef.current = { keys: acked.keys.slice(), favoritesOn: acked.favoritesOn };
            setFavoriteKeys(acked.keys.slice());
            setFavoritesOn(acked.favoritesOn);
          }
          message.error(tRef.current('common.operationFailed', '操作失败'));
        }
      });
  };

  const applyFavoriteHabit = (next: FavoriteHabit) => {
    if (isFavoriteOverLimit(next)) {
      message.warning(tRef.current('monitor.views.favoriteLimit', '关注数量已达上限，请先取消部分关注'));
      return false;
    }
    const effectiveCount = countEffectiveFavorites({
      groups: groupsRef.current,
      pluginId: pluginIdRef.current,
      favoriteKeys: new Set(next.keys),
    });
    const favoritesOnNext = favoritesOnAfterCatalogChange({
      favoritesOn: next.favoritesOn,
      effectiveCount,
    });
    const habit: FavoriteHabit = { ...next, favoritesOn: favoritesOnNext };
    favoriteStateRef.current = { keys: habit.keys.slice(), favoritesOn: habit.favoritesOn };
    setFavoriteKeys(habit.keys);
    setFavoritesOn(habit.favoritesOn);
    queueFavoriteSave(habit);
    return true;
  };

  const handleFavoritesSwitch = (on: boolean, selectedNames: readonly string[] = []) => {
    if (!habitReady || favoritesLoadFailed || !input.favoriteObjectId || decisionIdentity !== catalogIdentity) {
      return false;
    }
    if (on && effectiveFavoriteCount <= 0) {
      message.info(tRef.current(
        'monitor.views.favoriteNoneYet',
        '暂无已关注的指标，请先去关注指标',
      ));
      return false;
    }
    const clearSelection = on && selectionIncludesUnfavorited({
      pluginId: pluginIdRef.current,
      favoriteKeys: new Set(favoriteStateRef.current.keys),
      names: selectedNames,
    });
    dismissedRef.current = !on;
    applyFavoriteHabit({
      version: 1,
      keys: favoriteStateRef.current.keys.slice(),
      favoritesOn: on,
    });
    if (clearSelection) {
      message.info(tRef.current(
        'monitor.views.favoriteSelectionCleared',
        '已清空未关注的指标筛选，切换为我关注的指标',
      ));
    }
    return clearSelection;
  };

  const releaseFavoritesIfSelectionLeaves = (names: readonly string[]) => {
    const latest = favoriteStateRef.current;
    if (!latest.favoritesOn || decisionIdentity !== catalogIdentity) {
      return false;
    }
    const leaves = selectionIncludesUnfavorited({
      pluginId: pluginIdRef.current,
      favoriteKeys: new Set(latest.keys),
      names,
    });
    if (!leaves) {
      return false;
    }
    dismissedRef.current = true;
    applyFavoriteHabit({
      version: 1,
      keys: latest.keys.slice(),
      favoritesOn: false,
    });
    message.info(tRef.current(
      'monitor.views.favoriteFilterCleared',
      '所选指标包含未关注项，已自动取消「我关注的指标」筛选',
    ));
    return true;
  };

  const handleToggleStar = (item: MetricItem) => {
    const latest = favoriteStateRef.current;
    const decision = resolveFavoriteToggle({
      ready: favoritesReady,
      loadFailed: favoritesLoadFailed,
      pluginId: input.pluginId,
      metricName: String(item.name || ''),
      keys: latest.keys,
      favoritesOn: latest.favoritesOn,
    });
    if (decision.type === 'over-limit') {
      message.warning(tRef.current('monitor.views.favoriteLimit', '关注数量已达上限，请先取消部分关注'));
      return;
    }
    if (decision.type === 'ignore') {
      return;
    }
    if (decision.type === 'confirm-remove') {
      const key = decision.key;
      Modal.confirm({
        title: tRef.current('monitor.views.unfavoriteConfirm', '取消关注这个指标？'),
        content: tRef.current('monitor.views.unfavoriteConfirm', '取消关注这个指标？'),
        okText: tRef.current('common.confirm', '确定'),
        cancelText: tRef.current('common.cancel', '取消'),
        onOk: () => {
          const current = favoriteStateRef.current;
          applyFavoriteHabit({
            version: 1,
            keys: current.keys.filter((itemKey) => itemKey !== key),
            favoritesOn: current.favoritesOn,
          });
        },
      });
      return;
    }
    applyFavoriteHabit(decision.habit);
  };

  return {
    favoriteKeys,
    favoriteKeySet,
    favoritesOn,
    favoritesReady,
    favoritesLoadFailed,
    queriesReady,
    effectiveFavoriteCount,
    handleFavoritesSwitch,
    handleToggleStar,
    releaseFavoritesIfSelectionLeaves,
  };
}
