import { message } from 'antd';
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { HandledRequestError } from '@/utils/request';
import { TicketSurveyPanel } from './ticket-survey';
import { renderItsm } from '../test-utils';

Object.defineProperty(window, 'matchMedia', { writable: true, value: () => ({ matches: false, addListener: vi.fn(), removeListener: vi.fn() }) });
afterEach(cleanup);

it('校验必答题并按题目标识提交', async () => {
  const submit = vi.fn().mockResolvedValue(undefined);
  renderItsm(<TicketSurveyPanel canSurvey onSubmit={submit} template={{
    name: '服务反馈', questions: [{ id: 'service', title: '恢复是否及时', required: true }],
  }} />);
  fireEvent.click(screen.getByRole('button', { name: '提交评价' }));
  expect(await screen.findByText('请填写答复')).toBeTruthy();
  expect(submit).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText('恢复是否及时'), { target: { value: '及时恢复' } });
  fireEvent.click(screen.getByRole('button', { name: '提交评价' }));
  await waitFor(() => expect(submit).toHaveBeenCalledWith({ score: 5, comment: '', answers: { service: '及时恢复' } }));
});

it('提交失败不把异常原文贴在表单上', async () => {
  const notify = vi.spyOn(message, 'error').mockImplementation(() => ({}) as never);
  const submit = vi.fn().mockRejectedValueOnce(new Error('secret stack')).mockRejectedValueOnce(new HandledRequestError('评价冲突', { status: 409 }));
  renderItsm(<TicketSurveyPanel canSurvey onSubmit={submit} template={{
    name: '服务反馈', questions: [{ id: 'service', title: '恢复是否及时', required: true }],
  }} />);
  fireEvent.change(screen.getByLabelText('恢复是否及时'), { target: { value: '及时恢复' } });
  fireEvent.click(screen.getByRole('button', { name: '提交评价' }));
  await waitFor(() => expect(notify).toHaveBeenCalledWith('评价失败'));
  expect(screen.queryByText('secret stack')).toBeNull();
  notify.mockClear();
  fireEvent.click(screen.getByRole('button', { name: '提交评价' }));
  await waitFor(() => expect(submit).toHaveBeenCalledTimes(2));
  expect(screen.queryByText('评价冲突')).toBeNull();
  expect(notify).not.toHaveBeenCalled();
  notify.mockRestore();
});

it('使用答卷保留的题目和答案展示历史评价', () => {
  renderItsm(<TicketSurveyPanel canSurvey={false} onSubmit={vi.fn()} result={{
    score: 4, comment: '谢谢', answers: [{ id: 'service', title: '恢复是否及时', value: '及时恢复' }],
  }} />);
  expect(screen.getByText('恢复是否及时')).toBeTruthy();
  expect(screen.getByText('及时恢复')).toBeTruthy();
  expect(screen.queryByRole('button', { name: '提交评价' })).toBeNull();
});

it('英文环境本地化满意度表单，保留题目和答卷名称', () => {
  renderItsm(<TicketSurveyPanel canSurvey onSubmit={vi.fn()} template={{
    name: 'Service feedback', questions: [{ id: 'service', title: 'Was the issue restored promptly?', required: true }],
  }} />, { locale: 'en' });
  expect(screen.getByText('Satisfaction score')).toBeTruthy();
  expect(screen.getByText('Service feedback')).toBeTruthy();
  expect(screen.getByLabelText('Was the issue restored promptly?')).toBeTruthy();
  expect(screen.getByRole('button', { name: 'Submit rating' })).toBeTruthy();
});
