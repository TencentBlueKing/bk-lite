export interface ApplicationResourceNode {
  id: string;
  name: string;
  model_id: string;
  model_name?: string;
  hop: number;
  category: string;
  app_topo_layer?: string;
}

export interface ApplicationResourceLink {
  id: string;
  source: string;
  target: string;
  asst_id?: string;
  model_asst_id?: string;
}

export interface ApplicationResourceTopologyData {
  center: ApplicationResourceNode;
  nodes: ApplicationResourceNode[];
  links: ApplicationResourceLink[];
  truncated: boolean;
}
