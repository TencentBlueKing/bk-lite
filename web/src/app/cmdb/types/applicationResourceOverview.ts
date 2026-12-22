export interface ApplicationResourceApp {
  id: string;
  name: string;
  model_id: string;
}

export type {
  ApplicationResourceNode,
  ApplicationResourceLink,
  ApplicationResourceTopologyData,
} from '@/components/network-topology/applicationTypes';

export interface ApplicationResourceItem {
  id: string;
  name: string;
  model_id: string;
  hop: number;
}

export interface ApplicationResourceListData {
  groups: Record<string, ApplicationResourceItem[]>;
  counts: Record<string, number>;
}

export interface ApplicationResourceInstanceColumn {
  key: string;
  title: string;
}

export interface ApplicationResourceInstanceGroup {
  model_id: string;
  model_name?: string;
  columns: string[];
  column_defs: ApplicationResourceInstanceColumn[];
  count: number;
  items: Record<string, string>[];
}

export interface ApplicationResourceInstanceListData {
  groups: ApplicationResourceInstanceGroup[];
  total: number;
}
