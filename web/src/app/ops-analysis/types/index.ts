import type { CanvasType } from '@/app/ops-analysis/constants/canvasTypes';

export type DirectoryType = 'directory' | CanvasType | 'settings';
export type CreateDirectoryType = 'directory' | CanvasType;
export type ModalAction = 'addRoot' | 'addChild' | 'edit';

export interface DirItem {
  id: string;
  data_id: string; 
  name: string;
  type: DirectoryType;
  children?: DirItem[];
  desc?: string;
  groups?: number[];
  is_build_in?: boolean;
  permissions?: string[];
}

export interface SidebarProps {
  onSelect?: (type: DirectoryType, itemInfo?: DirItem) => void;
  onHydrateSelection?: (type: DirectoryType, itemInfo?: DirItem) => void;
  onTreeLoaded?: (items: DirItem[]) => void;
  onDataUpdate?: (updatedItem: DirItem) => void;
  onCanvasContentReplaced?: (item: DirItem) => void;
  beforeImportUpdate?: (item: DirItem) => boolean | Promise<boolean>;
  panel?: 'directory' | 'carousel';
  carouselId?: string | null;
  carouselRefreshKey?: number;
  onPanelChange?: (panel: 'directory' | 'carousel') => void;
  onSelectCarousel?: (id: string) => void;
  onAutoSelectCarousel?: (id: string) => void;
  prepareCarouselLeave?: () => Promise<boolean>;
  hasUnsavedCarouselChanges?: () => boolean;
  onCarouselCreated?: (id: number, openEditor: boolean) => void;
  onCarouselUpdated?: () => void;
  onCarouselDeleted?: (id: number) => void;
}

export interface SidebarRef {
  clearSelection: () => void;
  setSelectedKeys: (keys: React.Key[]) => void;
}

export interface FormValues {
  name: string;
  desc?: string;
  groups?: number[];
  canvasType?: CanvasType;
  baseUrl?: string;
  token?: string;
}

export interface ItemData {
  name: string;
  desc?: string;
  directory?: number;
  parent?: number | null;
  groups?: number[];
  view_sets?: unknown;
  base_url?: string;
  token?: string;
}

export interface IconWithSize {
  width?: number;
  height?: number;
  size?: number;
}
