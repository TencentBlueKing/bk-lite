/** 历史 AG-UI 记录可能是 JSON、Python 字面量或连续对象。调用方决定解析和回退顺序。 */
function scanHistory(raw: string, visit: (index: number, quoted: boolean) => void): void {
  let quote = '';
  for (let i = 0; i < raw.length; i++) {
    const ch = raw[i];
    if (ch === '\\') {
      i++;
    } else if (quote && ch === quote) {
      quote = '';
    } else if (!quote && (ch === '"' || ch === "'")) {
      quote = ch;
    } else {
      visit(i, !!quote);
    }
  }
}

export function escapeNewlinesInStrings(raw: string): string {
  let result = '';
  let start = 0;
  scanHistory(raw, (i, quoted) => {
    if (quoted && (raw[i] === '\n' || raw[i] === '\r')) {
      result += raw.slice(start, i) + (raw[i] === '\n' ? '\\n' : '\\r');
      start = i + 1;
    }
  });
  return result + raw.slice(start);
}

export function normalizePythonJson(raw: string): string {
  const text = escapeNewlinesInStrings(raw);
  let quote = '';
  let result = '';
  for (let i = 0; i < text.length; i++) {
    const ch = text[i];
    if (quote) {
      if (ch === '\\') {
        result += text.slice(i, i + 2);
        i++;
      } else if (ch === quote) {
        quote = '';
        result += '"';
      } else {
        result += ch === '"' ? '\\"' : ch;
      }
    } else if (ch === '"' || ch === "'") {
      quote = ch;
      result += '"';
    } else if (/[A-Za-z_]/.test(ch)) {
      const start = i;
      while (i + 1 < text.length && /[A-Za-z_]/.test(text[i + 1])) i++;
      const token = text.slice(start, i + 1);
      if (token === 'None') result += 'null';
      else if (token === 'True') result += 'true';
      else if (token === 'False') result += 'false';
      else result += token;
    } else {
      result += ch;
    }
  }
  return result;
}

export function splitTopLevelObjects(raw: string): string[] {
  const objects: string[] = [];
  let depth = 0;
  let start = -1;
  scanHistory(raw, (i, quoted) => {
    if (quoted) return;
    if (raw[i] === '{') {
      if (depth === 0) start = i;
      depth++;
    } else if (raw[i] === '}') {
      depth--;
      if (depth === 0 && start >= 0) {
        objects.push(raw.slice(start, i + 1));
        start = -1;
      }
    }
  });
  return objects;
}

export function removeTrailingCommas(raw: string): string {
  let result = '';
  let start = 0;
  scanHistory(raw, (i, quoted) => {
    if (quoted || raw[i] !== ',') return;
    let j = i + 1;
    while (j < raw.length && /\s/.test(raw[j])) j++;
    if (raw[j] === ']' || raw[j] === '}') {
      result += raw.slice(start, i);
      start = i + 1;
    }
  });
  return result + raw.slice(start);
}
