import type {
  DashboardGroupLayoutItem,
  DashboardLayoutItem,
  DashboardWidgetLayoutItem,
} from '../types/dashBoard';
import {
  isDashboardGroupItem,
  normalizeDashboardLayoutGroupIds,
  separateOverlappingDashboardBlocks,
  sortDashboardLayoutItems,
} from './dashboardGroups';

export interface DashboardGridStackBaseNode {
  id: string;
  x: number;
  y: number;
  w: number;
  h: number;
}

export interface DashboardGridStackWidgetNode extends DashboardGridStackBaseNode {
  kind: 'widget';
  item: DashboardWidgetLayoutItem;
  groupId: string | null;
}

export interface DashboardGridStackGroupNode extends DashboardGridStackBaseNode {
  kind: 'group';
  item: DashboardGroupLayoutItem;
  children: DashboardGridStackWidgetNode[];
}

export type DashboardGridStackNode =
  | DashboardGridStackWidgetNode
  | DashboardGridStackGroupNode;

export interface DashboardGridStackLayout {
  topLevelNodes: DashboardGridStackNode[];
  ungroupedNodes: DashboardGridStackWidgetNode[];
  groupNodes: DashboardGridStackGroupNode[];
}

export interface DashboardGridStackStoredWidget {
  id?: string;
  x?: number;
  y?: number;
  w?: number;
  h?: number;
  itemType?: 'group' | 'widget';
  name?: string;
  description?: string;
  valueConfig?: DashboardWidgetLayoutItem['valueConfig'];
  headerH?: number;
  sizeToContent?: boolean | number;
  subGridOpts?: {
    children?: DashboardGridStackStoredWidget[];
  };
}

const toStoredInt = (value: unknown, fallback: number, min = 0) => {
  const parsed = typeof value === 'number' ? value : Number(value);

  if (!Number.isFinite(parsed)) {
    return fallback;
  }

  return Math.max(Math.round(parsed), min);
};

const isStoredWidget = (
  value: unknown,
): value is DashboardGridStackStoredWidget =>
  typeof value === 'object' && value !== null;

const hasStoredId = (
  value: unknown,
): value is DashboardGridStackStoredWidget & { id: string } =>
  isStoredWidget(value) && typeof value.id === 'string' && value.id.trim() !== '';

const isNativeDashboardGridStackLayout = (
  value: unknown,
): value is DashboardGridStackStoredWidget[] =>
  Array.isArray(value) &&
  value.some(
    (item) => isStoredWidget(item) && (typeof item.id === 'string' || !!item.subGridOpts),
  );

const toWidgetNode = (
  item: DashboardWidgetLayoutItem,
  groupId: string | null,
): DashboardGridStackWidgetNode => ({
  kind: 'widget',
  id: item.i,
  x: item.x,
  y: item.y,
  w: item.w,
  h: item.h,
  item,
  groupId,
});

const toGroupNode = (
  item: DashboardGroupLayoutItem,
  children: DashboardWidgetLayoutItem[],
): DashboardGridStackGroupNode => {
  const rawRelativeChildren = children.map((child) =>
    toWidgetNode(
      {
        ...child,
        y: Math.max(child.y - (item.y + item.h), 0),
      },
      item.i,
    ),
  );
  const minRelativeY = rawRelativeChildren.reduce(
    (currentMin, child) => Math.min(currentMin, child.y),
    Number.POSITIVE_INFINITY,
  );
  const relativeChildren =
    Number.isFinite(minRelativeY) && minRelativeY > 0
      ? rawRelativeChildren.map((child) => ({
        ...child,
        y: child.y - minRelativeY,
      }))
      : rawRelativeChildren;
  const childrenHeight = relativeChildren.reduce(
    (maxBottom, child) => Math.max(maxBottom, child.y + child.h),
    0,
  );

  return {
    kind: 'group',
    id: item.i,
    x: item.x,
    y: item.y,
    w: item.w,
    h: item.h + childrenHeight,
    item,
    children: relativeChildren,
  };
};

