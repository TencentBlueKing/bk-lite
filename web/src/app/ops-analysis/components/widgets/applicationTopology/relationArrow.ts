const ARROW_LENGTH = 6;
const ARROW_HEIGHT = 6;
/** Tip is x=6. Anchor one unit inside it so the stroke ends inside the head. */
const TIP_X = 6;

export interface RelationArrowMarker {
  markerWidth: number;
  markerHeight: number;
  refX: number;
  refY: number;
  orient: 'auto' | 'auto-start-reverse';
  markerUnits: 'strokeWidth';
}

export function relationArrowMarker(direction: 'start' | 'end'): RelationArrowMarker {
  return {
    markerWidth: ARROW_LENGTH,
    markerHeight: ARROW_HEIGHT,
    refX: TIP_X - 1,
    refY: ARROW_HEIGHT / 2,
    orient: direction === 'start' ? 'auto-start-reverse' : 'auto',
    markerUnits: 'strokeWidth',
  };
}
