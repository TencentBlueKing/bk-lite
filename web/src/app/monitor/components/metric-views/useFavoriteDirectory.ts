'use client';

import { useEffect, useRef, useState } from 'react';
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
  type FavoriteHabit,
} from './metricFavorites';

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
  groups: IndexViewItem[];
  catalogBusy: boolean;
  /** 同一对象下的实例。从空变成有实例时重做一次初始默认，之后切换实例不再勾回。 */
  entryKey: string;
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
  const [bootstrapReady, setBootstrapReady] = useState(false);
  const favoriteStateRef = useRef({ keys: [] as string[], favoritesOn: false });
  const favoriteAckedRef = useRef({ keys: [] as string[], favoritesOn: false });
  const favoriteSaveQueueRef = useRef(Promise.resolve());
  const dismissedRef = useRef(false);
  const entryKeyRef = useRef<string | null>(null);
  const groupsRef = useRef(input.groups);
  const pluginIdRef = useRef(input.pluginId);
  groupsRef.current = input.groups;
  pluginIdRef.current = input.pluginId;
  const favoriteKeySet = new Set(favoriteKeys);
  const effectiveFavoriteCount = countEffectiveFavorites({
    groups: input.groups,
    pluginId: input.pluginId,
    favoriteKeys: favoriteKeySet,
  });
  const queriesReady = canQueryDirectoryMetrics({
    favoriteObjectId: input.favoriteObjectId,
    favoritesReady,
    bootstrapReady,
  });

  useEffect(() => {
    dismissedRef.current = false;
    if (!input.favoriteObjectId) {
      setFavoriteKeys([]);
      setFavoritesOn(false);
      setFavoritesReady(false);
      setFavoritesLoadFailed(false);
      setBootstrapReady(true);
      favoriteStateRef.current = { keys: [], favoritesOn: false };
      return;
    }
    let cancelled = false;
    setFavoriteKeys([]);
    setFavoritesOn(false);
    setFavoritesReady(false);
    setFavoritesLoadFailed(false);
    setBootstrapReady(false);
    favoriteStateRef.current = { keys: [], favoritesOn: false };
    favoriteAckedRef.current = { keys: [], favoritesOn: false };
    const habitKey = favoriteHabitKey(input.favoriteObjectId);
    input.getUserHabit(habitKey)
      .then((raw) => {
        if (cancelled) {
          return;
        }
        const parsed = parseFavoriteHabit(raw);
        favoriteStateRef.current = { keys: parsed.keys, favoritesOn: false };
        favoriteAckedRef.current = { keys: parsed.keys.slice(), favoritesOn: false };
        setFavoriteKeys(parsed.keys);
        setFavoritesOn(false);
        setFavoritesReady(true);
      })
      .catch(() => {
        if (cancelled) {
          return;
        }
        setFavoritesLoadFailed(true);
        setFavoritesReady(true);
        setBootstrapReady(true);
        message.error(tRef.current('common.operationFailed', '操作失败'));
      });
    return () => {
      cancelled = true;
    };
  }, [input.favoriteObjectId, input.getUserHabit]);

  useEffect(() => {
    const previous = entryKeyRef.current;
    entryKeyRef.current = input.entryKey;
    if (previous === null || previous || !input.entryKey) {
      return;
    }
    dismissedRef.current = false;
    setFavoritesOn(false);
    setBootstrapReady(false);
  }, [input.entryKey]);

  useEffect(() => {
    if (bootstrapReady || !input.favoriteObjectId || !favoritesReady || input.catalogBusy) {
      return;
    }
    if (favoritesLoadFailed || dismissedRef.current) {
      setBootstrapReady(true);
      return;
    }
    const count = countEffectiveFavorites({
      groups: input.groups,
      pluginId: input.pluginId,
      favoriteKeys: new Set(favoriteKeys),
    });
    if (count > 0) {
      favoriteStateRef.current = {
        keys: favoriteStateRef.current.keys.slice(),
        favoritesOn: true,
      };
      setFavoritesOn(true);
    }
    setBootstrapReady(true);
  }, [
    bootstrapReady,
    input.favoriteObjectId,
    input.catalogBusy,
    input.groups,
    input.pluginId,
    favoritesReady,
    favoritesLoadFailed,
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

  const handleFavoritesSwitch = (on: boolean) => {
    if (!favoritesReady || favoritesLoadFailed || !input.favoriteObjectId || !bootstrapReady) {
      return;
    }
    if (!on) {
      dismissedRef.current = true;
    }
    applyFavoriteHabit({
      version: 1,
      keys: favoriteStateRef.current.keys.slice(),
      favoritesOn: on,
    });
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
    bootstrapReady,
    queriesReady,
    effectiveFavoriteCount,
    handleFavoritesSwitch,
    handleToggleStar,
  };
}
