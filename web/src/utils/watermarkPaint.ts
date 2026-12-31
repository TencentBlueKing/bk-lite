import type { SemanticColorTokens } from '@/theme/contract';

export function watermarkFontColor(
  tokens: Pick<SemanticColorTokens, 'watermark'>,
): string {
  return tokens.watermark;
}
