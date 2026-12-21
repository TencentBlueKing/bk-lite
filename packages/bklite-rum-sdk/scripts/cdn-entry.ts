// CDN entry: self-contained IIFE for the generated <script src> snippet.
// Bundles @grafana/faro-web-sdk so a no-build site can call window.initCoreRum.
// The same module object is published for the optional tracing script.
import {
  BaseInstrumentation,
  faro,
  getUrlFromResource,
  isArray,
  unknownString,
  UserActionState,
  VERSION,
} from '@grafana/faro-web-sdk';

import { initCoreRum } from '../src/cdn.ts';

const root = globalThis as typeof globalThis & {
  initCoreRum: typeof initCoreRum;
  __coreRumFaroWebSdk?: {
    readonly faro: typeof faro;
    BaseInstrumentation: typeof BaseInstrumentation;
    getUrlFromResource: typeof getUrlFromResource;
    isArray: typeof isArray;
    unknownString: typeof unknownString;
    UserActionState: typeof UserActionState;
    VERSION: typeof VERSION;
  };
};

root.__coreRumFaroWebSdk = {
  get faro() {
    return faro;
  },
  BaseInstrumentation,
  getUrlFromResource,
  isArray,
  unknownString,
  UserActionState,
  VERSION,
};
root.initCoreRum = initCoreRum;
