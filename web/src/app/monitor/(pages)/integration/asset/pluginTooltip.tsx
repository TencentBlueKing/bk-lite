import React from 'react';
import { Tag, Tooltip } from 'antd';

export interface CollectorNode {
  id: string;
  name: string;
  removed?: boolean;
  active?: boolean;
}

interface PluginTooltipContentProps {
  statusText: string;
  lastReportTimeLabel: string;
  timeText: string;
  collectionNodeLabel: string;
  notAssociatedText: string;
  packVersionLabel: string;
  packVersionText: string;
  collectMode?: string;
  collectorNodes?: CollectorNode[];
  removedNodeLabel?: string;
}

interface PluginTooltipTriggerProps {
  ariaLabel: string;
  color: string;
  onActivate: () => void;
  title: React.ReactNode;
  children: React.ReactNode;
  closable?: boolean;
  onClose?: (event: React.MouseEvent<HTMLElement>) => void;
}

export const formatCollectorNodes = (
  collectMode?: string,
  collectorNodes?: CollectorNode[],
  removedNodeLabel = ''
): string[] => {
  if (collectMode !== 'auto' || !Array.isArray(collectorNodes)) return [];

  const seen = new Set<string>();
  return collectorNodes.flatMap((node) => {
    const id = String(node?.id || '').trim();
    if (!id || seen.has(id)) return [];
    seen.add(id);
    const name = String(node?.name || id).trim() || id;
    const text = name === id ? id : `${name} (${id})`;
    return [node.removed && removedNodeLabel ? `${text} · ${removedNodeLabel}` : text];
  });
};

const PluginTooltipContent = ({
  statusText,
  lastReportTimeLabel,
  timeText,
  collectionNodeLabel,
  notAssociatedText,
  packVersionLabel,
  packVersionText,
  collectMode,
  collectorNodes,
  removedNodeLabel
}: PluginTooltipContentProps) => {
  const formattedNodes = formatCollectorNodes(
    collectMode,
    collectorNodes,
    removedNodeLabel
  );

  return (
    <div className="text-xs leading-5">
      <div>{statusText}</div>
      <div>{`${packVersionLabel}：${packVersionText}`}</div>
      <div>{`${lastReportTimeLabel}：${timeText}`}</div>
      <div>
        <span>{`${collectionNodeLabel}：`}</span>
        {formattedNodes.length ? (
          <div className="pl-3">
            {formattedNodes.map((node) => (
              <div key={node}>{node}</div>
            ))}
          </div>
        ) : (
          <span>{notAssociatedText}</span>
        )}
      </div>
    </div>
  );
};

export const PluginTooltipTrigger = ({
  ariaLabel,
  color,
  onActivate,
  title,
  children,
  closable = false,
  onClose
}: PluginTooltipTriggerProps) => {
  const handleKeyDown = (event: React.KeyboardEvent<HTMLElement>) => {
    if (event.key !== 'Enter' && event.key !== ' ') return;
    event.preventDefault();
    onActivate();
  };

  const handleClose = (event: React.MouseEvent<HTMLElement>) => {
    event.preventDefault();
    event.stopPropagation();
    onClose?.(event);
  };

  return (
    <Tooltip
      title={title}
      classNames={{ root: 'asset-tooltip' }}
      mouseEnterDelay={0}
    >
      <Tag
        role="button"
        tabIndex={0}
        aria-label={ariaLabel}
        color={color}
        className="inline-flex min-w-0 max-w-full cursor-pointer items-center whitespace-nowrap"
        closable={closable}
        onClose={closable ? handleClose : undefined}
        onClick={onActivate}
        onKeyDown={handleKeyDown}
      >
        <span className="min-w-0 truncate">{children}</span>
      </Tag>
    </Tooltip>
  );
};

export default PluginTooltipContent;
