// CDN tracing asset. Loaded only when the snippet turns tracing on.
// `@grafana/faro-web-sdk` is rewritten to the main bundle's module object.
import { createCoreRumTracing } from '../src/tracing.ts';

declare global {
  interface Window {
    __coreRumTracing?: {
      createCoreRumTracing: typeof createCoreRumTracing;
    };
  }
}

window.__coreRumTracing = { createCoreRumTracing };
