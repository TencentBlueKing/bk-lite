import { describe, expect, it } from 'vitest';
import {
  COLLECTION_LIST_PATH,
  collectionListHref,
  collectionListReturnPath,
  collectionRunHref,
  readCollectionListFilters,
  writeCollectionListFilters,
} from '../collectionListQuery';

describe('collection list query', () => {
  it('writes keyword, status and page, and omits defaults', () => {
    const params = new URLSearchParams('plugin=mysql&category=database');
    writeCollectionListFilters(params, {
      name: 'prod',
      execStatus: 3,
      page: 2,
      pageSize: 20,
    });
    expect(params.get('name')).toBe('prod');
    expect(params.get('exec_status')).toBe('3');
    expect(params.get('page')).toBe('2');
    expect(params.get('page_size')).toBeNull();
  });

  it('restores filters from the address', () => {
    const filters = readCollectionListFilters(
      new URLSearchParams('plugin=mysql&name=prod&exec_status=3&page=2&page_size=50'),
    );
    expect(filters).toEqual({
      name: 'prod',
      execStatus: 3,
      page: 2,
      pageSize: 50,
    });
  });

  it('builds a return address without taskId', () => {
    expect(
      collectionListHref(new URLSearchParams('plugin=mysql&taskId=9&name=prod&page=2')),
    ).toBe(`${COLLECTION_LIST_PATH}?plugin=mysql&name=prod&page=2`);
  });

  it('returns to the original list and ignores a foreign from', () => {
    const from = `${COLLECTION_LIST_PATH}?plugin=mysql&name=prod&exec_status=3&page=2`;
    expect(collectionListReturnPath(from)).toBe(from);
    expect(collectionListReturnPath('https://evil.example/cmdb')).toBe(COLLECTION_LIST_PATH);
    expect(collectionListReturnPath('/other')).toBe(COLLECTION_LIST_PATH);
    expect(collectionRunHref(12, from)).toContain('from=');
  });
});