export const buildDashboardGridStackLayout = (
  items: DashboardLayoutItem[],
): DashboardGridStackLayout => {
  const normalized = normalizeDashboardLayoutGroupIds(
    separateOverlappingDashboardBlocks(items),
  );
  const groupedWidgets = new Map<string, DashboardWidgetLayoutItem[]>();
  const ungroupedNodes: DashboardGridStackWidgetNode[] = [];

  normalized.forEach((item) => {
    if (!isDashboardGroupItem(item) && item.groupId) {
      const widgets = groupedWidgets.get(item.groupId) ?? [];
      widgets.push(item);
      groupedWidgets.set(item.groupId, widgets);
      return;
    }

    if (!isDashboardGroupItem(item)) {
      ungroupedNodes.push(toWidgetNode(item, null));
    }
  });

  const groupNodes = normalized
    .filter(isDashboardGroupItem)
    .map((item) =>
      toGroupNode(
        item,
        (sortDashboardLayoutItems(
          groupedWidgets.get(item.i) ?? [],
        ) as DashboardWidgetLayoutItem[]),
      ),
    );
  const groupNodeById = new Map(groupNodes.map((node) => [node.id, node]));

  const topLevelNodes: DashboardGridStackNode[] = [];

  normalized.forEach((item) => {
    if (isDashboardGroupItem(item)) {
      const groupNode = groupNodeById.get(item.i);

      if (groupNode) {
        topLevelNodes.push(groupNode);
      }
      return;
    }

    if (!item.groupId) {
      topLevelNodes.push(toWidgetNode(item, null));
    }
  });

  return {
    topLevelNodes,
    ungroupedNodes,
    groupNodes,
  };
};

export const buildDashboardGridStackStructureKey = (
  items: DashboardLayoutItem[],
): string => {
  const layout = buildDashboardGridStackLayout(items);

  const groupIds = layout.groupNodes
    .map((node) => node.id)
    .sort()
    .join(',');
  // Include group membership so drag-into-group (groupId change without new
  // widget ids) still rebuilds GridStack from React state instead of leaving
  // DOM-only membership that disappears on the next delete/copy rebuild.
  const membership = [
    ...layout.ungroupedNodes.map((node) => node.id),
    ...layout.groupNodes.flatMap((node) =>
      node.children.map((child) => `${child.id}@${node.id}`),
    ),
  ]
    .sort()
    .join(',');

  return `groups:${groupIds}||membership:${membership}`;
};

export const flattenDashboardGridStackLayout = (
  layout: DashboardGridStackLayout,
): DashboardLayoutItem[] => {
  const flattened = layout.topLevelNodes.flatMap((node) => {
    if (node.kind === 'group') {
      const groupItem = {
        ...node.item,
        x: node.x,
        y: node.y,
        w: node.w,
        h: node.item.h,
      };

      return [
        groupItem,
        ...sortDashboardLayoutItems(
          node.children.map((child) => ({
            ...child.item,
            x: child.x,
            y: node.y + groupItem.h + child.y,
            w: child.w,
            h: child.h,
            groupId: node.id,
          })),
        ),
      ];
    }

    return [
      {
        ...node.item,
        x: node.x,
        y: node.y,
        w: node.w,
        h: node.h,
        groupId: node.groupId,
      },
    ];
  });

  return normalizeDashboardLayoutGroupIds(flattened);
};

type GridPosition = Partial<DashboardGridStackBaseNode>;

const storedItem = (
  item: DashboardLayoutItem,
  position: GridPosition,
  children?: DashboardGridStackStoredWidget[],
  sizeToContent = true,
): DashboardGridStackStoredWidget => {
  const bounds = {
    id: item.i,
    x: position.x,
    y: position.y,
    w: position.w,
    h: position.h,
  };
  const { name, description } = item;
  if (isDashboardGroupItem(item)) {
    return {
      ...bounds,
      itemType: 'group',
      name,
      description,
      headerH: item.h,
      sizeToContent,
      subGridOpts: { children },
    };
  }
  return { ...bounds, itemType: 'widget', name, description, valueConfig: item.valueConfig };
};

