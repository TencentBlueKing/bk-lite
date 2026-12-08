import {
  getTransportBody,
  type Meta,
  type TransportBody,
  type TransportItem,
  TransportItemType,
} from '@grafana/faro-web-sdk';
import { isReplayReservedEvent } from './replay';

export interface ClassifiedItems {
  collect: TransportItem[];
  ordinary: TransportItem[];
  replay: TransportItem[];
}

export interface CollectBatch {
  body: TransportBody;
}

export function sanitizeMeta(meta: Meta): Meta {
  let page = meta.page;
  if (page?.url) {
    try {
      const url = new URL(page.url);
      page = { ...page, url: `${url.origin}${url.pathname}` };
    } catch {
      page = { ...page, url: undefined };
    }
  }

  const userId = meta.user?.id?.trim();
  return {
    ...meta,
    page,
    user: userId ? { id: userId } : undefined,
  };
}

export function classifyItems(items: TransportItem[]): ClassifiedItems {
  const result: ClassifiedItems = {
    collect: [],
    ordinary: [],
    replay: [],
  };

  for (const item of items) {
    if (item.type === TransportItemType.TRACE) continue;
    if (isReplayReservedEvent(item)) {
      result.replay.push(item);
    } else {
      result.collect.push(item);
      result.ordinary.push(item);
    }
  }

  return result;
}

export function createCollectBatch(items: TransportItem[]): CollectBatch {
  if (items.length === 0) {
    throw new TypeError('collect batch cannot be empty');
  }

  const ordinary = items
    .filter((item) => item.type !== TransportItemType.TRACE)
    .map((item) => ({
      ...item,
      meta: sanitizeMeta(item.meta),
    }));
  if (ordinary.length === 0) {
    throw new TypeError('collect batch cannot be empty');
  }
  return { body: getTransportBody(ordinary) };
}
