export function parseJsonArray(value: string): unknown[] | null {
  try {
    const parsed = JSON.parse(value);
    return Array.isArray(parsed) ? parsed : null;
  } catch {
    return null;
  }
}

export const isJsonArray = (input: string): boolean =>
  typeof input === 'string' && parseJsonArray(input) !== null;
