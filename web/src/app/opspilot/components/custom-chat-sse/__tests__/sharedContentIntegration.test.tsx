// @vitest-environment jsdom
import React from "react";
import { afterEach, describe, expect, it } from "vitest";
import { cleanup, fireEvent, render, waitFor } from "@testing-library/react";
import { applyChatContentEvent, JOB_FOLLOWUP_CHECK_FAILED_EVENT, JOB_TASK_OUTCOME_EVENT, replayChatContent } from "@bk-lite/chat-content/events";
import { ChatMarkdown, renderChatMarkdown, ChatContentProvider, ApprovalCard, JobExecutionDetails, UserChoiceCard } from "@bk-lite/chat-content/ui";
import { loadWikiCitation } from '@bk-lite/chat-content/wikiCitation';
import { processHistoryMessageWithExtras } from "../historyMessageProcessor";
import { mapPlatformMessages } from "../../../../../../../webchat/packages/webchat-core/src/platform";
import { AGUIMessageHandler } from "../aguiMessageHandler";
import type { CustomChatMessage } from "@/app/opspilot/types/global";

afterEach(cleanup);
it('refreshes citation images through the host without losing text on a signing failure', async () => {
  const locator = 'wiki/media/1/pages/0123456789abcdef.png';
  const markdown = `Reference\n![diagram](${locator})`;
  const displayUrl = `/api/proxy/opspilot/wiki_mgmt/media/?locator=${encodeURIComponent(locator)}&signature=test`;
  const calls: Array<[string, unknown]> = [];
  const citation = { id: 2, kind: 'page', title: 'Reference' };
  const result = await loadWikiCitation(citation, async <T,>(path: string, body?: unknown): Promise<T> => {
    calls.push([path, body]);
    return (body ? { urls: { [locator]: displayUrl } } : { body: markdown, knowledge_base: 1 }) as T;
  });
  expect(calls[1]).toEqual(['/opspilot/wiki_mgmt/knowledge_base/1/sign_media/', { locators: [locator] }]);
  expect(result).toContain(displayUrl);
  expect(await loadWikiCitation(citation, async <T,>(_path: string, body?: unknown): Promise<T> => {
    if (body) throw new Error('unavailable');
    return { body: markdown, knowledge_base: 1 } as T;
  })).toEqual(markdown);
});
const events = [
  { type: "TEXT_MESSAGE_CONTENT", delta: "检查结果 [1]" },
  {
    type: "CUSTOM",
    name: "wiki_citations",
    value: { citations: [{ n: 1, id: 7, kind: "page", title: "检查规范" }] },
  },
  {
    type: "CUSTOM",
    name: "skill_view",
    value: { items: [{ id: "k8s", name: "Kubernetes Specialist" }] },
  },
  {
    type: "CUSTOM",
    name: "repair_commands",
    value: {
      commands_id: "repair",
      commands_markdown: "```sh\nkubectl get pods\n```",
    },
  },
  {
    type: "CUSTOM",
    name: "repair_diff_report",
    value: {
      report_id: "diff",
      title: "配置差异",
      cluster_name: "demo",
      items: [],
    },
  },
  {
    type: "CUSTOM",
    name: "user_choice_request",
    value: {
      choice_id: "choice",
      title: "选择目标",
      multiple: true,
      min_select: 2,
      options: ["A", "B"],
    },
  },
  {
    type: "CUSTOM",
    name: "user_choice_result",
    value: { choice_id: "choice", selected: ["A", "B"], source: "user" },
  },
  {
    type: "CUSTOM",
    name: "user_choice_request",
    value: {
      choice_id: "job-confirmation",
      purpose: "job_confirmation",
      title: "待确认作业",
      options: ["确认执行", "取消"],
      job_targets: ["节点 A 192.0.2.1", "节点 B 192.0.2.2"],
    },
  },
  {
    type: "CUSTOM",
    name: "planned_execution_step",
    value: { phase: "start", step_index: 1, total_steps: 1, objective: "扫描" },
  },
  { type: "TOOL_CALL_START", toolCallId: "tool", toolCallName: "scan" },
  { type: "RUN_FINISHED" },
];

