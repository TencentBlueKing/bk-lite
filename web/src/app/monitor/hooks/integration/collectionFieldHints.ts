export interface CollectionFieldHintParts {
  guideShort?: string | null;
  tooltip?: string | null;
  description?: string | null;
}

export interface CollectionFieldHintCopy {
  intervalIntro: string;
  intervalSupplement: string;
  timeoutSupplement: string;
  nodeHint: string;
}

export interface ResolvedCollectionFieldHint {
  guideTip: string;
  inlineDescription: string;
}

const asText = (value?: string | null) => String(value ?? '').trim();

/** 已有说明后面接一句新说明。中文句号不加空格，英文句号后加空格。 */
export const appendSentence = (base: string, addition: string) => {
  const left = asText(base);
  const right = asText(addition);
  if (!right) return left;
  if (!left) return right;
  if (left.includes(right)) return left;
  if (/[。！？]$/.test(left)) return `${left}${right}`;
  if (/[.!?]$/.test(left)) return `${left} ${right}`;
  if (/[\u4e00-\u9fff]/.test(right)) return `${left}。${right}`;
  return `${left}. ${right}`;
};

export const collectionHintText = (hint: ResolvedCollectionFieldHint) =>
  [hint.guideTip, hint.inlineDescription].map(asText).filter(Boolean).join('\n');

/**
 * 采集间隔、超时、节点列的提示只在公共渲染处补强。
 * 插件自己的 guide_short / tooltip / description 原样保留，再接上统一补充句。
 * 完全没有说明时，采集间隔才使用「单位为秒」的默认引言。
 */
export const resolveCollectionFieldHint = (
  name: string,
  parts: CollectionFieldHintParts,
  copy: CollectionFieldHintCopy
): ResolvedCollectionFieldHint => {
  const guideShort = asText(parts.guideShort);
  const tooltipText = asText(parts.tooltip);
  const description = asText(parts.description);
  const rawGuide = guideShort || tooltipText || description;
  const inlineSeparate = description && description !== rawGuide ? description : '';

  if (name === 'interval') {
    if (!rawGuide && !inlineSeparate) {
      return {
        guideTip: appendSentence(copy.intervalIntro, copy.intervalSupplement),
        inlineDescription: ''
      };
    }
    if (inlineSeparate) {
      return {
        guideTip: rawGuide,
        inlineDescription: appendSentence(inlineSeparate, copy.intervalSupplement)
      };
    }
    return {
      guideTip: appendSentence(rawGuide, copy.intervalSupplement),
      inlineDescription: ''
    };
  }

  if (name === 'timeout') {
    if (!rawGuide && !inlineSeparate) {
      return {
        guideTip: asText(copy.timeoutSupplement),
        inlineDescription: ''
      };
    }
    if (inlineSeparate) {
      return {
        guideTip: rawGuide,
        inlineDescription: appendSentence(inlineSeparate, copy.timeoutSupplement)
      };
    }
    return {
      guideTip: appendSentence(rawGuide, copy.timeoutSupplement),
      inlineDescription: ''
    };
  }

  if (name === 'node_ids') {
    return {
      guideTip: rawGuide ? appendSentence(rawGuide, copy.nodeHint) : asText(copy.nodeHint),
      inlineDescription: inlineSeparate
    };
  }

  return {
    guideTip: rawGuide,
    inlineDescription: inlineSeparate
  };
};
