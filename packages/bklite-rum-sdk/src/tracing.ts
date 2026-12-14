import type { Context, Span, TextMapGetter, TextMapPropagator, TextMapSetter } from '@opentelemetry/api';
import { W3CTraceContextPropagator } from '@opentelemetry/core';
import { faro } from '@grafana/faro-web-sdk';
import { TracingInstrumentation } from '@grafana/faro-web-tracing';

/** Span attribute marking whether this request actually carried `traceparent`. */
export const TRACE_PROPAGATED_ATTRIBUTE = 'bklite.trace.propagated';

const SAMPLED_FLAG = 0x1;

export interface CoreRumTracingOptions {
  propagateTraceHeaderCorsUrls?: string[];
}

type AttributedSpan = Span & { attributes?: Record<string, unknown> };

/**
 * Anchors an absolute http(s) origin so `https://api.example.com.evil.test`
 * cannot match. Default ports may be written explicitly (`:443` / `:80`).
 * Query and fragment are part of the origin's URL, not a path prefix.
 */
export function originToTraceHeaderPattern(origin: string): RegExp {
  const url = new URL(origin);
  if (url.protocol !== 'https:' && url.protocol !== 'http:') {
    throw new TypeError(`trace header origin must be http(s): ${origin}`);
  }
  const escaped = escapeRegExp(url.origin);
  const defaultPort = url.protocol === 'https:' ? '443' : '80';
  const optionalPort = url.port ? '' : `(?::${defaultPort})?`;
  return new RegExp(`^${escaped}${optionalPort}([/?#]|$)`);
}

class SampledTracePropagator implements TextMapPropagator {
  private readonly upstream = new W3CTraceContextPropagator();

  constructor(private readonly corsUrls: readonly RegExp[]) {}

  inject(context: Context, carrier: unknown, setter: TextMapSetter): void {
    const span = faro.api.getOTEL()?.trace.getSpan(context) as AttributedSpan | undefined;
    const flags = span?.spanContext().traceFlags ?? 0;
    if (!span || (flags & SAMPLED_FLAG) !== SAMPLED_FLAG) return;
    // Fetch/XHR still call inject() for a discarded carrier when the URL is
    // outside the propagation list. Only a sampled, in-policy URL keeps the header.
    if (!shouldSendHeader(spanUrl(span), this.corsUrls)) return;
    this.upstream.inject(context, carrier, setter);
    if (readTraceParent(carrier)) span.setAttribute(TRACE_PROPAGATED_ATTRIBUTE, '1');
  }

  extract(context: Context, carrier: unknown, getter: TextMapGetter): Context {
    return this.upstream.extract(context, carrier, getter);
  }

  fields(): string[] {
    return this.upstream.fields();
  }
}

function markAbsent(span: Span): void {
  const attributed = span as AttributedSpan;
  const current = attributed.attributes?.[TRACE_PROPAGATED_ATTRIBUTE];
  if (current == null || current === '') span.setAttribute(TRACE_PROPAGATED_ATTRIBUTE, '0');
}

export function createCoreRumTracing(options: CoreRumTracingOptions = {}): TracingInstrumentation {
  const corsUrls = (options.propagateTraceHeaderCorsUrls ?? []).map(originToTraceHeaderPattern);
  return new TracingInstrumentation({
    propagator: new SampledTracePropagator(corsUrls),
    instrumentationOptions: {
      propagateTraceHeaderCorsUrls: corsUrls,
      fetchInstrumentationOptions: {
        applyCustomAttributesOnSpan: (span) => markAbsent(span),
      },
      xhrInstrumentationOptions: {
        applyCustomAttributesOnSpan: (span) => markAbsent(span),
      },
    },
  });
}

function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

function spanUrl(span: AttributedSpan): string {
  const value = span.attributes?.['http.url'] ?? span.attributes?.['url.full'];
  return typeof value === 'string' ? value : '';
}

function shouldSendHeader(url: string, corsUrls: readonly RegExp[]): boolean {
  if (!url || typeof location === 'undefined') return false;
  let parsed: URL;
  try {
    parsed = new URL(url, location.href);
  } catch {
    return false;
  }
  if (parsed.origin === location.origin) return true;
  return corsUrls.some((pattern) => pattern.test(parsed.href));
}

function readTraceParent(carrier: unknown): string | undefined {
  if (!carrier || typeof carrier !== 'object') return undefined;
  if (typeof (carrier as Headers).get === 'function') {
    return (carrier as Headers).get('traceparent') ?? undefined;
  }
  const value = (carrier as Record<string, unknown>).traceparent;
  return typeof value === 'string' ? value : undefined;
}
