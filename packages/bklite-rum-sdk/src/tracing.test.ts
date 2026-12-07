import { context, propagation, trace } from '@opentelemetry/api';
import { BaseTransport, initializeFaro, type TransportItem } from '@grafana/faro-web-sdk';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { TRACE_PROPAGATED_ATTRIBUTE, createCoreRumTracing, originToTraceHeaderPattern } from './tracing';

const TRACEPARENT = /^00-[0-9a-f]{32}-[0-9a-f]{16}-01$/;
const xhrOpen = XMLHttpRequest.prototype.open;
const xhrSend = XMLHttpRequest.prototype.send;
const xhrSetRequestHeader = XMLHttpRequest.prototype.setRequestHeader;

class SilentTransport extends BaseTransport {
  readonly name = 'silent';
  readonly version = 'test';
  readonly captured: TransportItem[] = [];

  getIgnoreUrls() {
    return [];
  }

  isBatched() {
    return false;
  }

  send(items: TransportItem | TransportItem[]) {
    this.captured.push(...(Array.isArray(items) ? items : [items]));
  }
}

function headerOf(input: RequestInfo | URL, init?: RequestInit): string | null {
  if (input instanceof Request) return input.headers.get('traceparent');
  return new Headers(init?.headers).get('traceparent');
}

describe('trace header origins', () => {
  it('anchors listed origins and allows only the default port', () => {
    const https = originToTraceHeaderPattern('https://api.example.com');
    expect(https.source).toBe(String.raw`^https:\/\/api\.example\.com(?::443)?([/?#]|$)`);
    expect(https.test('https://api.example.com/v1')).toBe(true);
    expect(https.test('https://api.example.com:443/v1')).toBe(true);
    expect(https.test('https://api.example.com?x=1')).toBe(true);
    expect(https.test('https://api.example.com#top')).toBe(true);
    expect(https.test('https://api.example.com.evil.test/v1')).toBe(false);
    expect(https.test('https://api.example.com:444/v1')).toBe(false);
    expect(https.test('https://evil.test/https://api.example.com/v1')).toBe(false);

    const http = originToTraceHeaderPattern('http://api.example.com');
    expect(http.test('http://api.example.com/v1')).toBe(true);
    expect(http.test('http://api.example.com:80/v1')).toBe(true);
    expect(http.test('http://api.example.com:8080/v1')).toBe(false);

    const port = originToTraceHeaderPattern('https://api.example.com:8443');
    expect(port.test('https://api.example.com:8443/v1')).toBe(true);
    expect(port.test('https://api.example.com/v1')).toBe(false);
  });
});

describe('createCoreRumTracing', () => {
  afterEach(() => {
    XMLHttpRequest.prototype.open = xhrOpen;
    XMLHttpRequest.prototype.send = xhrSend;
    XMLHttpRequest.prototype.setRequestHeader = xhrSetRequestHeader;
    trace.disable();
    propagation.disable();
    context.disable();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it('injects a sampled traceparent only for same-origin and listed origins', async () => {
    const requests: Array<{ url: string; traceparent: string | null }> = [];
    const events: Array<{ name: string; attrs: Record<string, string> }> = [];
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        requests.push({
          url: input instanceof Request ? input.url : String(input),
          traceparent: headerOf(input, init),
        });
        return new Response('ok', { status: 200 });
      }),
    );
    const faro = initializeFaro({
      app: { name: 'checkout', environment: 'test' },
      instrumentations: [
        createCoreRumTracing({
          propagateTraceHeaderCorsUrls: ['https://api.example.com', 'http://api.example.com'],
        }),
      ],
      isolate: true,
      sessionTracking: { enabled: false },
      trackResources: false,
      transports: [new SilentTransport()],
    });
    if (!faro) throw new Error('faro did not initialize');
    const originalPush = faro.api.pushEvent.bind(faro.api);
    faro.api.pushEvent = ((name: string, attrs?: Record<string, string>) => {
      events.push({ name, attrs: attrs ?? {} });
      return originalPush(name, attrs);
    }) as typeof faro.api.pushEvent;

    faro.api.setSession({ id: 'sampled', attributes: { isSampled: 'true' } });
    const seen: string[] = [];
    XMLHttpRequest.prototype.setRequestHeader = function setRequestHeader(name: string, value: string) {
      if (name.toLowerCase() === 'traceparent') seen.push(value);
      return xhrSetRequestHeader.call(this, name, value);
    };
    await fetch(`${location.origin}/api/same`);
    await fetch('https://api.example.com/v1');
    await fetch('https://api.example.com:443/v1');
    await fetch('https://api.example.com?x=1');
    await fetch('http://api.example.com/v1');
    await fetch('https://api.example.com.evil.test/v1');
    await fetch('https://other.example.test/v1');
    await fetch('https://api.example.com:8443/v1');
    const xhr = new XMLHttpRequest();
    xhr.open('GET', `${location.origin}/api/xhr`);
    xhr.send();
    xhr.dispatchEvent(new Event('load'));

    const flagged = (url: string) => requests.find((request) => request.url === url)?.traceparent;
    expect(flagged(`${location.origin}/api/same`)).toMatch(TRACEPARENT);
    expect(flagged('https://api.example.com/v1')).toMatch(TRACEPARENT);
    expect(flagged('https://api.example.com/?x=1')).toMatch(TRACEPARENT);
    expect(flagged('http://api.example.com/v1')).toMatch(TRACEPARENT);
    expect(flagged('https://api.example.com.evil.test/v1')).toBeNull();
    expect(flagged('https://other.example.test/v1')).toBeNull();
    expect(flagged('https://api.example.com:8443/v1')).toBeNull();
    expect(seen).toEqual([expect.stringMatching(TRACEPARENT)]);

    await vi.waitFor(
      () => {
        expect(events.filter((event) => event.name === 'faro.tracing.fetch').length).toBeGreaterThanOrEqual(7);
      },
      { timeout: 4_000 },
    );
    const fetchEvents = events.filter((event) => event.name === 'faro.tracing.fetch');
    const mark = (url: string) =>
      fetchEvents.find((event) => event.attrs['http.url'] === url)?.attrs[TRACE_PROPAGATED_ATTRIBUTE];
    expect(mark(`${location.origin}/api/same`)).toBe('1');
    expect(mark('https://api.example.com/v1')).toBe('1');
    expect(mark('https://api.example.com.evil.test/v1')).toBe('0');
    expect(mark('https://other.example.test/v1')).toBe('0');
    expect(mark('https://api.example.com:8443/v1')).toBe('0');
    expect(fetchEvents.some((event) => event.attrs['http.status_code'] === '200')).toBe(true);
    const xhrEvent = events.find((event) => event.name === 'faro.tracing.xml-http-request');
    expect(xhrEvent?.attrs[TRACE_PROPAGATED_ATTRIBUTE]).toBe('1');
    expect(xhrEvent?.attrs['http.url']).toContain('/api/xhr');

    requests.length = 0;
    seen.length = 0;
    faro.api.setSession({ id: 'unsampled', attributes: { isSampled: 'false' } });
    await fetch(`${location.origin}/api/same`);
    await fetch('https://api.example.com/v1');
    const unsampledXhr = new XMLHttpRequest();
    unsampledXhr.open('GET', `${location.origin}/api/xhr-off`);
    unsampledXhr.send();
    expect(faro.api.getSession()?.attributes?.isSampled).toBe('false');
    expect(requests.map((request) => request.traceparent)).toEqual([null, null]);
    expect(seen).toEqual([]);
  });
});
