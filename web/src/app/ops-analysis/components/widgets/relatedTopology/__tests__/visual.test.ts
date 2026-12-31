import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

import {
  RELATED_TOPOLOGY_CANVAS_STYLE,
  RELATED_TOPOLOGY_DEFAULT_CHROME,
  RELATED_TOPOLOGY_EDGE_MARKER,
  RELATED_TOPOLOGY_SCREEN_CANVAS_STYLE,
  RELATED_TOPOLOGY_SCREEN_DARK_CHROME,
  RELATED_TOPOLOGY_VISUAL,
  relatedTopologyCanvasStyle,
  relatedTopologyEdgeMarker,
  relatedTopologyGraphChrome,
} from '../visual';

describe('related topology canvas chrome', () => {
  it('keeps the dashboard canvas on the default surface', () => {
    expect(relatedTopologyCanvasStyle(false)).toBe(RELATED_TOPOLOGY_CANVAS_STYLE);
    expect(RELATED_TOPOLOGY_CANVAS_STYLE.background).toBe('var(--color-bg-1)');
    expect(RELATED_TOPOLOGY_CANVAS_STYLE.border).toContain('var(--color-border-1)');
    expect(RELATED_TOPOLOGY_CANVAS_STYLE.background).not.toContain(
      '--screen-widget-bg',
    );
  });

  it('uses screen widget tokens on the screen surface', () => {
    expect(relatedTopologyCanvasStyle(true)).toBe(
      RELATED_TOPOLOGY_SCREEN_CANVAS_STYLE,
    );
    expect(RELATED_TOPOLOGY_SCREEN_CANVAS_STYLE.background).toContain(
      '--screen-widget-bg',
    );
    expect(RELATED_TOPOLOGY_SCREEN_CANVAS_STYLE.border).toContain(
      '--screen-widget-border',
    );
    expect(RELATED_TOPOLOGY_SCREEN_CANVAS_STYLE.boxShadow).toContain(
      '--screen-widget-shadow',
    );
  });
});

describe('related topology graph chrome', () => {
  it('keeps dashboard cards, edges, and labels on the default surface', () => {
    expect(relatedTopologyGraphChrome()).toBe(RELATED_TOPOLOGY_DEFAULT_CHROME);
    expect(relatedTopologyGraphChrome('default')).toBe(
      RELATED_TOPOLOGY_DEFAULT_CHROME,
    );
    expect(relatedTopologyGraphChrome('screen-light')).toBe(
      RELATED_TOPOLOGY_DEFAULT_CHROME,
    );
    expect(RELATED_TOPOLOGY_DEFAULT_CHROME.cardDefaultBody.fill).toBe(
      'var(--color-bg-1)',
    );
    expect(RELATED_TOPOLOGY_DEFAULT_CHROME.labelFill).toBe('var(--color-text-1)');
    expect(RELATED_TOPOLOGY_DEFAULT_CHROME.edgeLabelFill).toBe('var(--color-text-2)');
    expect(RELATED_TOPOLOGY_DEFAULT_CHROME.edgeLabelRectFill).toBe('var(--color-bg-1)');
    expect(RELATED_TOPOLOGY_DEFAULT_CHROME.edgeStroke).toBe('var(--color-border-3)');
    expect(RELATED_TOPOLOGY_DEFAULT_CHROME.edgeStroke).not.toBe('var(--color-border-2)');
    expect(RELATED_TOPOLOGY_DEFAULT_CHROME.cardDefaultBody.fill).not.toBe(
      RELATED_TOPOLOGY_VISUAL.card.defaultBody.fill,
    );
  });

  it('uses the dark status-topology palette on the screen-dark surface', () => {
    expect(relatedTopologyGraphChrome('screen-dark')).toBe(
      RELATED_TOPOLOGY_SCREEN_DARK_CHROME,
    );
    expect(RELATED_TOPOLOGY_SCREEN_DARK_CHROME.cardDefaultBody.fill).not.toBe(
      RELATED_TOPOLOGY_DEFAULT_CHROME.cardDefaultBody.fill,
    );
    expect(RELATED_TOPOLOGY_SCREEN_DARK_CHROME.labelFill).toBe('#eef4fc');
    expect(RELATED_TOPOLOGY_SCREEN_DARK_CHROME.subFill).toBe(
      'rgba(211, 225, 241, 0.82)',
    );
    expect(RELATED_TOPOLOGY_SCREEN_DARK_CHROME.edgeStroke).toBe(
      'rgba(168, 196, 228, 0.78)',
    );
    expect(RELATED_TOPOLOGY_SCREEN_DARK_CHROME.edgeStroke).not.toBe(
      RELATED_TOPOLOGY_DEFAULT_CHROME.edgeStroke,
    );
    expect(RELATED_TOPOLOGY_SCREEN_DARK_CHROME.edgeLabelFill).toBe(
      'rgba(211, 225, 241, 0.92)',
    );
    expect(RELATED_TOPOLOGY_SCREEN_DARK_CHROME.cardActiveBody.stroke).toBe(
      '#73A7FF',
    );
    expect(RELATED_TOPOLOGY_SCREEN_DARK_CHROME.edgeLabelRectFill).not.toBe(
      '#fcfeff',
    );
  });

  it('draws a readable arrowhead in the same stroke as the edge', () => {
    expect(RELATED_TOPOLOGY_EDGE_MARKER.name).toBe('block');
    expect(RELATED_TOPOLOGY_EDGE_MARKER.width).toBeGreaterThanOrEqual(10);
    expect(RELATED_TOPOLOGY_EDGE_MARKER.height).toBeGreaterThanOrEqual(8);
    expect(relatedTopologyEdgeMarker(RELATED_TOPOLOGY_DEFAULT_CHROME.edgeStroke)).toEqual({
      name: 'block',
      width: 10,
      height: 8,
      fill: 'var(--color-border-3)',
      stroke: 'var(--color-border-3)',
    });
    expect(
      relatedTopologyEdgeMarker(RELATED_TOPOLOGY_SCREEN_DARK_CHROME.edgeStroke),
    ).toEqual({
      name: 'block',
      width: 10,
      height: 8,
      fill: 'rgba(168, 196, 228, 0.78)',
      stroke: 'rgba(168, 196, 228, 0.78)',
    });

    const graphViewSource = readFileSync(
      resolve(dirname(fileURLToPath(import.meta.url)), '../graphView.tsx'),
      'utf8',
    );
    expect(graphViewSource).toContain('relatedTopologyEdgeMarker(chrome.edgeStroke)');
    expect(graphViewSource).toContain('zIndex: RELATED_TOPOLOGY_EDGE_Z_INDEX');
    expect(graphViewSource).not.toContain("name: 'classic'");
    expect(graphViewSource).not.toContain('size: 6');
  });
});
