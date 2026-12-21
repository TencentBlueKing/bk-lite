import { describe, expect, it } from 'vitest';
import {
  formatAutoAssociationPairLabel,
  hasAutoAssociationPairableFields,
  hydrateAutoAssociationFormFields,
  normalizeAutoRelationTagKey,
  pairAutoAssociationFields,
  toAssociationMatchPairs,
} from '../autoAssociationTagMatch';

describe('normalizeAutoRelationTagKey', () => {
  it('strips and replaces ksm-illegal characters', () => {
    expect(normalizeAutoRelationTagKey(' app.kubernetes.io/name ')).toBe('app_kubernetes_io_name');
  });
});

describe('formatAutoAssociationPairLabel', () => {
  it('shows tag key on the tag side', () => {
    expect(
      formatAutoAssociationPairLabel(
        { src_field_id: 'inst_name', dst_field_id: 'tag', dst_tag_key: 'app_kubernetes_io_name' },
        'src',
      ),
    ).toBe('inst_name = tag[app_kubernetes_io_name]');
  });

  it('keeps the tag key on the dest field when currentSide is dst', () => {
    expect(
      formatAutoAssociationPairLabel(
        { src_field_id: 'inst_name', dst_field_id: 'tag', dst_tag_key: 'app_kubernetes_io_name' },
        'dst',
      ),
    ).toBe('tag[app_kubernetes_io_name] = inst_name');
  });
});

describe('pairAutoAssociationFields', () => {
  it('pairs leftover str sources with tag dests in selection order', () => {
    const result = pairAutoAssociationFields({
      sourceFieldIds: ['inst_name', 'env'],
      targetFieldIds: ['name', 'tag'],
      sourceTypeMap: new Map([
        ['inst_name', 'str'],
        ['env', 'str'],
      ]),
      targetTypeMap: new Map([
        ['name', 'str'],
        ['tag', 'tag'],
      ]),
      currentSide: 'src',
    });

    expect(result.hasTypeCountMismatch).toBe(false);
    expect(result.pairs).toEqual([
      { src_field_id: 'inst_name', dst_field_id: 'name' },
      { src_field_id: 'env', dst_field_id: 'tag' },
    ]);
  });

  it('pairs dest-side tag left with leftover str right', () => {
    const result = pairAutoAssociationFields({
      sourceFieldIds: ['tag', 'name'],
      targetFieldIds: ['inst_name', 'env'],
      sourceTypeMap: new Map([
        ['tag', 'tag'],
        ['name', 'str'],
      ]),
      targetTypeMap: new Map([
        ['inst_name', 'str'],
        ['env', 'str'],
      ]),
      currentSide: 'dst',
    });

    expect(result.hasTypeCountMismatch).toBe(false);
    expect(result.pairs).toEqual([
      { src_field_id: 'tag', dst_field_id: 'env' },
      { src_field_id: 'name', dst_field_id: 'inst_name' },
    ]);
  });

  it('pairs a single str source with a tag dest', () => {
    const result = pairAutoAssociationFields({
      sourceFieldIds: ['inst_name'],
      targetFieldIds: ['tag'],
      sourceTypeMap: new Map([['inst_name', 'str']]),
      targetTypeMap: new Map([['tag', 'tag']]),
      currentSide: 'src',
    });

    expect(result.hasTypeCountMismatch).toBe(false);
    expect(result.pairs).toEqual([{ src_field_id: 'inst_name', dst_field_id: 'tag' }]);
  });

  it('still pairs matching non-tag types by selection order', () => {
    const result = pairAutoAssociationFields({
      sourceFieldIds: ['cpu', 'mem'],
      targetFieldIds: ['cpu_num', 'mem_size'],
      sourceTypeMap: new Map([
        ['cpu', 'int'],
        ['mem', 'int'],
      ]),
      targetTypeMap: new Map([
        ['cpu_num', 'int'],
        ['mem_size', 'int'],
      ]),
      currentSide: 'src',
    });

    expect(result.hasTypeCountMismatch).toBe(false);
    expect(result.pairs).toEqual([
      { src_field_id: 'cpu', dst_field_id: 'cpu_num' },
      { src_field_id: 'mem', dst_field_id: 'mem_size' },
    ]);
  });

  it('fans leftover str sources onto a single leftover tag dest', () => {
    const result = pairAutoAssociationFields({
      sourceFieldIds: ['inst_name', 'env'],
      targetFieldIds: ['tag'],
      sourceTypeMap: new Map([
        ['inst_name', 'str'],
        ['env', 'str'],
      ]),
      targetTypeMap: new Map([['tag', 'tag']]),
      currentSide: 'src',
    });

    expect(result.hasTypeCountMismatch).toBe(false);
    expect(result.pairs).toEqual([
      { src_field_id: 'inst_name', dst_field_id: 'tag' },
      { src_field_id: 'env', dst_field_id: 'tag' },
    ]);
  });

  it('pairs same-type str first then fans leftover strs onto one tag dest', () => {
    const result = pairAutoAssociationFields({
      sourceFieldIds: ['inst_name', 'env', 'cluster_attr'],
      targetFieldIds: ['tag', 'namespace'],
      sourceTypeMap: new Map([
        ['inst_name', 'str'],
        ['env', 'str'],
        ['cluster_attr', 'str'],
      ]),
      targetTypeMap: new Map([
        ['tag', 'tag'],
        ['namespace', 'str'],
      ]),
      currentSide: 'src',
    });

    expect(result.hasTypeCountMismatch).toBe(false);
    expect(result.pairs).toEqual([
      { src_field_id: 'inst_name', dst_field_id: 'namespace' },
      { src_field_id: 'env', dst_field_id: 'tag' },
      { src_field_id: 'cluster_attr', dst_field_id: 'tag' },
    ]);
  });

  it('reports mismatch when a leftover tag dest has no leftover str source', () => {
    const result = pairAutoAssociationFields({
      sourceFieldIds: ['inst_name'],
      targetFieldIds: ['name', 'tag'],
      sourceTypeMap: new Map([['inst_name', 'str']]),
      targetTypeMap: new Map([
        ['name', 'str'],
        ['tag', 'tag'],
      ]),
      currentSide: 'src',
    });

    expect(result.hasTypeCountMismatch).toBe(true);
    expect(result.pairs).toEqual([]);
  });
});