describe("one content model across live and both history adapters", () => {
  it("retains reports, citations and selected values in both histories", () => {
    const live = events.reduce(
      (state, event) =>
        event.type === "CUSTOM"
          ? applyChatContentEvent(state, event.name!, event.value, 0)
          : state,
      {},
    );
    const history = replayChatContent(events);
    expect(live).toEqual(history);
    expect(history.userChoiceRequests?.find((request) => request.choice_id === "job-confirmation")?.job_targets).toEqual([
      "节点 A 192.0.2.1", "节点 B 192.0.2.2",
    ]);
    const debug = processHistoryMessageWithExtras(events, "bot");
    const platform = mapPlatformMessages([
      { id: "m1", role: "assistant", content: events },
    ])[0];
    for (const [key, value] of Object.entries(history)) {
      expect(debug[key], `debug ${key}`).toEqual(value);
      expect(platform.metadata?.[key], `platform ${key}`).toEqual(value);
    }
    expect(platform.metadata?.plannedSteps).toMatchObject([
      { objective: "扫描", status: "unconfirmed", toolCallIds: ["tool"] },
    ]);
    expect(debug.plannedExecutionSteps).toMatchObject([
      { objective: "扫描", status: "unconfirmed", toolCallIds: ["tool"] },
    ]);
  });
  it("retains a card-only answer and does not duplicate a replayed report", () => {
    const event = events[3];
    const rows = mapPlatformMessages([
      { role: "assistant", content: [event, event] },
    ]);
    expect(rows).toHaveLength(1);
    expect(rows[0].metadata?.repairCommands).toHaveLength(1);
  });

  it("keeps job receipts out of live and replayed answer text and updates each job once", () => {
    const initial = { task_id: 118, status: '仍在执行', targets: [] };
    const completed = { task_id: 118, status: '成功', targets: [{ name: '测试节点', stdout: '预检通过', exit_code: 0 }] };
    const verified = { task_id: 119, status: '成功', targets: [{ name: '测试节点', stdout: 'RUNNING', exit_code: 0 }] };
    const summary = '已重启服务并核验状态。';
    const jobEvents = [initial, completed, verified].map(value => ({ type: 'CUSTOM' as const, timestamp: 0, name: 'job_script_output', value }));
    const finalEvents = [
      ...jobEvents,
      { type: 'TEXT_MESSAGE_CONTENT' as const, timestamp: 0, delta: summary },
      { type: 'RUN_FINISHED' as const, timestamp: 0 },
    ];
    const bot: CustomChatMessage = { id: 'bot', role: 'bot', content: '' };
    let messages = [bot];
    const handler = new AGUIMessageHandler(bot, update => { messages = update(messages); }, new Map());

    for (const event of finalEvents) handler.handle(event);

    const history = processHistoryMessageWithExtras(JSON.stringify(finalEvents), 'bot');
    expect(messages[0].content).toBe(summary);
    expect(history.content).toBe(summary);
    expect(messages[0].jobOutputs).toMatchObject([completed, verified]);
    expect(history.jobOutputs).toEqual(messages[0].jobOutputs);
    expect(processHistoryMessageWithExtras(jobEvents, 'bot').content).toBe('');
    const storedTitle = { type: 'TEXT_MESSAGE_CONTENT', delta: '作业 119：成功' };
    const storedReceipt = processHistoryMessageWithExtras([jobEvents[2], storedTitle], 'bot');
    expect(storedReceipt.content).toBe('');
    expect(storedReceipt.jobOutputs).toMatchObject([verified]);
    expect(processHistoryMessageWithExtras([storedTitle], 'bot').content).toBe(storedTitle.delta);
    expect(processHistoryMessageWithExtras([
      { type: 'CUSTOM', value: { ...verified, name: 'job_script_output' } },
    ], 'bot').jobOutputs).toMatchObject([verified]);
  });

  it('retains an explicit job task outcome in live and both replay paths, even when no answer text arrived', () => {
    const outcome = { status: 'not_submitted', task_id: 118, reason: '预检后缺少核验证据。' };
    const event = { type: 'CUSTOM' as const, name: JOB_TASK_OUTCOME_EVENT, value: outcome, timestamp: 0 };
    const invalid = { ...event, value: { ...outcome, status: 'done' } };
    const bot: CustomChatMessage = { id: 'bot', role: 'bot', content: '' };
    let live = [bot];
    const handler = new AGUIMessageHandler(bot, update => { live = update(live); }, new Map());

    handler.handle(event);
    handler.handle(invalid);
    handler.handle({ type: 'RUN_FINISHED', timestamp: 0 });
    expect(live[0].jobTaskOutcome).toEqual(outcome);
    expect(live[0].content).toBe('');

    const history = [event, invalid];
    expect(processHistoryMessageWithExtras(history, 'bot')).toMatchObject({ content: '', jobTaskOutcome: outcome });
    expect(mapPlatformMessages([{ role: 'assistant', content: history }])).toMatchObject([
      { content: '', metadata: { jobTaskOutcome: outcome } },
    ]);
    expect(replayChatContent([invalid])).toEqual({});
  });

  it("shows each follow-up failure once during the stream and in both histories", () => {
    const first = { task_id: 42, attempt: 1, stage: "validation", reason: "缺少 **核验**：<b>运行状态</b>" };
    const second = { task_id: 42, attempt: 2, stage: "reviewing", reason: "核验命令的失败未传递给作业。" };
    const anotherJob = { task_id: 43, attempt: 1, stage: "drafting", reason: "未收到可用的脚本。" };
    const failures = [first, second, anotherJob];
    const failureEvents = [first, { ...first, reason: "重复消息" }, { ...second, attempt: 0 }, second, anotherJob]
      .map(value => ({ type: "CUSTOM" as const, timestamp: 0, name: JOB_FOLLOWUP_CHECK_FAILED_EVENT, value }));
    const bot: CustomChatMessage = { id: "bot", role: "bot", content: "" };
    let live = [bot];
    const handler = new AGUIMessageHandler(bot, update => { live = update(live); }, new Map());

    handler.handle(failureEvents[0]);
    expect(live[0].jobFollowupFailures).toEqual([first]);
    for (const event of failureEvents.slice(1)) handler.handle(event);
    handler.handle({ type: "RUN_FINISHED", timestamp: 0 });
    expect(live[0].jobFollowupFailures).toEqual(failures);

    const debugHistory = processHistoryMessageWithExtras(failureEvents, "bot");
    const platformHistory = mapPlatformMessages([{ role: "assistant", content: failureEvents }]);
    expect(debugHistory.content).toBe("");
    expect(debugHistory.jobFollowupFailures).toEqual(failures);
    expect(platformHistory).toHaveLength(1);
    expect(platformHistory[0].metadata?.jobFollowupFailures).toEqual(failures);

    const { getAllByRole, getByText, container, rerender } = render(<JobExecutionDetails failures={debugHistory.jobFollowupFailures} />);
    fireEvent.click(getByText(/^执行过程/));
    expect(getAllByRole("listitem").map(row => row.textContent)).toEqual([
      `作业 #42 · 第 1 次校验失败${first.reason}`,
      `作业 #42 · 第 2 次审核失败${second.reason}`,
      `作业 #43 · 第 1 次起草失败${anotherJob.reason}`,
    ]);
    expect(getByText(first.reason)).toBeTruthy();
    expect(container.querySelector("b, strong")).toBeNull();

    rerender(<ChatContentProvider value={{ locale: "en" }}><JobExecutionDetails failures={debugHistory.jobFollowupFailures} /></ChatContentProvider>);
    expect(getByText("Job #42 · Validation failed on attempt 1")).toBeTruthy();
    expect(getByText(first.reason)).toBeTruthy();
  });
});

