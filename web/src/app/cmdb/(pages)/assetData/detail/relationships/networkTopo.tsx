'use client';

import React, { useEffect, useState, useCallback, useRef } from 'react';
import { Spin, message, Modal } from 'antd';
import { InfoCircleOutlined } from '@ant-design/icons';
import { Graph } from '@antv/x6';
import { ForceLayout } from '@antv/layout';
import { useTranslation } from '@/utils/i18n';
import StandardEmptyState from '@/components/standard-empty-state';
import { getIconUrl } from '@/app/cmdb/utils/common';
import { useInstanceApi } from '@/app/cmdb/api/instance';
import { useModelApi } from '@/app/cmdb/api';
import { useRelationships } from '@/app/cmdb/context/relationships';
import type {
  NetworkTopoData,
  NetworkTopoLink,
  NetworkTopoNode,
} from '@/app/cmdb/types/assetData';
import EditToolbar from './networkTopo/EditToolbar';
import PortLinkModal, { type PortEndpoint } from './networkTopo/PortLinkModal';
import AddDevicePanel, {
  type AddableDevice,
} from './networkTopo/AddDevicePanel';
import {
  useTopoEditing,
  type PendingLink,
  type ContextMenuInfo,
} from './networkTopo/useTopoEditing';
import {
  buildConnectPayload,
  buildLinkFromConnection,
  nextFloatingPosition,
  validateConnection,
} from './networkTopo/topoEditingUtils';
import { HUB_COLOR, NODE_LIMIT } from './networkTopo/constants';
import {
  NETWORK_TOPO_DEFAULT_CENTER_HOP,
  type NetworkTopoHop,
} from './networkTopo/hopDepth';
import HopDepthControl from './networkTopo/HopDepthControl';
import {
  NETWORK_TOPO_VISUAL,
  buildNetworkTopoPortLabel,
} from './networkTopo/visualStyles';
import { NetworkTopologyX6Canvas } from '@/app/cmdb/components/networkTopology';
import topoStyle from './index.module.scss';

const NODE_WIDTH = NETWORK_TOPO_VISUAL.node.width;
const NODE_HEIGHT = NETWORK_TOPO_VISUAL.node.height;
const DEVICE_NODE_SHAPE = NETWORK_TOPO_VISUAL.shape;

type LayoutMode = 'hierarchical' | 'force' | 'circular';

const HIER_COL_GAP = NETWORK_TOPO_VISUAL.layout.columnGap;
const HIER_ROW_GAP = NETWORK_TOPO_VISUAL.layout.rowGap;

const DEFAULT_BODY_ATTRS = NETWORK_TOPO_VISUAL.node.defaultBody;
const ACTIVE_GLOW = NETWORK_TOPO_VISUAL.node.activeGlow;

const applyNodeActiveGlow = (isActive: boolean) => ({
  iconRing: {
    fill: isActive ? ACTIVE_GLOW.haloFill : 'transparent',
    opacity: isActive ? 1 : 0,
    stroke: 'none',
    strokeWidth: 0,
    filter: ACTIVE_GLOW.haloBlur,
  },
  img: {
    filter: isActive ? ACTIVE_GLOW.iconFilter : 'none',
  },
});

// inst_name 形如 `${device}-${端口名}`，展示端口时剥掉设备前缀
const stripDevicePrefix = (instName?: string, device?: string): string => {
  if (!instName) return '--';
  if (device && instName.startsWith(`${device}-`)) {
    return instName.slice(device.length + 1) || '--';
  }
  return instName;
};

interface MergedGraph {
  nodes: Map<string, NetworkTopoNode>;
  links: Map<string, NetworkTopoLink>; // key: relationship_id
}

// 在合并后的连线图上从中心做 BFS，算出每个节点到中心的跳数，用于最大跳数限制与分层布局
const computeHops = (
  merged: MergedGraph,
  centerId: string
): Map<string, number> => {
  const adj = new Map<string, Set<string>>();
  merged.links.forEach((l) => {
    if (!adj.has(l.source_device)) adj.set(l.source_device, new Set());
    if (!adj.has(l.target_device)) adj.set(l.target_device, new Set());
    adj.get(l.source_device)!.add(l.target_device);
    adj.get(l.target_device)!.add(l.source_device);
  });
  const hops = new Map<string, number>([[centerId, 0]]);
  const queue: string[] = [centerId];
  while (queue.length) {
    const cur = queue.shift() as string;
    const d = hops.get(cur) as number;
    (adj.get(cur) || new Set()).forEach((nb) => {
      if (!hops.has(nb)) {
        hops.set(nb, d + 1);
        queue.push(nb);
      }
    });
  }
  return hops;
};

type PosMap = Map<string, { x: number; y: number }>;

