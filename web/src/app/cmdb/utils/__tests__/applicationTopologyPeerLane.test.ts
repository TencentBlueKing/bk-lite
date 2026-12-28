import { describe, expect, it } from 'vitest';
import {
  countSameRowPeerLanes,
  peerLaneExtra,
  peerLaneIndexByPair,
  peerLanePoints,
} from '@/components/network-topology/applicationTopologyPeerLane';

describe('application topology peer lane', () => {
  it('counts one lane per same-row pair and ignores cross-row links', () => {
    expect(countSameRowPeerLanes(
      ['kafka', 'mon', 'mongo', 'redis'],
      3,
      [
        { source: 'kafka', target: 'mon' },
        { source: 'mon', target: 'kafka' },
        { source: 'kafka', target: 'mongo' },
        { source: 'mongo', target: 'redis' },
      ],
    )).toEqual([2, 0]);
    expect(peerLaneExtra(0)).toBe(0);
    expect(peerLaneExtra(2)).toBeGreaterThan(peerLaneExtra(1));
  });

  it('drops from the card bottom and stacks lanes', () => {
    const first = peerLanePoints({
      sourceCenter: { x: 10, y: 40 },
      targetCenter: { x: 80, y: 40 },
      nodeHeight: 20,
      laneIndex: 0,
    });
    const second = peerLanePoints({
      sourceCenter: { x: 10, y: 40 },
      targetCenter: { x: 140, y: 40 },
      nodeHeight: 20,
      laneIndex: 1,
    });
    expect(first.map((point) => point.y)).toEqual([50, first[1].y, first[1].y, 50]);
    expect(first[0].x).toBe(10);
    expect(first[2].x).toBe(80);
    expect(second[1].y).toBeGreaterThan(first[1].y);
    expect(peerLaneIndexByPair([
      { id: 'far', y: 40, leftX: 10, rightX: 140 },
      { id: 'near', y: 40, leftX: 10, rightX: 80 },
    ]).get('near')).toBe(0);
  });
});
