import { Button, Tooltip } from 'antd';
import { StatusToneBadge } from '@/app/monitor/utils/statusTone';
import type { CollectorNode } from './pluginTooltip';

export type CollectorNodeDisplayState = 'online' | 'offline' | 'removed';

export interface SummarizedCollectorNode {
  id: string;
  name: string;
  state: CollectorNodeDisplayState;
}

interface PluginWithCollectorNodes {
  collector_nodes?: CollectorNode[] | null;
}

export interface CollectorNodeStatusLabels {
  offline: string;
  removed: string;
}

const nodeState = (node: CollectorNode): CollectorNodeDisplayState => {
  if (node?.removed) return 'removed';
  if (node?.active === false) return 'offline';
  return 'online';
};

const preferNode = (current: CollectorNode, next: CollectorNode): CollectorNode => {
  if (Boolean(current?.removed) !== Boolean(next?.removed)) {
    return current?.removed ? next : current;
  }
  if (next?.removed) return current;
  if (next?.active === true) return current?.active === true ? current : next;
  if (current?.active === true) return current;
  if (next?.active === false) return current?.active === false ? current : next;
  return current;
};

const compareNodes = (
  left: SummarizedCollectorNode,
  right: SummarizedCollectorNode
) => {
  const byFoldedName = left.name
    .toLocaleLowerCase()
    .localeCompare(right.name.toLocaleLowerCase());
  if (byFoldedName !== 0) return byFoldedName;
  const byName = left.name.localeCompare(right.name);
  if (byName !== 0) return byName;
  return left.id.localeCompare(right.id);
};

export const summarizeInstanceCollectorNodes = (
  plugins?: readonly PluginWithCollectorNodes[] | null
): SummarizedCollectorNode[] => {
  const chosen = new Map<string, CollectorNode>();
  for (const plugin of plugins ?? []) {
    const nodes = plugin?.collector_nodes;
    if (!Array.isArray(nodes)) continue;
    for (const node of nodes) {
      const id = String(node?.id ?? '').trim();
      if (!id) continue;
      const current = chosen.get(id);
      chosen.set(id, current ? preferNode(current, node) : node);
    }
  }
  return Array.from(chosen.entries())
    .map(([id, node]) => ({
      id,
      name: String(node?.name ?? '').trim() || id,
      state: nodeState(node),
    }))
    .sort(compareNodes);
};

export const collectorNodeDetailText = (
  node: SummarizedCollectorNode,
  labels: CollectorNodeStatusLabels
): string => {
  const identity = node.name === node.id ? node.id : `${node.name} (${node.id})`;
  if (node.state === 'offline' && labels.offline) {
    return `${identity} · ${labels.offline}`;
  }
  if (node.state === 'removed' && labels.removed) {
    return `${identity} · ${labels.removed}`;
  }
  return identity;
};

interface CollectorNodeColumnProps {
  plugins?: readonly PluginWithCollectorNodes[] | null;
  notAssociatedText: string;
  offlineText: string;
  removedText: string;
  removedDetailText?: string;
  clearRemovedText?: string;
  clearRemovedHint?: string;
  reassignText?: string;
  reassignHint?: string;
  onClearRemoved?: () => void;
  onReassign?: () => void;
}

export const CollectorNodeColumn = ({
  plugins,
  notAssociatedText,
  offlineText,
  removedText,
  removedDetailText,
  clearRemovedText,
  clearRemovedHint,
  reassignText,
  reassignHint,
  onClearRemoved,
  onReassign,
}: CollectorNodeColumnProps) => {
  const nodes = summarizeInstanceCollectorNodes(plugins);
  if (!nodes.length) {
    return (
      <span className="text-[var(--color-text-3)]">{notAssociatedText}</span>
    );
  }

  const labels = {
    offline: offlineText,
    removed: removedDetailText || removedText,
  };
  const stateRank: Record<CollectorNodeDisplayState, number> = {
    online: 0,
    offline: 1,
    removed: 2,
  };
  const ordered = [...nodes].sort(
    (left, right) => stateRank[left.state] - stateRank[right.state]
  );
  const clearAction =
    clearRemovedText && onClearRemoved
      ? { text: clearRemovedText, onClick: onClearRemoved }
      : null;
  const reassignAction =
    reassignText && onReassign
      ? { text: reassignText, onClick: onReassign }
      : null;
  const showActions =
    nodes.some((node) => node.state === 'removed') &&
    (clearAction || reassignAction);
  return (
    <div className="flex min-w-0 max-w-full flex-col items-start gap-1">
      <div className="flex min-w-0 max-w-full flex-wrap items-center gap-1">
        {ordered.map((node) => (
          <Tooltip
            key={node.id}
            title={collectorNodeDetailText(node, labels)}
            classNames={{ root: 'asset-tooltip' }}
            mouseEnterDelay={0}
          >
            <span className="inline-flex w-full min-w-0 max-w-full items-center gap-1">
              <span className="min-w-0 truncate">{node.name}</span>
              {node.state === 'offline' ? (
                <StatusToneBadge
                  className="m-0 shrink-0 whitespace-nowrap"
                  tone="warning"
                  label={offlineText}
                />
              ) : null}
              {node.state === 'removed' ? (
                <StatusToneBadge
                  className="m-0 shrink-0 whitespace-nowrap"
                  tone="fail"
                  label={removedText}
                />
              ) : null}
            </span>
          </Tooltip>
        ))}
      </div>
      {showActions ? (
        <div className="flex max-w-full flex-wrap items-center gap-x-3 gap-y-0.5">
          {clearAction ? (
            <Tooltip title={clearRemovedHint} mouseEnterDelay={0}>
              <Button
                type="link"
                size="small"
                className="h-auto whitespace-nowrap px-0"
                onClick={clearAction.onClick}
              >
                {clearAction.text}
              </Button>
            </Tooltip>
          ) : null}
          {reassignAction ? (
            <Tooltip title={reassignHint} mouseEnterDelay={0}>
              <Button
                type="link"
                size="small"
                className="h-auto whitespace-nowrap px-0"
                onClick={reassignAction.onClick}
              >
                {reassignAction.text}
              </Button>
            </Tooltip>
          ) : null}
        </div>
      ) : null}
    </div>
  );
};
