// @vitest-environment jsdom
import React from 'react';
import { cleanup, render } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import CustomChatSSE from '..';
import type { CustomChatMessage } from '@/app/opspilot/types/global';

vi.mock('next-auth/react', () => ({ useSession: () => ({ data: null }) }));
vi.mock('@/context/auth', () => ({ useAuth: () => ({ token: 'fixture' }) }));
vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({ t: (key: string, fallback?: string) => fallback || key }),
}));
vi.mock('../DiffReportCard', () => ({
  default: ({ report }: { report: { report_id: string } }) => <span data-card={`diff-${report.report_id}`} />,
}));
vi.mock('../ConfigAnalysisReportCard', () => ({
  default: ({ report }: { report: { report_id: string } }) => <span data-card={`analysis-${report.report_id}`} />,
}));
vi.mock('../ReportDownloadCard', () => ({
  default: ({ download }: { download: { download_id: string } }) => <span data-card={`download-${download.download_id}`} />,
}));
vi.mock('../RepairCommandsCard', () => ({
  default: ({ commands }: { commands: { commands_id: string } }) => <span data-card={`repair-${commands.commands_id}`} />,
}));
vi.mock('../ApprovalCard', () => ({
  default: ({ request }: { request: { tool_call_id: string; status: string } }) =>
    <span data-card={`approval-${request.tool_call_id}-${request.status}`} />,
}));
vi.mock('../WikiMaterialWriteCard', () => ({
  default: ({ materialId }: { materialId: number }) => <span data-card={`wiki-${materialId}`} />,
}));
vi.mock('../UserChoiceCard', () => ({
  default: ({ request, readOnly }: { request: { choice_id: string }; readOnly: boolean }) =>
    <span data-card={`choice-${request.choice_id}-${readOnly ? 'readonly' : 'active'}`} />,
}));

beforeEach(() => {
  HTMLElement.prototype.scrollTo = vi.fn();
  vi.stubGlobal('matchMedia', () => ({ matches: false, addListener() {}, removeListener() {} }));
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const diff = (report_id: string, received_at: number) => ({ report_id, title: report_id, cluster_name: 'demo', items: [], received_at });
const analysis = (report_id: string, received_at: number) => ({
  report_id, title: report_id, cluster_name: 'demo', summary: {}, severity_sections: [],
  recommendations: [], markdown: '', fallback_markdown: '', received_at,
});
const base: CustomChatMessage = {
  id: 'answer', role: 'bot', content: '',
  attachments: [{ id: 7, name: 'attachment.txt', mime: 'text/plain', size: 1, status: 'ready' }],
  configDiffReports: [diff('late', 2), diff('early', 1)],
  configAnalysisReports: [analysis('late', 2), analysis('early', 1)],
  reportFileDownloads: [{ download_id: 'file', filename: 'result.txt', file_url: '/api/v1/file-view/1', mime_type: 'text/plain', received_at: 3 }],
  repairCommands: [{ commands_id: 'repair', commands_markdown: 'echo ok', received_at: 4 }],
  approvalRequests: [{ execution_id: 'e', node_id: 'n', tool_call_id: 'done', tool_name: 'run', tool_args: {}, timeout_seconds: 0, received_at: 5, status: 'approved' }],
  wikiMaterialWrites: [{ material_id: 8, phase: 'published', summary: 'saved', received_at: 6 }],
  userChoiceRequests: [{ execution_id: 'e', node_id: 'n', choice_id: 'active', title: 'Choose', options: [], multiple: false, min_select: 0, max_select: 1, timeout_seconds: 0, default_keys: [], display_hint: 'buttons', received_at: 7, status: 'pending' }],
};

const show = (content: string) => render(<CustomChatSSE
  initialMessages={[{ ...base, content }]}
  handleSendMessage={async () => ({ url: '/fixture', payload: {} })}
  showHeader={false}
  requirePermission={false}
  conversationHistoryEnabled={false}
/>);

it('无 marker 时按时间排序报告，附件和七类尾部卡片保持原有顺序', () => {
  const view = show('Answer');
  const cards = [...view.container.querySelectorAll('[data-card]')].map(node => node.getAttribute('data-card'));
  expect(cards).toEqual([
    'diff-early', 'diff-late', 'analysis-early', 'analysis-late', 'download-file',
    'repair-repair', 'approval-done-approved', 'wiki-8', 'choice-active-active',
  ]);
  expect(view.container.querySelector('.chat-markdown')?.textContent).toContain('Answer');
  expect(view.getByRole('button', { name: /attachment.txt/ }).compareDocumentPosition(view.container.querySelector('[data-card]')!) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
});

it('有 marker 时重复内联卡保留，未匹配卡片按原数组顺序追加', () => {
  const view = show('Start <!--CONFIG_DIFF:late--> middle <!--CONFIG_DIFF:late--><!--CONFIG_DIFF:missing--><!--OTHER:unknown--><!--CONFIG_ANALYSIS:late--><!--USER_CHOICE:active--> end');
  const cards = [...view.container.querySelectorAll('[data-card]')].map(node => node.getAttribute('data-card'));
  expect(cards).toEqual([
    'diff-late', 'diff-late', 'analysis-late', 'choice-active-active',
    'diff-early', 'analysis-early', 'download-file', 'repair-repair',
    'approval-done-approved', 'wiki-8',
  ]);
  expect([...view.container.querySelectorAll('.chat-markdown')].map(node => node.textContent?.trim())).toEqual(['Start', 'middle', '', 'end']);
});