export const serializeDashboardGridStackLayout = (
  items: DashboardLayoutItem[],
): DashboardGridStackStoredWidget[] =>
  buildDashboardGridStackLayout(items).topLevelNodes.map((node) =>
    storedItem(
      node.item,
      node,
      node.kind === 'group' ? node.children.map((child) => storedItem(child.item, child)) : undefined,
    ),
  );

const readStoredWidget = (
  widget: DashboardGridStackStoredWidget & { id: string },
  groupId: string | null,
  offsetY = 0,
): DashboardWidgetLayoutItem => ({
  i: widget.id.trim(),
  x: toStoredInt(widget.x, 0),
  y: offsetY + toStoredInt(widget.y, 0),
  w: toStoredInt(widget.w, 4, 1),
  h: toStoredInt(widget.h, 3, 1),
  name: widget.name ?? '',
  description: widget.description,
  groupId,
  valueConfig: widget.valueConfig,
});

export const deserializeDashboardGridStackLayout = (
  viewSets: unknown,
): DashboardLayoutItem[] => {
  if (!Array.isArray(viewSets)) {
    return [];
  }

  if (!isNativeDashboardGridStackLayout(viewSets)) {
    return separateOverlappingDashboardBlocks(
      normalizeDashboardLayoutGroupIds(viewSets as DashboardLayoutItem[]),
    );
  }

  const flattened = viewSets.flatMap((item) => {
    if (!hasStoredId(item)) return [];

    if (item.itemType === 'group' || Array.isArray(item.subGridOpts?.children)) {
      const headerH = toStoredInt(item.headerH, 1, 1);
      const groupItem: DashboardGroupLayoutItem = {
        i: item.id.trim(),
        itemType: 'group',
        x: toStoredInt(item.x, 0),
        y: toStoredInt(item.y, 0),
        w: toStoredInt(item.w, 4, 1),
        h: headerH,
        name: item.name ?? '',
        description: item.description,
      };

      const children = Array.isArray(item.subGridOpts?.children)
        ? item.subGridOpts.children
        : [];

      return [
        groupItem,
        ...children.filter(hasStoredId).map((child) =>
          readStoredWidget(child, groupItem.i, groupItem.y + headerH),
        ),
      ];
    }
    return [readStoredWidget(item, null)];
  });

  return separateOverlappingDashboardBlocks(
    normalizeDashboardLayoutGroupIds(flattened),
  );
};

// GridStack 返回完整快照。子项 y 相对分组内容区，缺省时从该区起点计算。
export const readDashboardGridStackSnapshot = (
  items: DashboardLayoutItem[],
  rootPositions: GridPosition[],
  readChildren: (groupId: string) => GridPosition[],
  collapsedGroups: Record<string, true>,
): DashboardLayoutItem[] => {
  const byId = new Map(items.map((item) => [item.i, item]));
  const bounds = (item: DashboardLayoutItem, position: GridPosition, fallbackY: number) => ({
    x: position.x ?? item.x,
    y: Math.max(position.y ?? fallbackY, 0),
    w: position.w ?? item.w,
    h: position.h ?? item.h,
  });
  const snapshot = rootPositions.flatMap((position) => {
    const item = byId.get(String(position.id ?? ''));
    if (!item) return [];

    const root = bounds(item, position, item.y);
    if (!isDashboardGroupItem(item)) return [storedItem(item, root)];

    const children = readChildren(item.i).flatMap((child) => {
      const widget = byId.get(String(child.id ?? ''));
      if (!widget || isDashboardGroupItem(widget)) return [];
      return [storedItem(widget, bounds(widget, child, 0))];
    });
    return [storedItem(item, root, children, !collapsedGroups[item.i])];
  });
  return deserializeDashboardGridStackLayout(snapshot);
};
