export const COLLECTION_LIST_PATH = '/cmdb/assetManage/autoDiscovery/collection';

const DEFAULT_PAGE = 1;
const DEFAULT_PAGE_SIZE = 20;

export interface CollectionListFilters {
  name?: string;
  execStatus?: string | number;
  page?: number;
  pageSize?: number;
}

export function writeCollectionListFilters(
  params: URLSearchParams,
  filters: CollectionListFilters,
) {
  const name = String(filters.name || '').trim();
  if (name) {
    params.set('name', name);
  } else {
    params.delete('name');
  }

  if (filters.execStatus !== undefined && filters.execStatus !== null && String(filters.execStatus) !== '') {
    params.set('exec_status', String(filters.execStatus));
  } else {
    params.delete('exec_status');
  }

  const page = Number(filters.page || DEFAULT_PAGE);
  if (page > DEFAULT_PAGE) {
    params.set('page', String(page));
  } else {
    params.delete('page');
  }

  const pageSize = Number(filters.pageSize || DEFAULT_PAGE_SIZE);
  if (pageSize !== DEFAULT_PAGE_SIZE) {
    params.set('page_size', String(pageSize));
  } else {
    params.delete('page_size');
  }
}

export function readCollectionListFilters(params: URLSearchParams): {
  name: string;
  execStatus: number | undefined;
  page: number;
  pageSize: number;
} {
  const execRaw = params.get('exec_status');
  const execStatus = execRaw !== null && execRaw !== '' && Number.isFinite(Number(execRaw))
    ? Number(execRaw)
    : undefined;
  const page = Number(params.get('page') || DEFAULT_PAGE);
  const pageSize = Number(params.get('page_size') || DEFAULT_PAGE_SIZE);
  return {
    name: params.get('name') || '',
    execStatus,
    page: page > 0 ? page : DEFAULT_PAGE,
    pageSize: pageSize > 0 ? pageSize : DEFAULT_PAGE_SIZE,
  };
}

export function collectionListHref(params: URLSearchParams) {
  const next = new URLSearchParams(params.toString());
  next.delete('taskId');
  const query = next.toString();
  return query ? `${COLLECTION_LIST_PATH}?${query}` : COLLECTION_LIST_PATH;
}

export function collectionRunHref(taskId: string | number, from: string) {
  return `${COLLECTION_LIST_PATH}/run/${taskId}?from=${encodeURIComponent(from)}`;
}

export function collectionListReturnPath(from: string | null) {
  if (!from) {
    return COLLECTION_LIST_PATH;
  }
  let decoded = from;
  try {
    decoded = decodeURIComponent(from);
  } catch {
    return COLLECTION_LIST_PATH;
  }
  if (!decoded.startsWith(COLLECTION_LIST_PATH) || decoded.startsWith('//') || decoded.includes('://')) {
    return COLLECTION_LIST_PATH;
  }
  try {
    const url = new URL(decoded, 'http://local.invalid');
    if (url.pathname !== COLLECTION_LIST_PATH) {
      return COLLECTION_LIST_PATH;
    }
    url.searchParams.delete('taskId');
    const query = url.searchParams.toString();
    return query ? `${COLLECTION_LIST_PATH}?${query}` : COLLECTION_LIST_PATH;
  } catch {
    return COLLECTION_LIST_PATH;
  }
}
