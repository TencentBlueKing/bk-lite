'use client';

import { useEffect, useRef, useState } from 'react';
import type { IndexViewItem, MetricItem } from '@/app/monitor/types';
import { elevateSiteMetricSlotLimitToHardCap } from '@/app/monitor/utils/metricRequestSlot';
import {
  isDiscardedQueryError,
  selectDirectoryGroups,
  type DirectoryOutcome,
} from './directoryQuery';
import {
  applySentHoldTimeout,
  canPaintTogether,
  starPageEffect,
  type CardPhase,
} from './filteredPageRound';
import { metricFavoriteKey } from './metricFavorites';

export interface FilteredChartPayload {
  viewData: MetricItem['viewData'];
  displayUnit?: string;
  seriesBudget?: MetricItem['seriesBudget'];
}

export interface FilteredQueryResult {
  hasPoints: boolean;
  payload?: FilteredChartPayload;
}

export interface FilteredQueryContext {
  signal: AbortSignal;
  onHoldTimeout: () => void;
}

interface CardRecord {
  phase: CardPhase;
  run: number;
  holdTimedOut: boolean;
  payload?: FilteredChartPayload;
}

export interface FilteredRoundView {
  painted: boolean;
  pageLoading: boolean;
  outcomes: Map<number, DirectoryOutcome>;
  hiddenCount: number;
  loadingIds: Set<number>;
}

const IDLE_VIEW: FilteredRoundView = {
  painted: false,
  pageLoading: false,
  outcomes: new Map(),
  hiddenCount: 0,
  loadingIds: new Set(),
};

