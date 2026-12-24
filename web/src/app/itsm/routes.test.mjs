// @vitest-environment node
import { AsyncLocalStorage } from 'node:async_hooks';
import { afterAll, expect, it, vi } from 'vitest';
import nextConfig from '../../../next.config.mjs';

vi.stubGlobal('AsyncLocalStorage', AsyncLocalStorage);
afterAll(() => vi.unstubAllGlobals());
const { unstable_getResponseFromNextConfig } = await import('next/experimental/testing/server.js');

const applyRoutes = path => unstable_getResponseFromNextConfig({
  url: new URL(path, 'https://portal.example').href,
  nextConfig,
});

it.each(['/itsm', '/itsm/?third_login_code=bklite', '/itsm/auth/callback?state=example', '/api/proxy/itsm/api/tickets'])(
  '旧版路径和内部 API 不转到新版门户 %s',
  async path => {
    const response = await applyRoutes(path);
    expect(response.headers.get('x-middleware-rewrite')).toBeNull();
    const destination = response.headers.get('location');
    if (destination) {
      const target = new URL(destination);
      expect(target.origin).toBe('https://portal.example');
      expect(target.pathname + target.search).toBe(path.replace('/?', '?'));
    }
  },
);

it.each(['/itsp/portal', '/itsp/portal/services', '/itsp/tickets/7?task_id=9&locale=en'])(
  '新门户深链保留地址和查询参数 %s',
  async path => {
    const response = await applyRoutes(path);
    expect(response.headers.get('location')).toBeNull();
    expect(response.headers.get('x-middleware-rewrite')).toBe('https://portal.example' + path.replace('/itsp/', '/itsm/'));
  },
);
