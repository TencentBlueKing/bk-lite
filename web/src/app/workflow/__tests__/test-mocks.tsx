import type { PropsWithChildren } from 'react';
import { vi } from 'vitest';
import type { ScriptEditorProps } from '@/components/script-editor';

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({
    t: (key: string, defaultMessage?: string, values?: Record<string, unknown>) => {
      const template = key === 'common.builtin' ? '内置' : defaultMessage || key;
      return template.replace(/\{(\w+)\}/g, (match, name: string) => values?.[name] == null ? match : String(values[name]));
    },
  }),
}));

vi.mock('@/context/userInfo', () => ({
  useUserInfoContext: () => ({
    userId: '1',
    username: 'admin',
    selectedGroup: { id: '7', name: '当前组织' },
    flatGroups: [{ id: '7', name: '当前组织' }, { id: '8', name: '运维二组' }],
    groupTree: [
      { id: '7', name: '当前组织', hasAuth: true },
      { id: '8', name: '运维二组', hasAuth: true },
    ],
  }),
}));

vi.mock('@/components/permission', () => ({
  default: ({ children, instPermissions }: PropsWithChildren<{ instPermissions?: string[] }>) => (
    <span data-instance-permissions={instPermissions?.join(',')}>{children}</span>
  ),
}));

vi.mock('@/components/code-editor', () => ({
  default: ({
    value,
    mode,
    theme,
    height,
    readOnly,
    onChange,
    headerOptions,
    appearance,
  }: {
    value?: string;
    mode?: string;
    theme?: string;
    height?: string;
    readOnly?: boolean;
    appearance?: string;
    headerOptions?: { copy?: boolean; fullscreen?: boolean };
    onChange?: (value: string) => void;
  }) => (
    <textarea
      aria-label={`code-editor-${mode || 'text'}`}
      data-appearance={appearance}
      data-copy={headerOptions?.copy ? 'true' : 'false'}
      data-fullscreen={headerOptions?.fullscreen ? 'true' : 'false'}
      data-height={height}
      data-theme={theme}
      readOnly={readOnly}
      value={value || ''}
      onChange={(event) => onChange?.(event.target.value)}
    />
  ),
}));

vi.mock('@/components/script-editor', () => ({
  default: ({
    activeLang = 'shell',
    value = {},
    onLangChange,
    onChange,
    readOnly,
    textDrop,
  }: ScriptEditorProps) => (
    <div>
      <div data-testid="script-editor-lang">{activeLang}</div>
      <textarea
        aria-label={`script-editor-${activeLang}`}
        value={value[activeLang] || ''}
        readOnly={readOnly}
        onChange={(event) => onChange?.({ shell: '', bat: '', python: '', powershell: '', ...value, [activeLang]: event.target.value })}
        onDrop={(event) => {
          if (readOnly || !textDrop) return;
          const drop = textDrop.resolve(event.dataTransfer.getData(textDrop.mimeType));
          if (!drop) return;
          const { value: content, selectionStart } = event.currentTarget;
          const nextText = content.slice(0, selectionStart) + drop.text + content.slice(selectionStart);
          drop.onInsert({ shell: '', bat: '', python: '', powershell: '', ...value, [activeLang]: nextText });
        }}
      />
      {(['shell', 'bat', 'python', 'powershell'] as const).map((lang) => (
        <button key={lang} type="button" onClick={() => onLangChange?.(lang)}>{lang}</button>
      ))}
    </div>
  ),
}));

vi.mock('@/hooks/useLocalizedTime', () => ({
  useLocalizedTime: () => ({
    convertToLocalizedTime: (isoString: string, format = 'YYYY-MM-DD HH:mm:ss') => {
      if (!isoString) return '';
      const match = isoString.match(/^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2}:\d{2})/);
      if (!match) return isoString;
      const [, date, time] = match;
      if (format === 'YYYY-MM-DD HH:mm:ss') return `${date} ${time}`;
      if (format === 'YYYY-MM-DD HH:mm') return `${date} ${time.slice(0, 5)}`;
      if (format === 'MM-DD HH:mm:ss') return `${date.slice(5)} ${time}`;
      if (format === 'MM-DD') return date.slice(5);
      return `${date} ${time}`;
    },
    timeZone: 'Asia/Shanghai',
  }),
}));
