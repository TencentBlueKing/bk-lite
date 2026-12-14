import { describe, expect, it } from 'vitest';

import { stripBrowserTrailingSlash } from '@/utils/request';

describe('stripBrowserTrailingSlash', () => {
  it('drops the slash that makes Next.js 308 list_proxys before the proxy runs', () => {
    expect(stripBrowserTrailingSlash('/cmdb/api/instance/list_proxys/')).toBe(
      '/cmdb/api/instance/list_proxys',
    );
  });

  it('keeps the query string and leaves an already bare path alone', () => {
    expect(
      stripBrowserTrailingSlash('/core/api/user_group/user_list/?page=1'),
    ).toBe('/core/api/user_group/user_list?page=1');
    expect(stripBrowserTrailingSlash('/cmdb/api/instance/list_proxys')).toBe(
      '/cmdb/api/instance/list_proxys',
    );
    expect(stripBrowserTrailingSlash('/')).toBe('/');
    expect(stripBrowserTrailingSlash('https://example.com/list_proxys/')).toBe(
      'https://example.com/list_proxys/',
    );
  });
});