it("renders semantic tables and highlighted code, sanitizes unsafe content", () => {
  const { container } = render(
    <ChatMarkdown
      content={
        '| 严重级别 | 问题项 |\n| --- | --- |\n| 高 | 缺少探针 |\n\n```js\nconst count = 90;\n```\n\n<img src="x" onerror="alert(1)"><script>alert(1)</script>'
      }
    />,
  );
  expect(container.querySelector("thead th")?.textContent).toBe("严重级别");
  expect(container.querySelector("pre pre")).toBeNull();
  expect(container.querySelector(".hljs-keyword")?.textContent).toBe("const");
  expect(container.querySelector("script")).toBeNull();
  expect(container.querySelector("[onerror]")).toBeNull();
  expect(
    renderChatMarkdown('<img src="x" onerror="alert(1)">', true),
  ).not.toContain("onerror");
  expect(renderChatMarkdown("[bad](javascript:alert(1))")).not.toContain(
    'href="javascript:',
  );
});

it("shows approval arguments and submits the reason through the host", async () => {
  const submissions: Record<string, unknown>[] = [];
  const request = replayChatContent([
    {
      type: "CUSTOM",
      name: "approval_request",
      value: {
        execution_id: "e",
        node_id: "n",
        tool_call_id: "t",
        tool_name: "restart",
        tool_args: { namespace: "prod" },
      },
    },
  ]).approvalRequests![0];
  const { getByText, getByPlaceholderText } = render(
    <ChatContentProvider
      value={{
        submitApproval: async (body) => {
          submissions.push(body);
        },
      }}
    >
      <ApprovalCard request={request} onDecision={() => undefined} />
    </ChatContentProvider>,
  );
  expect(getByText(/"namespace": "prod"/)).toBeTruthy();
  fireEvent.change(getByPlaceholderText(/原因|理由/), {
    target: { value: "已确认窗口" },
  });
  fireEvent.click(getByText("批准"));
  await waitFor(() => expect(submissions).toHaveLength(1));
  expect(submissions[0]).toMatchObject({
    tool_call_id: "t",
    decision: "approve",
    reason: "已确认窗口",
  });
});