describe('toAssociationMatchPairs', () => {
  it('swaps form fields to association src/dst when currentSide is dst', () => {
    expect(
      toAssociationMatchPairs(
        [{ src_field_id: 'tag', dst_field_id: 'inst_name' }],
        'dst',
      ),
    ).toEqual([{ src_field_id: 'inst_name', dst_field_id: 'tag' }]);
  });

  it('fans dest-side leftover strs onto one tag into two association pairs', () => {
    const result = pairAutoAssociationFields({
      sourceFieldIds: ['tag'],
      targetFieldIds: ['inst_name', 'env'],
      sourceTypeMap: new Map([['tag', 'tag']]),
      targetTypeMap: new Map([
        ['inst_name', 'str'],
        ['env', 'str'],
      ]),
      currentSide: 'dst',
    });

    expect(result.hasTypeCountMismatch).toBe(false);
    expect(toAssociationMatchPairs(result.pairs, 'dst')).toEqual([
      { src_field_id: 'inst_name', dst_field_id: 'tag' },
      { src_field_id: 'env', dst_field_id: 'tag' },
    ]);
  });

  it('does not duplicate dest-side fan-out when sourceFieldIds repeats the tag id', () => {
    const result = pairAutoAssociationFields({
      sourceFieldIds: ['tag', 'tag'],
      targetFieldIds: ['inst_name', 'env'],
      sourceTypeMap: new Map([['tag', 'tag']]),
      targetTypeMap: new Map([
        ['inst_name', 'str'],
        ['env', 'str'],
      ]),
      currentSide: 'dst',
    });

    expect(result.hasTypeCountMismatch).toBe(false);
    expect(toAssociationMatchPairs(result.pairs, 'dst')).toEqual([
      { src_field_id: 'inst_name', dst_field_id: 'tag' },
      { src_field_id: 'env', dst_field_id: 'tag' },
    ]);
  });
});