// 按布局模式算出每个节点的中心坐标。prev 为上一次坐标，力导向据此增量布局、避免每次展开整图重排
const computePositions = async (
  merged: MergedGraph,
  centerId: string,
  mode: LayoutMode,
  prev?: PosMap
): Promise<PosMap> => {
  const ids = Array.from(merged.nodes.keys());
  const pos: PosMap = new Map();

  if (mode === 'force') {
    const data = {
      // 已有节点用上次坐标作为初值（增量稳定），新节点从中心附近出发
      nodes: ids.map((id) => {
        const p = prev?.get(id);
        return p ? { id, x: p.x, y: p.y } : { id };
      }),
      edges: Array.from(merged.links.values()).map((l) => ({
        source: l.source_device,
        target: l.target_device,
      })),
    };
    const layout = new ForceLayout({
      dimensions: 2,
      width: 1200,
      height: 800,
      // 设备卡片较宽，且边上要放两段接口名，必须拉大节点间距、避免标签压住卡片
      linkDistance: 640,
      nodeStrength: 2000,
      edgeStrength: 0.5,
      preventOverlap: true,
      nodeSize: [NODE_WIDTH, NODE_HEIGHT],
      nodeSpacing: 80,
    });
    try {
      await layout.execute(data as any);
      let cx = 0;
      let cy = 0;
      layout.forEachNode((n: any) => {
        pos.set(String(n.id), { x: n.x, y: n.y });
        if (String(n.id) === centerId) {
          cx = n.x;
          cy = n.y;
        }
      });
      // 平移使中心节点落在原点，便于 fitView 居中
      pos.forEach((p) => {
        p.x -= cx;
        p.y -= cy;
      });
    } finally {
      // 结束模拟，避免实例与定时器悬留
      try {
        (layout as any).stop?.();
      } catch {
        // ignore
      }
    }
    return pos;
  }

  if (mode === 'hierarchical') {
    if (!merged.nodes.has(centerId)) {
      return layoutComponents(merged);
    }
    const hopMap = computeHops(merged, centerId);
    const byHop = new Map<number, string[]>();
    ids.forEach((id) => {
      const h = hopMap.get(id) ?? 99;
      if (!byHop.has(h)) byHop.set(h, []);
      byHop.get(h)!.push(id);
    });
    byHop.forEach((arr, h) => {
      const n = arr.length;
      arr.forEach((id, i) => {
        pos.set(id, { x: h * HIER_COL_GAP, y: (i - (n - 1) / 2) * HIER_ROW_GAP });
      });
    });
    return pos;
  }

  // circular：中心居中，其余均匀分布在一个圆上
  const others = ids.filter((id) => id !== centerId);
  const count = others.length;
  const radius = Math.max(300, count * 64);
  pos.set(centerId, { x: 0, y: 0 });
  others.forEach((id, index) => {
    const angle = (index / Math.max(count, 1)) * Math.PI * 2 - Math.PI / 2;
    pos.set(id, { x: Math.cos(angle) * radius, y: Math.sin(angle) * radius });
  });
  return pos;
};

// 闭集没有单一中心：每个连通块单独成列，互不连通的设备不会叠在同一列。
const layoutComponents = (merged: MergedGraph): PosMap => {
  const adj = new Map<string, Set<string>>();
  merged.nodes.forEach((_, id) => adj.set(id, new Set()));
  merged.links.forEach((link) => {
    if (!adj.has(link.source_device)) adj.set(link.source_device, new Set());
    if (!adj.has(link.target_device)) adj.set(link.target_device, new Set());
    adj.get(link.source_device)!.add(link.target_device);
    adj.get(link.target_device)!.add(link.source_device);
  });
  const unseen = new Set(merged.nodes.keys());
  const pos: PosMap = new Map();
  let column = 0;
  while (unseen.size) {
    const start = unseen.values().next().value as string;
    const members: string[] = [];
    const queue = [start];
    unseen.delete(start);
    while (queue.length) {
      const current = queue.shift() as string;
      members.push(current);
      (adj.get(current) || new Set()).forEach((next) => {
        if (!unseen.has(next)) return;
        unseen.delete(next);
        queue.push(next);
      });
    }
    const count = members.length;
    members.forEach((id, index) => {
      pos.set(id, {
        x: column * HIER_COL_GAP,
        y: (index - (count - 1) / 2) * HIER_ROW_GAP,
      });
    });
    column += 1;
  }
  return pos;
};

const portLabel = (position: number, text: string) => ({
  ...buildNetworkTopoPortLabel(position, text),
});

interface BuiltGraph {
  nodes: any[];
  edges: any[];
}

