export const DEFAULT_RELATIONSHIP_TAB = 'list';

export const RELATIONSHIP_SEGMENTED_TABS = ['list', 'topo'] as const;

export const RELATIONSHIP_SPECIALTY_TABS = [
  'network',
  'ipam',
  'appOverview',
  'serviceTree',
  'rackView',
  'roomView',
] as const;

export type RelationshipWidgetStatus = 'unavailable' | 'loading' | 'ready';

export function relationshipSegmentedTabs(): readonly string[] {
  return RELATIONSHIP_SEGMENTED_TABS;
}

export function buildAllowedRelationshipTabs(input: {
  themes: readonly string[];
  modelId: string;
}): string[] {
  const tabs: string[] = [...RELATIONSHIP_SEGMENTED_TABS];
  if (input.themes.includes('network')) {
    tabs.push('network');
  }
  if (input.themes.includes('ipam')) {
    tabs.push('ipam');
  }
  if (input.themes.includes('app_overview')) {
    tabs.push('appOverview');
  }
  if (input.themes.includes('service_tree') && input.modelId === 'system') {
    tabs.push('serviceTree');
  }
  if (input.modelId === 'rack') {
    tabs.push('rackView');
  }
  if (input.modelId === 'server_room') {
    tabs.push('roomView');
  }
  return tabs;
}

export function isRelationshipSpecialtyTab(tab: string): boolean {
  return (RELATIONSHIP_SPECIALTY_TABS as readonly string[]).includes(tab);
}

export function shouldShowRelationshipSegmented(activeTab: string): boolean {
  return (RELATIONSHIP_SEGMENTED_TABS as readonly string[]).includes(activeTab);
}

export function shouldShowRelationshipHeader(input: {
  activeTab: string;
  themesLoadError: boolean;
}): boolean {
  return shouldShowRelationshipSegmented(input.activeTab) || input.themesLoadError;
}

interface SearchParamsLike {
  toString: () => string;
}

export function relationshipGatesSettled(input: {
  themesReady: boolean;
  widgetStatus: RelationshipWidgetStatus;
}): boolean {
  return input.themesReady && input.widgetStatus !== 'loading';
}

export function normalizeRelationshipTab(input: {
  requestedTab: string;
  allowedTabs: readonly string[];
  gatesSettled: boolean;
  fallback?: string;
}): { tab: string; shouldRewrite: boolean } {
  const fallback = input.fallback ?? DEFAULT_RELATIONSHIP_TAB;
  const requested = String(input.requestedTab || '').trim() || fallback;
  if (input.allowedTabs.includes(requested)) {
    return { tab: requested, shouldRewrite: false };
  }
  if (!input.gatesSettled) {
    return { tab: requested, shouldRewrite: false };
  }
  return {
    tab: fallback,
    shouldRewrite: requested !== fallback,
  };
}

export function isAllowedRelationshipTab(
  tab: string,
  allowedTabs: readonly string[],
): boolean {
  return allowedTabs.includes(tab);
}

export const buildRelationshipTabHref = (
  path: string,
  searchParams: SearchParamsLike,
  tab: string
): string => {
  const params = new URLSearchParams(searchParams.toString());
  params.set('tab', tab);
  const query = params.toString();
  return query ? `${path}?${query}` : path;
};

export const isRelationshipMenuActive = (
  pathMatches: boolean,
  currentTab: string,
  shortcutTabs: string[]
): boolean => pathMatches && !shortcutTabs.includes(currentTab);
