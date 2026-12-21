import type { SemanticColorTokens } from '@/theme/contract';

export function watermarkFontColor(tokens: Pick<SemanticColorTokens, 'textDisabled'>): string {
  return tokens.textDisabled;
}
