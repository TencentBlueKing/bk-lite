import { expect, it } from 'vitest';
import { renderChatMarkdown, sanitizeChatHtml } from '../src/Markdown';

function fragment(html: string) {
  const template = document.createElement('template');
  template.innerHTML = html;
  return template.content;
}

it('keeps formatted history and attachment links while treating ordinary HTML as text', () => {
  const history = '**结果**\n\n'.repeat(200);
  const message = history + '[附件](/files/report.pdf)\n\n<img src="x" onerror="alert(1)">';
  const content = fragment(renderChatMarkdown(message));
  expect(content.querySelectorAll('strong')).toHaveLength(200);
  expect(content.querySelector('a')?.getAttribute('href')).toBe('/files/report.pdf');
  expect(content.querySelector('img')).toBeNull();
  expect(content.textContent).toContain('<img');
});

it('filters legacy HTML throughout streaming and after attachment links are inserted', () => {
  const start = '<span class="hint" onclick="alert(1)">提示</span>\n\n';
  const end = '<img src="/preview" onerror="alert(1)"><script>alert(1)</script>';
  for (const part of [start, start + end.slice(0, 25), start + end]) {
    const html = renderChatMarkdown(part, true);
    const content = fragment(sanitizeChatHtml(html +
      '<a href="/files/report.pdf">附件</a><a href="javascript:alert(1)">无效链接</a>'));
    expect(content.querySelector('.hint')?.textContent).toBe('提示');
    expect(content.querySelector('script, [onclick], [onerror]')).toBeNull();
    expect(Array.from(content.querySelectorAll('a[href]'), a => a.getAttribute('href')))
      .toEqual(['/files/report.pdf']);
  }
});