describe('hydrateAutoAssociationFormFields', () => {
  it('keeps mixed tag and str pairs when editing from dest side', () => {
    const fields = hydrateAutoAssociationFormFields(
      [
        { src_field_id: 'inst_name', dst_field_id: 'tag', dst_tag_key: 'app' },
        { src_field_id: 'cluster', dst_field_id: 'namespace' },
      ],
      'dst',
    );
    const result = pairAutoAssociationFields({
      sourceFieldIds: fields.sourceFieldIds,
      targetFieldIds: fields.targetFieldIds,
      sourceTypeMap: new Map([
        ['tag', 'tag'],
        ['namespace', 'str'],
      ]),
      targetTypeMap: new Map([
        ['inst_name', 'str'],
        ['cluster', 'str'],
      ]),
      currentSide: 'dst',
    });

    expect(result.hasTypeCountMismatch).toBe(false);
    expect(toAssociationMatchPairs(result.pairs, 'dst')).toEqual([
      { src_field_id: 'cluster', dst_field_id: 'namespace' },
      { src_field_id: 'inst_name', dst_field_id: 'tag' },
    ]);
  });

  it('keeps mixed tag and str pairs when editing from src side', () => {
    const fields = hydrateAutoAssociationFormFields(
      [
        { src_field_id: 'inst_name', dst_field_id: 'tag', dst_tag_key: 'app' },
        { src_field_id: 'cluster', dst_field_id: 'namespace' },
      ],
      'src',
    );
    const result = pairAutoAssociationFields({
      sourceFieldIds: fields.sourceFieldIds,
      targetFieldIds: fields.targetFieldIds,
      sourceTypeMap: new Map([
        ['inst_name', 'str'],
        ['cluster', 'str'],
      ]),
      targetTypeMap: new Map([
        ['tag', 'tag'],
        ['namespace', 'str'],
      ]),
      currentSide: 'src',
    });

    expect(result.hasTypeCountMismatch).toBe(false);
    expect(result.pairs).toEqual([
      { src_field_id: 'cluster', dst_field_id: 'namespace' },
      { src_field_id: 'inst_name', dst_field_id: 'tag' },
    ]);
  });

  it('still fans dest-side leftover strs onto one tag', () => {
    const fields = hydrateAutoAssociationFormFields(
      [
        { src_field_id: 'inst_name', dst_field_id: 'tag', dst_tag_key: 'app' },
        { src_field_id: 'env', dst_field_id: 'tag', dst_tag_key: 'env' },
      ],
      'dst',
    );
    const result = pairAutoAssociationFields({
      sourceFieldIds: fields.sourceFieldIds,
      targetFieldIds: fields.targetFieldIds,
      sourceTypeMap: new Map([['tag', 'tag']]),
      targetTypeMap: new Map([
        ['inst_name', 'str'],
        ['env', 'str'],
      ]),
      currentSide: 'dst',
    });

    expect(toAssociationMatchPairs(result.pairs, 'dst')).toEqual([
      { src_field_id: 'inst_name', dst_field_id: 'tag' },
      { src_field_id: 'env', dst_field_id: 'tag' },
    ]);
  });
});

describe('hasAutoAssociationPairableFields', () => {
  it('allows str sources to pair with dest tag fields', () => {
    expect(
      hasAutoAssociationPairableFields(
        [{ attr_type: 'str' }],
        [{ attr_type: 'tag' }],
        'src',
      ),
    ).toBe(true);
  });

  it('allows dest-side tag fields to pair with related str fields', () => {
    expect(
      hasAutoAssociationPairableFields(
        [{ attr_type: 'tag' }],
        [{ attr_type: 'str' }],
        'dst',
      ),
    ).toBe(true);
  });

  it('rejects tag as an association source', () => {
    expect(
      hasAutoAssociationPairableFields(
        [{ attr_type: 'tag' }],
        [{ attr_type: 'str' }],
        'src',
      ),
    ).toBe(false);
  });
});
