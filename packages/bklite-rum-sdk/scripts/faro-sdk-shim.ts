// Build-only stand-in for `@grafana/faro-web-sdk` inside the CDN tracing script.
// The main CDN bundle publishes its module bindings on this global. `faro` is
// read live because Faro reassigns that binding inside `registerFaro`.
type FaroModule = {
  faro: { api: Record<string, unknown> };
  BaseInstrumentation: new (...args: unknown[]) => unknown;
  getUrlFromResource: (...args: unknown[]) => unknown;
  isArray: (value: unknown) => boolean;
  unknownString: string;
  UserActionState: { Started: number };
  VERSION: string;
};

function sdk(): FaroModule {
  const value = (globalThis as { __coreRumFaroWebSdk?: FaroModule }).__coreRumFaroWebSdk;
  if (!value) throw new Error('bklite-rum-tracing loaded before bklite-rum-sdk.js');
  return value;
}

export const faro = new Proxy({} as FaroModule['faro'], {
  get(_target, prop) {
    const current = sdk().faro as unknown as Record<PropertyKey, unknown>;
    const value = current[prop];
    return typeof value === 'function' ? value.bind(current) : value;
  },
  set(_target, prop, value) {
    (sdk().faro as unknown as Record<PropertyKey, unknown>)[prop] = value;
    return true;
  },
});

export const BaseInstrumentation = sdk().BaseInstrumentation;
export const getUrlFromResource = (...args: unknown[]) => sdk().getUrlFromResource(...args);
export const isArray = (value: unknown) => sdk().isArray(value);
export const unknownString = sdk().unknownString;
export const UserActionState = sdk().UserActionState;
export const VERSION = sdk().VERSION;