export function useFilteredMetricRound(input: {
  enabled: boolean;
  favoritesOn: boolean;
  favoriteKeys: string[];
  pluginId: string;
  groups: IndexViewItem[];
  metricIds: number[];
  instanceReady: boolean;
  catalogVersion: number;
  favoritesReady: boolean;
  catalogLoading: boolean;
  roundKey: string;
  query: (metric: MetricItem, context: FilteredQueryContext) => Promise<FilteredQueryResult>;
  onPaint: (payloads: Map<number, FilteredChartPayload>) => void;
}) {
  const [view, setView] = useState<FilteredRoundView>(IDLE_VIEW);
  const viewRef = useRef(view);
  const generationRef = useRef(0);
  const paintedRef = useRef(false);
  const cardsRef = useRef(new Map<number, CardRecord>());
  const controllersRef = useRef(new Map<number, AbortController>());
  const elevationRef = useRef<(() => void) | null>(null);
  const mountedRef = useRef(true);
  const inputRef = useRef(input);
  inputRef.current = input;
  const keysRef = useRef(input.favoriteKeys);
  keysRef.current = input.favoriteKeys;

  const publish = (next: FilteredRoundView) => {
    viewRef.current = next;
    if (mountedRef.current) {
      setView(next);
    }
  };

  const releaseElevation = () => {
    elevationRef.current?.();
    elevationRef.current = null;
  };

  const outcomesFromCards = () => {
    const outcomes = new Map<number, DirectoryOutcome>();
    let hiddenCount = 0;
    cardsRef.current.forEach((card, id) => {
      if (card.phase === 'data') {
        outcomes.set(id, 'data');
      } else if (card.phase === 'failed') {
        outcomes.set(id, 'failed');
      } else if (card.phase === 'empty') {
        hiddenCount += 1;
      }
    });
    return { outcomes, hiddenCount };
  };

  const currentTargets = () => {
    const current = inputRef.current;
    const selected = selectDirectoryGroups({
      groups: current.groups,
      metricIds: current.metricIds,
      favoritesOn: current.favoritesOn,
      favoriteKeys: new Set(keysRef.current),
      pluginId: current.pluginId,
      hideEmpty: false,
      painted: false,
      outcomes: new Map(),
    });
    return selected.flatMap((group) => group.child || []);
  };

  const maybePaint = (generation: number) => {
    if (generationRef.current !== generation || paintedRef.current) {
      return;
    }
    const phases = Array.from(cardsRef.current.values()).map((card) => card.phase);
    if (!canPaintTogether(phases)) {
      return;
    }
    releaseElevation();
    paintedRef.current = true;
    const { outcomes, hiddenCount } = outcomesFromCards();
    const payloads = new Map<number, FilteredChartPayload>();
    cardsRef.current.forEach((card, id) => {
      if (card.phase === 'data' && card.payload) {
        payloads.set(id, card.payload);
      }
    });
    inputRef.current.onPaint(payloads);
    publish({
      painted: true,
      pageLoading: false,
      outcomes,
      hiddenCount,
      loadingIds: new Set(),
    });
  };

  const publishSettledCard = (generation: number, metricId: number) => {
    if (generationRef.current !== generation) {
      return;
    }
    const card = cardsRef.current.get(metricId);
    if (!card || card.phase === 'queued' || card.phase === 'sent') {
      return;
    }
    if (card.phase === 'data' && card.payload) {
      inputRef.current.onPaint(new Map([[metricId, card.payload]]));
    }
    const { outcomes, hiddenCount } = outcomesFromCards();
    const loadingIds = new Set(viewRef.current.loadingIds);
    loadingIds.delete(metricId);
    paintedRef.current = true;
    publish({
      painted: true,
      pageLoading: false,
      outcomes,
      hiddenCount,
      loadingIds,
    });
  };

  const runCard = async (metric: MetricItem, generation: number, supplement: boolean) => {
    const existing = cardsRef.current.get(metric.id);
    const card: CardRecord = existing || { phase: 'queued', run: 0, holdTimedOut: false };
    card.run += 1;
    card.phase = 'queued';
    card.holdTimedOut = false;
    card.payload = undefined;
    const runId = card.run;
    cardsRef.current.set(metric.id, card);
    if (supplement) {
      const loadingIds = new Set(viewRef.current.loadingIds);
      loadingIds.add(metric.id);
      publish({ ...viewRef.current, loadingIds, pageLoading: false, painted: true });
    }
    const previous = controllersRef.current.get(metric.id);
    previous?.abort();
    const controller = new AbortController();
    controllersRef.current.set(metric.id, controller);
    const still = () => (
      generationRef.current === generation
      && cardsRef.current.get(metric.id)?.run === runId
    );
    try {
      const result = await inputRef.current.query(metric, {
        signal: controller.signal,
        onHoldTimeout: () => {
          if (!still() || card.holdTimedOut) {
            return;
          }
          const settled = applySentHoldTimeout('sent');
          card.phase = settled.phase;
          card.holdTimedOut = true;
          card.payload = undefined;
          controller.abort();
          if (supplement || paintedRef.current) {
            publishSettledCard(generation, metric.id);
          } else {
            maybePaint(generation);
          }
        },
      });
      if (!still() || card.holdTimedOut) {
        return;
      }
      card.phase = result.hasPoints ? 'data' : 'empty';
      card.payload = result.hasPoints ? result.payload : undefined;
    } catch (error) {
      if (!still()) {
        return;
      }
      if (card.holdTimedOut) {
        card.phase = 'failed';
      } else if (isDiscardedQueryError(error)) {
        return;
      } else {
        card.phase = 'failed';
        card.payload = undefined;
      }
    } finally {
      if (controllersRef.current.get(metric.id) === controller) {
        controllersRef.current.delete(metric.id);
      }
    }
    if (!still()) {
      return;
    }
    if (supplement || paintedRef.current) {
      publishSettledCard(generation, metric.id);
    } else {
      maybePaint(generation);
    }
  };

  const invalidate = () => {
    generationRef.current += 1;
    controllersRef.current.forEach((controller) => controller.abort());
    controllersRef.current.clear();
    releaseElevation();
    paintedRef.current = false;
    cardsRef.current = new Map();
    const pageLoading = inputRef.current.enabled;
    publish({
      painted: false,
      pageLoading,
      outcomes: new Map(),
      hiddenCount: 0,
      loadingIds: new Set(),
    });
  };

  const restart = () => {
    invalidate();
    if (!inputRef.current.enabled) {
      publish(IDLE_VIEW);
      return;
    }
    const generation = generationRef.current;
    const targets = currentTargets();
    if (!targets.length) {
      paintedRef.current = true;
      publish({
        painted: true,
        pageLoading: false,
        outcomes: new Map(),
        hiddenCount: 0,
        loadingIds: new Set(),
      });
      return;
    }
    targets.forEach((metric) => {
      cardsRef.current.set(metric.id, { phase: 'queued', run: 0, holdTimedOut: false });
    });
    elevationRef.current = elevateSiteMetricSlotLimitToHardCap();
    publish({
      painted: false,
      pageLoading: true,
      outcomes: new Map(),
      hiddenCount: 0,
      loadingIds: new Set(),
    });
    targets.forEach((metric) => {
      void runCard(metric, generation, false);
    });
  };

  const stop = () => {
    invalidate();
    publish(IDLE_VIEW);
  };

  const onFavoriteKeysChanged = (previous: string[], next: string[]) => {
    const previousSet = new Set(previous);
    const nextSet = new Set(next);
    const added = next.filter((key) => !previousSet.has(key));
    const removed = previous.filter((key) => !nextSet.has(key));
    keysRef.current = next.slice();
    const effect = starPageEffect({
      hideEmpty: inputRef.current.enabled,
      painted: paintedRef.current,
      added: added.length > 0,
      removed: removed.length > 0,
    });
    if (effect.rewait) {
      restart();
      return;
    }
    if (effect.dropRemoved) {
      const removedSet = new Set(removed);
      const pluginId = inputRef.current.pluginId;
      inputRef.current.groups.forEach((group) => {
        (group.child || []).forEach((item) => {
          const key = metricFavoriteKey(pluginId, item.name || '');
          if (!removedSet.has(key)) {
            return;
          }
          controllersRef.current.get(item.id)?.abort();
          controllersRef.current.delete(item.id);
          cardsRef.current.delete(item.id);
        });
      });
      const { outcomes, hiddenCount } = outcomesFromCards();
      publish({
        ...viewRef.current,
        painted: true,
        pageLoading: false,
        outcomes,
        hiddenCount,
      });
    }
    if (effect.queryAdded) {
      const addedSet = new Set(added);
      const pluginId = inputRef.current.pluginId;
      const generation = generationRef.current;
      inputRef.current.groups.forEach((group) => {
        (group.child || []).forEach((item) => {
          const key = metricFavoriteKey(pluginId, item.name || '');
          if (!addedSet.has(key)) {
            return;
          }
          void runCard(item, generation, true);
        });
      });
    }
  };

  const retry = (metric: MetricItem) => {
    if (!paintedRef.current || !inputRef.current.enabled) {
      return;
    }
    void runCard(metric, generationRef.current, true);
  };

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      generationRef.current += 1;
      controllersRef.current.forEach((controller) => controller.abort());
      controllersRef.current.clear();
      releaseElevation();
    };
  }, []);

  useEffect(() => {
    if (!input.enabled) {
      stop();
      return;
    }
    if (!input.favoritesReady || input.catalogLoading || !input.instanceReady) {
      invalidate();
      return;
    }
    restart();
    // restart/stop/invalidate close over refs. roundKey is the explicit input set.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [input.enabled, input.roundKey, input.favoritesReady, input.catalogLoading, input.instanceReady]);

  return {
    ...view,
    invalidate,
    restart,
    stop,
    onFavoriteKeysChanged,
    retry,
  };
}

export function useFavoriteKeyRoundSync(input: {
  enabled: boolean;
  ready: boolean;
  paused: boolean;
  favoriteKeys: string[];
  onFavoriteKeysChanged: (previous: string[], next: string[]) => void;
}) {
  const onChangeRef = useRef(input.onFavoriteKeysChanged);
  onChangeRef.current = input.onFavoriteKeysChanged;
  const keysRef = useRef(input.favoriteKeys);
  keysRef.current = input.favoriteKeys;
  const watchRef = useRef<string | null>(null);
  const signature = input.favoriteKeys.join('\0');
  useEffect(() => {
    if (!input.enabled || !input.ready || input.paused) {
      watchRef.current = null;
      return;
    }
    const next = keysRef.current;
    const nextSignature = next.join('\0');
    const previousSignature = watchRef.current;
    watchRef.current = nextSignature;
    if (previousSignature == null || previousSignature === nextSignature) {
      return;
    }
    const previous = previousSignature ? previousSignature.split('\0') : [];
    onChangeRef.current(previous, next);
  }, [input.enabled, input.ready, input.paused, signature]);
}