it("does not permit submitting an expired choice", () => {
  const request = replayChatContent([
    {
      type: "CUSTOM",
      name: "user_choice_request",
      value: {
        choice_id: "expired",
        title: "选择",
        timeout_seconds: 1,
        options: ["A", "B"],
      },
    },
  ]).userChoiceRequests![0];
  const { queryByRole } = render(
    <UserChoiceCard
      request={request}
      token=""
      onSubmit={() => {
        throw new Error("expired submit");
      }}
    />,
  );
  expect(queryByRole("button", { name: "A" })).toBeNull();
});

it("shows the script as code and keeps the decision buttons outside the code block", () => {
  const script = 'printf "%s\\n" "<preview>"';
  const request = replayChatContent([
    {
      type: "CUSTOM",
      name: "user_choice_request",
      value: {
        choice_id: "script-choice",
        title: `请确认测试目标和超时（600 秒）\n\n\`\`\`shell\n${script}\n\`\`\``,
        options: ["确认执行", "取消"],
      },
    },
  ]).userChoiceRequests![0];
  const { container, getByRole, getByText } = render(
    <UserChoiceCard request={request} token="" />,
  );

  expect(getByText("请确认测试目标和超时（600 秒）")).toBeTruthy();
  expect(container.querySelector("pre > code")?.textContent).toBe(`${script}\n`);
  for (const name of ["确认执行", "取消"]) {
    expect(getByRole("button", { name }).closest("pre")).toBeNull();
  }
});

it('测试实时与两窗历史使用同一轮服务端时间，旧数据缺时间不显示耗时', () => {
  const start = { type: 'RUN_STARTED' as const, runId: 'r', timestamp: 1000 };
  const end = { type: 'RUN_FINISHED' as const, runId: 'r', timestamp: 19250 };
  const frames = [start, { type: 'TEXT_MESSAGE_CONTENT' as const, timestamp: 1700, delta: '结果' }, end];
  const bot: CustomChatMessage = { id: 'reply', role: 'bot', content: '' };
  let messages = [bot];
  const handler = new AGUIMessageHandler(bot, update => { messages = update(messages); }, new Map(), undefined, true);
  frames.forEach(frame => handler.handle(frame));
  expect(messages[0].elapsedMs).toBe(18250);
  expect(processHistoryMessageWithExtras(frames, 'bot').elapsedMs).toBe(18250);
  expect(mapPlatformMessages([{ role: 'assistant', content: JSON.stringify(frames) }])[0].metadata?.elapsedMs).toBe(18250);

  for (const invalid of [
    [{ type: 'RUN_STARTED', runId: 'r' }, end],
    [start, { type: 'RUN_FINISHED', runId: 'r' }],
    [start, { ...end, runId: 'another' }],
    [start, { ...end, timestamp: 900 }],
    [start, { ...end, timestamp: Infinity }],
    [start, { type: 'RUN_ERROR', timestamp: 2000 }],
  ]) {
    expect(replayChatContent(invalid).elapsedMs).toBeUndefined();
  }
});