// 把合并后的 nodes/links + 坐标转成 x6 图数据
const buildGraphData = (
  merged: MergedGraph,
  centerId: string,
  nameOf: (id: string) => string,
  subtitleOf: (id: string) => string,
  positions: PosMap
): BuiltGraph => {
  const ids = Array.from(merged.nodes.keys());
  const centers: Record<string, { x: number; y: number }> = {};

  const nodes = ids.map((id) => {
    const p = positions.get(id) || { x: 0, y: 0 };
    centers[id] = { x: p.x, y: p.y };
    const label = nameOf(id);
    const subtitle = subtitleOf(id);
    const isCenter = id === centerId;
    return {
      id,
      x: p.x - NODE_WIDTH / 2,
      y: p.y - NODE_HEIGHT / 2,
      width: NODE_WIDTH,
      height: NODE_HEIGHT,
      shape: DEVICE_NODE_SHAPE,
      data: {
        isCenter,
      },
      attrs: {
        body: { ...DEFAULT_BODY_ATTRS },
        ...applyNodeActiveGlow(isCenter),
        img: {
          'xlink:href': getIconUrl({
            icn: '',
            model_id: merged.nodes.get(id)?.model_id || '',
          }),
          filter: isCenter ? ACTIVE_GLOW.iconFilter : 'none',
        },
        lbl: { text: label, title: label },
        subLbl: { text: subtitle, title: subtitle },
      },
    };
  });

  const links = Array.from(merged.links.values());
  const pairCount: Record<string, number> = {};
  const pairIndex: Record<string, number> = {};
  links.forEach((l) => {
    const key = [l.source_device, l.target_device].sort().join('__');
    pairCount[key] = (pairCount[key] || 0) + 1;
  });

  const edges = links.map((l) => {
    const key = [l.source_device, l.target_device].sort().join('__');
    const total = pairCount[key];
    const idx = pairIndex[key] || 0;
    pairIndex[key] = idx + 1;

    let vertices: Array<{ x: number; y: number }> | undefined;
    if (total > 1) {
      const a = centers[l.source_device];
      const b = centers[l.target_device];
      if (a && b) {
        const mx = (a.x + b.x) / 2;
        const my = (a.y + b.y) / 2;
        const dx = b.x - a.x;
        const dy = b.y - a.y;
        const len = Math.hypot(dx, dy) || 1;
        const offset = (idx - (total - 1) / 2) * 48;
        if (offset !== 0) {
          vertices = [{ x: mx + (-dy / len) * offset, y: my + (dx / len) * offset }];
        }
      }
    }

    return {
      id: `edge-${l.relationship_id}`,
      source: {
        cell: l.source_device,
        selector: 'edgeHull',
        anchor: { name: 'nodeCenter' },
        connectionPoint: { name: 'boundary', args: { selector: 'edgeHull' } },
      },
      target: {
        cell: l.target_device,
        selector: 'edgeHull',
        anchor: { name: 'nodeCenter' },
        connectionPoint: { name: 'boundary', args: { selector: 'edgeHull' } },
      },
      vertices,
      connector: { name: 'smooth' },
      attrs: {
        line: {
          stroke: NETWORK_TOPO_VISUAL.edge.stroke,
          strokeWidth: NETWORK_TOPO_VISUAL.edge.strokeWidth,
          strokeLinecap: 'round',
          strokeLinejoin: 'round',
          targetMarker: null,
          sourceMarker: null,
          filter: 'drop-shadow(0 1px 2px rgba(28, 55, 92, 0.16))',
        },
      },
      labels: [
        portLabel(
          NETWORK_TOPO_VISUAL.portLabelPosition.source,
          stripDevicePrefix(l.source_inst_name, nameOf(l.source_device))
        ),
        portLabel(
          NETWORK_TOPO_VISUAL.portLabelPosition.target,
          stripDevicePrefix(l.target_inst_name, nameOf(l.target_device))
        ),
      ],
    };
  });

  return { nodes, edges };
};

export interface NetworkTopoFocusPayload {
  modelId: string;
  instUuid: string;
  instName?: string;
}

export interface NetworkTopoClosedSetDevice {
  modelId: string;
  instUuid: string;
  instName?: string;
}

interface NetworkTopoProps {
  modelId: string;
  instUuid: string;
  /** Hub flex layout: fill parent instead of viewport calc. Default false keeps detail page height. */
  fillContainer?: boolean;
  /**
   * Views hub with 2+ devices: draw only these devices and the interface
   * links between them. Detail page and a single hub selection omit this.
   */
  closedSetDevices?: NetworkTopoClosedSetDevice[];
  /** When provided (hub), enable 「设为当前」 via dblclick / context menu. */
  onRequestFocus?: (payload: NetworkTopoFocusPayload) => void;
  /** When provided (hub), enable 「查看详情」 via context menu. */
  onViewDetail?: (payload: NetworkTopoFocusPayload) => void;
  /** Hub-controlled hop depth from the selected device. Detail page keeps internal state. */
  centerHop?: NetworkTopoHop;
  onCenterHopChange?: (hop: NetworkTopoHop) => void;
}

