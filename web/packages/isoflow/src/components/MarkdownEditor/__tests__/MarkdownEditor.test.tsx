import React, { useState } from 'react';
import { act, cleanup, render } from '@testing-library/react';
import Quill from 'quill';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { MarkdownEditor } from '../MarkdownEditor';

function editorRoot() {
  const root = document.querySelector('.ql-editor');
  if (!(root instanceof HTMLElement)) {
    throw new Error('Quill editor was not mounted');
  }
  return root;
}

function quill() {
  const container = editorRoot().parentElement;
  const found = container ? Quill.find(container) : null;
  if (found == null || typeof found !== 'object' || !('getText' in found)) {
    throw new Error('Quill instance was not attached');
  }
  return found as Quill;
}

function ControlledEditor({ initial = '' }: { initial?: string }) {
  const [value, setValue] = useState(initial);
  return <MarkdownEditor value={value} onChange={setValue} />;
}

function clipboardEvent(type: 'copy' | 'cut' | 'paste', data = new Map<string, string>()) {
  const event = new Event(type, { bubbles: true, cancelable: true });
  Object.defineProperty(event, 'clipboardData', {
    value: {
      getData: (key: string) => data.get(key) ?? '',
      setData: (key: string, value: string) => data.set(key, value),
    },
  });
  act(() => { editorRoot().dispatchEvent(event); });
  return data;
}

const description = '<p><strong>节点</strong><em>状态</em><u>说明</u></p>' +
  '<ul><li><a href="https://example.org/">详情</a></li></ul>' +
  '<ol><li>步骤</li></ol>';
const embeds = '<img src="https://example.org/image.png"><iframe src="https://example.org/"></iframe>';

describe('MarkdownEditor', () => {
  afterEach(() => {
    cleanup();
  });

  it('keeps the caret text node when a keystroke is echoed back as the value', () => {
    let textNode: ChildNode | null = null;
    function Harness() {
      const [value, setValue] = useState('');
      return (
        <MarkdownEditor
          value={value}
          onChange={(next) => {
            textNode = editorRoot().querySelector('p')?.firstChild ?? null;
            setValue(next);
          }}
        />
      );
    }

    render(<Harness />);
    act(() => {
      quill().insertText(0, '1', 'user');
    });

    expect(textNode).not.toBeNull();
    expect(editorRoot().querySelector('p')?.firstChild).toBe(textNode);
    expect(quill().getText()).toBe('1\n');
  });

  it('inserts each character after the previous one', () => {
    render(<ControlledEditor />);
    const editor = quill();

    act(() => {
      editor.focus();
      editor.setSelection(0, 0, 'silent');
    });

    for (const char of '12345') {
      act(() => {
        const index = editor.getSelection()?.index ?? 0;
        editor.insertText(index, char, 'user');
        editor.setSelection(index + 1, 0, 'silent');
      });
    }

    expect(editor.getText()).toBe('12345\n');
  });

  it('replaces the document when the value changes from outside', () => {
    const view = render(<MarkdownEditor value="<p>before</p>" onChange={() => {}} />);

    expect(quill().getText()).toBe('before\n');

    view.rerender(<MarkdownEditor value="<p>after</p>" onChange={() => {}} />);

    expect(quill().getText()).toBe('after\n');
  });

  it('filters historical embeds without rewriting the node on load, then saves and reopens supported formats', () => {
    const save = vi.fn();
    const view = render(<MarkdownEditor value={description + embeds} onChange={save} formatWarning="请先备份" />);
    expect(save).not.toHaveBeenCalled();
    expect(view.getByRole('alert').textContent).toBe('请先备份');
    expect(editorRoot().querySelector('img, iframe')).toBeNull();
    quill().setSelection(0, quill().getLength() - 1, 'silent');
    expect(clipboardEvent('copy').get('text/html')).not.toMatch(/<img|<iframe/);
    act(() => { quill().insertText(0, '新', 'user'); });
    const saved = save.mock.lastCall![0];
    expect(saved).not.toMatch(/<img|<iframe/);
    view.unmount();
    render(<MarkdownEditor value={saved} readOnly onChange={save} />);
    expect(quill().getText()).toContain('新节点');
    expect(editorRoot().querySelector('li[data-list="bullet"] a')?.textContent).toBe('详情');
    expect(editorRoot().querySelector('li[data-list="ordered"]')?.textContent).toBe('步骤');
  });

  it('keeps link text but strips an unsupported URL from read-only clipboard output', () => {
    render(<MarkdownEditor value={description} readOnly onChange={() => {}} />);
    const editor = quill();
    editor.setSelection(0, editor.getLength() - 1, 'silent');
    // 模拟导出时 DOM 中出现工具栏不允许的协议，验证最终剪贴板边界。
    editorRoot().querySelector('a')!.setAttribute('href', 'custom-protocol:private');
    const data = clipboardEvent('copy');
    expect(data.get('text/plain')).toContain('详情');
    expect(data.get('text/html')).toContain('详情');
    expect(data.get('text/html')).not.toContain('custom-protocol');
  });

  it.each(['copy', 'cut'] as const)('keeps plain text and supported HTML on %s and paste into another editor', (type) => {
    const view = render(<ControlledEditor initial={description} />);
    const editor = quill();
    editor.setSelection(0, editor.getLength() - 1, 'silent');
    editorRoot().querySelector('a')!.setAttribute('title', 'private metadata');
    const data = clipboardEvent(type);
    expect(data.get('text/plain')).toBe('节点状态说明\n详情\n步骤');
    const html = data.get('text/html')!;
    expect(html).not.toContain('private metadata');
    expect(editor.getText().trim()).toBe(type === 'cut' ? '' : data.get('text/plain'));
    view.unmount();

    render(<ControlledEditor />);
    const target = quill();
    // jsdom 没有选区几何信息，跳过粘贴后的滚动定位。
    vi.spyOn(target, 'scrollSelectionIntoView').mockImplementation(() => {});
    target.setSelection(0, 0, 'silent');
    data.set('text/html', html + embeds);
    clipboardEvent('paste', data);
    expect(editorRoot().querySelector('img, iframe')).toBeNull();
    expect(editorRoot().querySelector('strong')?.textContent).toBe('节点');
    expect(editorRoot().querySelector('em')?.textContent).toBe('状态');
    expect(editorRoot().querySelector('u')?.textContent).toBe('说明');
    expect(editorRoot().querySelector('li[data-list="bullet"] a')?.getAttribute('href')).toBe('https://example.org/');
    expect(editorRoot().querySelector('li[data-list="ordered"]')?.textContent).toBe('步骤');
  });
});