const NetworkTopo: React.FC<NetworkTopoProps> = ({
  modelId,
  instUuid,
  fillContainer = false,
  closedSetDevices,
  onRequestFocus,
  onViewDetail,
  centerHop: centerHopProp,
  onCenterHopChange,
}) => {
  const { t } = useTranslation();
  const {
    getNetworkTopo,
    getNetworkTopoAmong,
    createInstanceAssociation,
    deleteInstanceAssociation,
  } = useInstanceApi();
  const closedSetKey = (closedSetDevices ?? []).map((item) => item.instUuid).join(',');
  const isClosedSet = (closedSetDevices?.length ?? 0) > 1;
  const closedSetDevicesRef = useRef(closedSetDevices);
  closedSetDevicesRef.current = closedSetDevices;
  const getNetworkTopoAmongRef = useRef(getNetworkTopoAmong);
  getNetworkTopoAmongRef.current = getNetworkTopoAmong;
  const layoutModeRef = useRef<LayoutMode>('hierarchical');
  const { getModelAssociations } = useModelApi();
  const { modelList } = useRelationships();
  const [loading, setLoading] = useState<boolean>(false);
  const [centerId, setCenterId] = useState<string>('');
  const [layoutMode, setLayoutMode] = useState<LayoutMode>('hierarchical');
  layoutModeRef.current = layoutMode;
  const [internalCenterHop, setInternalCenterHop] = useState<NetworkTopoHop>(
    NETWORK_TOPO_DEFAULT_CENTER_HOP
  );
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);
  const isHopControlled = centerHopProp != null;
  const centerHop = centerHopProp ?? internalCenterHop;
  const setCenterHop = useCallback((hop: NetworkTopoHop) => {
    if (!isHopControlled) setInternalCenterHop(hop);
    onCenterHopChange?.(hop);
  }, [isHopControlled, onCenterHopChange]);
  const mergedRef = useRef<MergedGraph>({ nodes: new Map(), links: new Map() });
  const expandedRef = useRef<Set<string>>(new Set());
  const hopMapRef = useRef<Map<string, number>>(new Map());
  const posRef = useRef<PosMap>(new Map());
  const graphRef = useRef<Graph | null>(null);
  const mountedRef = useRef<boolean>(true);
  const [graphData, setGraphData] = useState<BuiltGraph>({ nodes: [], edges: [] });

  // 编辑态
  const [editing, setEditing] = useState(false);
  const [addPanelOpen, setAddPanelOpen] = useState(false);
  const [pendingLink, setPendingLink] = useState<PendingLink | null>(null);
  const [graphInstance, setGraphInstance] = useState<Graph | null>(null);
  const [networkModels, setNetworkModels] = useState<string[]>([]);
  // 右键连线交互：已选起点 + 右键上下文菜单
  const [linkingSourceId, setLinkingSourceId] = useState<string | null>(null);
  const [menu, setMenu] = useState<ContextMenuInfo | null>(null);
  // 游离节点：id -> {node, x, y}，单独维护、并入渲染；仅内存，刷新即清空
  const floatingRef = useRef<
    Map<string, { node: NetworkTopoNode; x: number; y: number }>
  >(new Map());

  const modelOf = useCallback(
    (id: string) =>
      mergedRef.current.nodes.get(id)?.model_id ||
      floatingRef.current.get(id)?.node.model_id,
    []
  );
  const modelNameOf = useCallback(
    (mid: string) =>
      modelList.find((m: any) => m.model_id === mid)?.model_name || mid,
    [modelList]
  );

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  // 预取网络设备模型集（interface 的 belong 关联的 dst 模型）。
  // 只跑一次：getModelAssociations 每次渲染都是新引用，若入依赖会无限请求后端。
  useEffect(() => {
    getModelAssociations('interface')
      .then((assoc: any[]) =>
        setNetworkModels(
          (assoc || [])
            .filter(
              (a) => a.asst_id === 'belong' && a.src_model_id === 'interface'
            )
            .map((a) => a.dst_model_id)
        )
      )
      .catch(() => setNetworkModels([]));
     
  }, []);

  const rebuild = useCallback(async (center: string, mode: LayoutMode) => {
    // 渲染节点集 = 已合并节点 + 未连线的游离节点
    const renderNodes = new Map(mergedRef.current.nodes);
    hopMapRef.current = computeHops(mergedRef.current, center);
    const positions = await computePositions(
      mergedRef.current,
      center,
      mode,
      posRef.current
    );
    if (!mountedRef.current) return;
    floatingRef.current.forEach((f, id) => {
      if (!renderNodes.has(id)) {
        renderNodes.set(id, f.node);
        positions.set(id, { x: f.x, y: f.y });
      }
    });
    posRef.current = positions;
    setGraphData(
      buildGraphData(
        { nodes: renderNodes, links: mergedRef.current.links },
        center,
        (id) => renderNodes.get(id)?.name || id,
        (id) => modelNameOf(renderNodes.get(id)?.model_id || ''),
        positions
      )
    );
  }, [modelNameOf]);

  // 合并新拓扑数据；后端 expanded=true 的节点（已查询过其邻居）记入已展开集合
  const mergeData = useCallback((data: NetworkTopoData) => {
    const merged = mergedRef.current;
    const markExpanded = (n: NetworkTopoNode) => {
      merged.nodes.set(n.id, n);
      if (n.expanded) expandedRef.current.add(n.id);
    };
    (data.nodes || []).forEach(markExpanded);
    if (data.center) markExpanded(data.center);
    (data.links || []).forEach((l) => merged.links.set(l.relationship_id, l));
  }, []);

  // 初次加载 / 中心跳数变化：按当前选中设备重拉，右键多展开的部分收回
  useEffect(() => {
    if (!isHopControlled) {
      setInternalCenterHop(NETWORK_TOPO_DEFAULT_CENTER_HOP);
    }
    setSelectedNodeId(null);
  }, [instUuid, isHopControlled]);

  useEffect(() => {
    if (!isClosedSet) return;
    let cancelled = false;
    const load = async () => {
      setLoading(true);
      try {
        const uuids = (closedSetDevicesRef.current ?? []).map((item) => item.instUuid);
        if (uuids.length > NODE_LIMIT) {
          message.warning(t('Model.networkTopoNodeLimit'));
          return;
        }
        const data: NetworkTopoData = await getNetworkTopoAmongRef.current(uuids);
        if (cancelled || !mountedRef.current) return;
        mergedRef.current = { nodes: new Map(), links: new Map() };
        expandedRef.current = new Set();
        posRef.current = new Map();
        floatingRef.current = new Map();
        mergeData(data);
        setCenterId('');
        await rebuild('', layoutModeRef.current);
        if (data?.truncated) {
          message.warning(t('Model.networkTopoNodeLimit'));
        }
      } catch (error) {
        if (!cancelled && mountedRef.current) {
          const text = error instanceof Error ? error.message : '';
          message.error(text || t('common.operationFailed'));
        }
      } finally {
        if (!cancelled && mountedRef.current) setLoading(false);
      }
    };
    load();
    return () => {
      cancelled = true;
    };
     
  }, [isClosedSet, closedSetKey]);

  useEffect(() => {
    if (isClosedSet || !modelId || !instUuid) return;
    let cancelled = false;
    const load = async () => {
      setLoading(true);
      try {
        const data: NetworkTopoData = await getNetworkTopo(
          modelId,
          instUuid,
          centerHop
        );
        if (cancelled) return;
        // 接口异常或空响应可能没有 center，按空拓扑处理，避免崩溃
        const center = data?.center;
        if (!center?.id) return;
        mergedRef.current = { nodes: new Map(), links: new Map() };
        expandedRef.current = new Set();
        posRef.current = new Map();
        mergeData(data);
        setCenterId(center.id);
        await rebuild(center.id, layoutMode);
        if (data.truncated) {
          message.warning(t('Model.networkTopoNodeLimit'));
        }
      } catch {
        // 首屏拉取失败：保持空态，不抛未捕获异常
      } finally {
        if (!cancelled && mountedRef.current) setLoading(false);
      }
    };
    load();
    return () => {
      cancelled = true;
    };
     
  }, [isClosedSet, modelId, instUuid, centerHop]);

  // 右键：从该设备再向外展开 1 / 2 / 3 跳并合并进当前图
  const handleExpand = useCallback(
    async (node: NetworkTopoNode, depth: NetworkTopoHop) => {
      if (mergedRef.current.nodes.size >= NODE_LIMIT) {
        message.warning(t('Model.networkTopoNodeLimit'));
        return;
      }
      setLoading(true);
      try {
        const data: NetworkTopoData = await getNetworkTopo(
          node.model_id,
          node.id,
          depth
        );
        if (!mountedRef.current) return;
        mergeData(data);
        expandedRef.current.add(node.id);
        await rebuild(centerId, layoutMode);
        if (data.truncated || mergedRef.current.nodes.size >= NODE_LIMIT) {
          message.warning(t('Model.networkTopoNodeLimit'));
        }
      } catch {
        // 展开失败：允许用户重试
      } finally {
        if (mountedRef.current) setLoading(false);
      }
    },
    [getNetworkTopo, mergeData, rebuild, centerId, layoutMode, t]
  );

  const handleLayoutChange = useCallback(
    (mode: LayoutMode) => {
      setLayoutMode(mode);
      if (centerId) rebuild(centerId, mode);
    },
    [centerId, rebuild]
  );

  // 删除连线（已落库），更新合并图并 rebuild
  const handleDeleteLink = useCallback(
    async (relationshipId: string) => {
      const link = mergedRef.current.links.get(relationshipId);
      if (!link?.src_inst_uuid || !link?.dst_inst_uuid || !link?.model_asst_id) {
        message.error(t('common.operationFailed'));
        return;
      }
      await deleteInstanceAssociation(
        link.src_inst_uuid,
        link.dst_inst_uuid,
        link.model_asst_id
      );
      mergedRef.current.links.delete(relationshipId);
      message.success(t('successfullyDisassociated'));
      await rebuild(centerId, layoutMode);
    },
    [deleteInstanceAssociation, rebuild, centerId, layoutMode, t]
  );

  // 删除连线（带「采集可能加回」提示）
  const confirmDeleteLink = useCallback(
    (relationshipId: string) => {
      Modal.confirm({
        title: t('Model.networkTopoDeleteLinkTitle'),
        content: t('Model.networkTopoDeleteLinkContent'),
        centered: true,
        onOk: () => handleDeleteLink(relationshipId),
      });
    },
    [handleDeleteLink, t]
  );

  // 右键菜单：节点->新增连线菜单；边->删除连线菜单
  const handleContextMenu = useCallback((info: ContextMenuInfo) => {
    setMenu(info);
  }, []);

  const resolveFocusPayload = useCallback(
    (nodeId: string): NetworkTopoFocusPayload | null => {
      const n =
        mergedRef.current.nodes.get(nodeId) ||
        floatingRef.current.get(nodeId)?.node;
      if (!n?.model_id) return null;
      return {
        modelId: n.model_id,
        instUuid: n.id,
        instName: n.name,
      };
    },
    []
  );

  // 非编辑态右键节点 → 展开跳数 / 设为当前 / 查看详情
  const handleNodeContextMenu = useCallback(
    (nodeId: string, e: MouseEvent) => {
      if (editing) return;
      setMenu({ kind: 'node', id: nodeId, x: e.clientX, y: e.clientY });
    },
    [editing]
  );

  // Hub：双击节点 → 设为当前（详情页未传 onRequestFocus，不注册）
  useEffect(() => {
    if (!graphInstance || !onRequestFocus) return;
    const onDbl = ({ node }: { node: { id: string } }) => {
      const payload = resolveFocusPayload(String(node.id));
      if (payload) onRequestFocus(payload);
    };
    graphInstance.on('node:dblclick', onDbl);
    return () => {
      graphInstance.off('node:dblclick', onDbl);
    };
  }, [graphInstance, onRequestFocus, resolveFocusPayload]);

  // 连线进行中点击目标设备：校验后弹端口小窗
  const handlePickTarget = useCallback(
    (targetId: string) => {
      const sourceId = linkingSourceId;
      setLinkingSourceId(null);
      if (!sourceId) return;
      const v = validateConnection({
        sourceId,
        targetId,
        modelOf,
        networkModels,
      });
      if (!v.ok) {
        if (v.reason === 'self') message.warning(t('Model.networkTopoNoSelfLink'));
        else if (v.reason === 'not_network')
          message.warning(t('Model.networkTopoOnlyNetwork'));
        return;
      }
      setPendingLink({ sourceId, targetId });
    },
    [linkingSourceId, modelOf, networkModels, t]
  );

  // X6 编辑副作用：右键菜单 + 连线目标选择（左键拖动=移动设备）
  useTopoEditing({
    graph: graphInstance,
    editing,
    linkingSourceId,
    selectedNodeId,
    // 节点+边总数作为版本：连线/加设备/删线后变化，触发光标/高亮重应用
    revision: graphData.nodes.length + graphData.edges.length,
    onContextMenu: handleContextMenu,
    onPickTarget: handlePickTarget,
    onCancel: () => setLinkingSourceId(null),
  });

  // Esc 取消连线 / 关闭菜单
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setLinkingSourceId(null);
        setMenu(null);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  // 退出编辑态时清理连线/菜单状态
  useEffect(() => {
    if (!editing) {
      setLinkingSourceId(null);
      setMenu(null);
    }
  }, [editing]);

  // 端口小窗的端点信息
  const endpointOf = useCallback((id: string): PortEndpoint => {
    const n =
      mergedRef.current.nodes.get(id) || floatingRef.current.get(id)?.node;
    return { id, name: n?.name || id, model_id: n?.model_id || '' };
  }, []);

  // 端口小窗确认 -> 建 connect 关联 + 合并链路（游离节点转正）
  const handleConfirmLink = useCallback(
    async (r: {
      sourcePortId: string;
      sourcePortName: string;
      targetPortId: string;
      targetPortName: string;
    }) => {
      if (!pendingLink) return;
      const res = await createInstanceAssociation(
        buildConnectPayload(r.sourcePortId, r.targetPortId)
      );
      const { sourceId, targetId } = pendingLink;
      [sourceId, targetId].forEach((id) => {
        const f = floatingRef.current.get(id);
        if (f && !mergedRef.current.nodes.has(id)) {
          mergedRef.current.nodes.set(id, f.node);
          floatingRef.current.delete(id);
        }
      });
      const link = buildLinkFromConnection({
        srcInstUuid: String(res.src_inst_uuid || r.sourcePortId),
        dstInstUuid: String(res.dst_inst_uuid || r.targetPortId),
        sourceDevice: sourceId,
        targetDevice: targetId,
        sourcePortName: r.sourcePortName,
        targetPortName: r.targetPortName,
      });
      mergedRef.current.links.set(link.relationship_id, link);
      setPendingLink(null);
      message.success(t('successfullyAssociated'));
      await rebuild(centerId, layoutMode);
    },
    [pendingLink, createInstanceAssociation, rebuild, centerId, layoutMode, t]
  );

  // 添加画布外设备 -> 游离节点（受节点上限约束）
  const handleAddDevices = useCallback(
    (devices: AddableDevice[]) => {
      let idx = floatingRef.current.size + mergedRef.current.nodes.size;
      devices.forEach((d) => {
        if (mergedRef.current.nodes.has(d.id) || floatingRef.current.has(d.id))
          return;
        if (
          mergedRef.current.nodes.size + floatingRef.current.size >=
          NODE_LIMIT
        ) {
          message.warning(t('Model.networkTopoNodeLimit'));
          return;
        }
        const pos = nextFloatingPosition(idx++);
        floatingRef.current.set(d.id, {
          node: { id: d.id, name: d.name, model_id: d.model_id, expanded: false },
          x: pos.x,
          y: pos.y,
        });
      });
      rebuild(centerId, layoutMode);
    },
    [rebuild, centerId, layoutMode, t]
  );

  const existingIds = new Set<string>([
    ...Array.from(mergedRef.current.nodes.keys()),
    ...Array.from(floatingRef.current.keys()),
  ]);

  const hasGraph = graphData.nodes.length > 0;
  const handleCanvasNodeClick = useCallback(
    (id: string) => {
      if (editing) return;
      setSelectedNodeId(id);
    },
    [editing]
  );
  const handleCanvasBlankClick = useCallback(() => {
    if (editing) return;
    setSelectedNodeId(null);
  }, [editing]);

  const handleContextExpand = (depth: NetworkTopoHop) => {
    if (!menu || menu.kind !== 'node') return;
    const target =
      mergedRef.current.nodes.get(menu.id) ||
      floatingRef.current.get(menu.id)?.node;
    setMenu(null);
    if (target) handleExpand(target, depth);
  };

  const showToolbarHopControl = !isHopControlled && !isClosedSet;

  return (
    <div className={fillContainer ? 'h-full min-h-0' : undefined}>
      <Spin
        spinning={loading}
        wrapperClassName={
          fillContainer
            ? 'h-full [&_.ant-spin-container]:h-full'
            : undefined
        }
      >
        <div
          className={topoStyle.topo}
          style={{
            height: fillContainer ? '100%' : 'calc(100vh - 128px)',
            minHeight: fillContainer ? 0 : 560,
            position: 'relative',
            ...NETWORK_TOPO_VISUAL.canvas,
          }}
        >
          {editing && (
            <div
              className="absolute right-4 top-[64px] z-20 px-3 py-1.5 text-[13px] flex items-center gap-1.5"
              style={{
                borderRadius: 8,
                background: linkingSourceId
                  ? 'rgba(232, 243, 255, 0.94)'
                  : 'rgba(255, 255, 255, 0.88)',
                border: '1px solid rgba(205, 222, 241, 0.9)',
                boxShadow: '0 8px 22px rgba(37, 72, 111, 0.08)',
                color: linkingSourceId
                  ? HUB_COLOR
                  : 'var(--color-text-3, #86909c)',
                backdropFilter: 'blur(8px)',
              }}
            >
              <InfoCircleOutlined style={{ color: HUB_COLOR }} />
              {linkingSourceId
                ? t('Model.networkTopoPickTargetHint')
                : t('Model.networkTopoEditHint')}
            </div>
          )}
          {showToolbarHopControl && !hasGraph && !loading && (
            <div className="absolute left-4 top-4 z-20">
              <HopDepthControl value={centerHop} onChange={setCenterHop} />
            </div>
          )}
          {hasGraph ? (
            <NetworkTopologyX6Canvas
              data={graphData}
              centerId={centerId}
              editing={editing}
              graphRef={graphRef}
              // 身份 / 布局模式变化时适配视口；不含坐标，避免拖点触发 fitView
              fitViewKey={[
                layoutMode,
                centerId,
                graphData.nodes.map((node) => node.id).join(','),
                graphData.edges.map((edge) => edge.id).join(','),
              ].join('|')}
              onGraphReady={setGraphInstance}
              onNodeClick={handleCanvasNodeClick}
              onBlankClick={handleCanvasBlankClick}
              onNodeContextMenu={handleNodeContextMenu}
              toolbar={{
                align: 'split',
                prefix: (
                  <div className={topoStyle.topoCommandBar} style={{ marginTop: 0 }}>
                    {showToolbarHopControl && (
                      <HopDepthControl
                        value={centerHop}
                        onChange={setCenterHop}
                      />
                    )}
                    <EditToolbar
                      editing={editing}
                      onToggle={() => setEditing((v) => !v)}
                      onAddDevice={() => setAddPanelOpen(true)}
                    />
                  </div>
                ),
                layoutMode,
                onLayoutChange: (value) => handleLayoutChange(value as LayoutMode),
                layoutOptions: [
                  { label: t('Model.layoutHierarchical'), value: 'hierarchical' },
                  { label: t('Model.layoutForce'), value: 'force' },
                  { label: t('Model.layoutCircular'), value: 'circular' },
                ],
                labels: {
                  zoomOut: t('Model.networkTopoZoomOut'),
                  zoomIn: t('Model.networkTopoZoomIn'),
                  fitView: t('Model.networkTopoFitView'),
                  exportImage: t('Model.exportImage'),
                },
                exportFileName: 'network-topo',
              }}
              minimap={{
                width: 200,
                height: 120,
                style: NETWORK_TOPO_VISUAL.minimap,
              }}
            />
          ) : (
            !loading && (
              <div className="flex h-full items-center justify-center">
                <StandardEmptyState fill description={t('Model.noNetworkTopo')} />
              </div>
            )
          )}
        </div>
      </Spin>
      <PortLinkModal
        open={!!pendingLink}
        source={pendingLink ? endpointOf(pendingLink.sourceId) : null}
        target={pendingLink ? endpointOf(pendingLink.targetId) : null}
        onCancel={() => setPendingLink(null)}
        onConfirm={handleConfirmLink}
      />
      <AddDevicePanel
        open={addPanelOpen}
        onClose={() => setAddPanelOpen(false)}
        existingIds={existingIds}
        modelNameOf={modelNameOf}
        onAdd={handleAddDevices}
      />
      {menu && (
        <>
          {/* 透明遮罩：点空白处关闭菜单 */}
          <div
            className="fixed inset-0 z-[1000]"
            onClick={() => setMenu(null)}
            onContextMenu={(e) => {
              e.preventDefault();
              setMenu(null);
            }}
          />
          <div
            className="fixed z-[1001] min-w-[120px] py-1 rounded shadow-lg"
            style={{
              left: menu.x,
              top: menu.y,
              background: 'var(--color-bg-1, #fff)',
              border: '1px solid var(--color-border-2, #e5e6eb)',
            }}
          >
            {menu.kind === 'node' ? (
              <>
                {!isClosedSet && (
                  <>
                    <div
                      className="px-3 py-1.5 text-[13px] cursor-pointer hover:bg-[var(--color-fill-1,#f2f3f5)]"
                      onClick={() => handleContextExpand(1)}
                    >
                      {t('Model.networkTopoExpandOne')}
                    </div>
                    <div
                      className="px-3 py-1.5 text-[13px] cursor-pointer hover:bg-[var(--color-fill-1,#f2f3f5)]"
                      onClick={() => handleContextExpand(2)}
                    >
                      {t('Model.networkTopoExpandTwo')}
                    </div>
                    <div
                      className="px-3 py-1.5 text-[13px] cursor-pointer hover:bg-[var(--color-fill-1,#f2f3f5)]"
                      onClick={() => handleContextExpand(3)}
                    >
                      {t('Model.networkTopoExpandThree')}
                    </div>
                  </>
                )}
                {editing && (
                  <div
                    className="px-3 py-1.5 text-[13px] cursor-pointer hover:bg-[var(--color-fill-1,#f2f3f5)]"
                    onClick={() => {
                      setLinkingSourceId(menu.id);
                      setMenu(null);
                    }}
                  >
                    {t('Model.networkTopoAddLink')}
                  </div>
                )}
                {onRequestFocus && (
                  <div
                    className="px-3 py-1.5 text-[13px] cursor-pointer hover:bg-[var(--color-fill-1,#f2f3f5)]"
                    onClick={() => {
                      const payload = resolveFocusPayload(menu.id);
                      if (payload) onRequestFocus(payload);
                      setMenu(null);
                    }}
                  >
                    {t('ViewsHub.setAsCurrent')}
                  </div>
                )}
                {onViewDetail && (
                  <div
                    className="px-3 py-1.5 text-[13px] cursor-pointer hover:bg-[var(--color-fill-1,#f2f3f5)]"
                    onClick={() => {
                      const payload = resolveFocusPayload(menu.id);
                      if (payload) onViewDetail(payload);
                      setMenu(null);
                    }}
                  >
                    {t('ViewsHub.viewDetail')}
                  </div>
                )}
              </>
            ) : (
              <div
                className="px-3 py-1.5 text-[13px] cursor-pointer text-[var(--color-error,#f53f3f)] hover:bg-[var(--color-fill-1,#f2f3f5)]"
                onClick={() => {
                  confirmDeleteLink(menu.id);
                  setMenu(null);
                }}
              >
                {t('Model.networkTopoDeleteLink')}
              </div>
            )}
          </div>
        </>
      )}
    </div>
  );
};

export default NetworkTopo;
