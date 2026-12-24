import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { build } from 'esbuild';

const rootDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const sourcePath = path.join(rootDir, 'packages/webchat-ui/src/Chat.tsx');
const outputDir = fs.mkdtempSync(path.join(rootDir, '.test-chat-boundaries-'));
const outputPath = path.join(outputDir, 'Chat.mjs');

const virtualModules = new Map([
  [
    '@webchat/core',
    `export class SessionManager {
      constructor(config) { this.config = config; this.session = null; globalThis.__chatTest.sessionManager = this; }
      initSession() { return this.session ||= { sessionId: 's', messages: [] }; }
      getSession() { return this.session; }
      addMessage(message) { this.session.messages.push(message); }
      saveSession() { this.saveCount = (this.saveCount || 0) + 1; this.saved = structuredClone(this.session); }
      clearSession() { this.session = null; }
    }
    export class StateMachine { on() { return () => {}; } transition() {} transitionToChatting() {} destroy() {} }
    export class SSEStreamParser { push(text) { return [JSON.parse(text.slice(6).trim())]; } }
    export const normalizeWebChatConfig = (config) => config;
    export const extractMessageText = content => typeof content === 'string' ? content : '';
    export const isSilentCustomEvent = () => false;
    export const parseLlmContextUsage = () => null;
    export const contextUsagePercent = () => 0;
    export const formatContextTokens = (tokens) => String(tokens);
    export const createTranslator = () => (key, fallback) => fallback ?? key;
    export const setWebChatLocale = () => 'zh';
    export const getWebChatLocale = () => 'zh';
    export const normalizeLocale = () => 'zh';
    export const translate = (key, fallback) => fallback ?? key;
    let nextId = 0;
    export const generateId = () => 'message-' + ++nextId;`,
  ],
  [
    '@ant-design/x',
    `import React from 'react';
    export const Bubble = () => React.createElement('div');
    export const Sender = (props) => React.createElement(
      React.Fragment,
      null,
      React.createElement('button', { 'data-test': 'stop', onClick: props.onCancel }, 'stop'),
      React.createElement('button', { 'data-test': 'submit', onClick: () => props.onSubmit('hi') }, 'submit')
    );`,
  ],
  [
    './agui',
    `export class AGUIHandler {
      constructor() { globalThis.__chatTest.agui = this; }
      getEventStream() { return { subscribe: (callback) => { this.callback = callback; return { unsubscribe() {} }; } }; }
      emit(event) { this.callback(event); }
      processSSEData(event) { return event.type === 'CUSTOM' ? { type: 'custom-event', event } : { type: 'ignored' }; }
      destroy() {}
    }`,
  ],
  [
    './components/MessageBubble',
    `import React from 'react';
    import { JobFollowupProgress } from '@bk-lite/chat-content/ui';
    export const MessageBubble = ({ message, executionActivity, activeChoiceId, onSendMessage }) => {
      const activeChoice = activeChoiceId && message.metadata?.userChoiceRequests?.find(request => request.choice_id === activeChoiceId);
      return React.createElement(
        'div', { 'data-message': message.id },
        String(message.content),
        executionActivity && React.createElement(JobFollowupProgress, { progress: executionActivity }),
        activeChoice?.options?.map(option => React.createElement('button', {
          key: option.key,
          'data-test': option.key,
          onClick: () => onSendMessage(option.label, { choiceId: activeChoiceId, optionKey: option.key }),
        }, option.label)),
        activeChoice?.multiple && React.createElement('button', {
          'data-test': 'submit-multiple',
          onClick: () => {
            const selected = activeChoice.options.slice(0, 2);
            onSendMessage(selected.map(option => option.label).join(', '), {
              choiceId: activeChoiceId,
              optionKey: selected[0].key,
              selectedKeys: selected.map(option => option.key),
            });
          },
        }, 'submit multiple')
      );
    };`,
  ],
  [
    './components/ConfirmDialog',
    `import React from 'react'; export const ConfirmDialog = ({ isOpen, onConfirm }) => isOpen ? React.createElement('button', { 'data-test': 'confirm-clear', onClick: onConfirm }, 'confirm') : null;`,
  ],
  [
    './components/ContextUsageRing',
    `import React from 'react'; export default function ContextUsageRing() { return null; }`,
  ],
  [
    './components/PillComposer',
    `import React from 'react'; export const PillComposer = (props) => React.createElement(
      React.Fragment,
      null,
      props.leftExtra,
      React.createElement('button', { 'data-test': 'stop', onClick: props.onCancel }, 'stop'),
      React.createElement('button', { 'data-test': 'submit', onClick: () => props.onSubmit('hi') }, 'submit')
    );`,
  ],
  [
    './hooks/useMessageHandlers',
    `export const useMessageHandlers = () => ({ handleRegenerate() {}, handleCopy() {}, handleDelete() {} });`,
  ],
  [
    './streamLifecycle',
    `export class StreamLifecycle {
      mount() {}
      begin() { return {}; }
      cancel() { return Promise.resolve(); }
      dispose() { return Promise.resolve(); }
    }
    export const isAbortError = (error) => error?.name === 'AbortError';
    export const toError = (error) => error instanceof Error ? error : new Error(String(error));
    export const runOwnedStream = async (options) => { globalThis.__chatTest.streamRun = options; };`,
  ],
]);

await build({
  entryPoints: [sourcePath],
  bundle: true,
  platform: 'node',
  format: 'esm',
  jsx: 'automatic',
  banner: { js: "import { createRequire } from 'node:module'; const require = createRequire(import.meta.url);" },
  outfile: outputPath,
  external: ['react'],
  plugins: [
    {
      name: 'chat-test-boundaries',
      setup(build) {
        build.onResolve({ filter: /\.css$/ }, () => ({ path: 'empty-css', namespace: 'test' }));
        build.onResolve({ filter: /.*/ }, (args) =>
          virtualModules.has(args.path) ? { path: args.path, namespace: 'test' } : null
        );
        build.onLoad({ filter: /.*/, namespace: 'test' }, (args) => ({
          contents: args.path === 'empty-css' ? '' : virtualModules.get(args.path),
          loader: 'js',
          resolveDir: rootDir,
        }));
      },
    },
  ],
});
process.on('exit', () => fs.rmSync(outputDir, { recursive: true, force: true }));

class TestElement {
  constructor(tagName = 'div') {
    this.tagName = tagName.toUpperCase();
    this.nodeName = this.tagName;
    this.nodeType = 1;
    this.childNodes = [];
    this.style = {};
    this.attributes = {};
    this.listeners = new Map();
    this.ownerDocument = globalThis.document;
  }
  appendChild(child) { this.childNodes.push(child); child.parentNode = this; return child; }
  insertBefore(child, before) {
    if (!before) return this.appendChild(child);
    this.childNodes.splice(this.childNodes.indexOf(before), 0, child);
    child.parentNode = this;
    return child;
  }
  removeChild(child) { this.childNodes.splice(this.childNodes.indexOf(child), 1); }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  getAttribute(name) { return this.attributes[name] ?? null; }
  removeAttribute(name) { delete this.attributes[name]; }
  addEventListener(name, listener) { this.listeners.set(name, listener); }
  removeEventListener() {}
  focus() {}
  scrollIntoView() { globalThis.__chatTest.scrollIntoViews += 1; }
  set scrollTop(value) {
    this._scrollTop = value;
    globalThis.__chatTest.scrolls += 1;
    const className = this.className || this.attributes.class || this.attributes.className || '';
    globalThis.__chatTest.scrollAssignments.push({
      top: value,
      height: this.scrollHeight,
      className: String(className),
      hasMessages: Boolean(find(this, (node) => node.attributes?.['data-message'])),
    });
  }
  get scrollTop() { return this._scrollTop || 0; }
  get scrollHeight() { return 640; }
  get children() { return this.childNodes.filter(node => node.nodeType === 1); }
  get firstChild() { return this.childNodes[0] || null; }
  get lastChild() { return this.childNodes.at(-1) || null; }
}

function find(root, predicate) {
  if (predicate(root)) return root;
  for (const child of root.childNodes || []) {
    const match = find(child, predicate);
    if (match) return match;
  }
  return null;
}

const document = {
  createElement: (tagName) => new TestElement(tagName),
  createElementNS: (_namespace, tagName) => new TestElement(tagName),
  createTextNode: (text) => ({ nodeType: 3, nodeValue: text, ownerDocument: document }),
  querySelector: (selector) => selector === 'head' ? document.head : null,
  addEventListener() {},
  removeEventListener() {},
  activeElement: null,
};
globalThis.document = document;
document.body = new TestElement('body');
document.head = new TestElement('head');
document.documentElement = new TestElement('html');
globalThis.window = {
  document,
  HTMLElement: TestElement,
  HTMLIFrameElement: class extends TestElement {},
  getSelection: () => null,
};
document.defaultView = window;
globalThis.HTMLElement = TestElement;
globalThis.ShadowRoot = class ShadowRoot {};
globalThis.Node = { ELEMENT_NODE: 1 };
Object.defineProperty(globalThis, 'navigator', {
  configurable: true,
  value: { userAgent: 'node' },
});
globalThis.__chatTest = { scrolls: 0, scrollIntoViews: 0, scrollAssignments: [] };
globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const ReactModule = await import('react');
const React = ReactModule.default;
const { act } = ReactModule;
const { Simulate } = await import('react-dom/test-utils');
const { createRoot } = await import('react-dom/client');
const { Chat } = await import(pathToFileURL(outputPath));

async function mountChat(props = {}) {
  const container = new TestElement('div');
  const root = createRoot(container);
  await act(async () => root.render(React.createElement(Chat, props)));
  return { container, root };
}

async function emit(event) {
  await act(async () => globalThis.__chatTest.agui.emit(event));
}

test('restoring a conversation scrolls the transcript after its messages render', async () => {
  globalThis.__chatTest.scrollAssignments = [];
  const { container, root } = await mountChat({
    initialMessages: [{ id: 'restored', sender: 'bot', type: 'text', content: '待确认的脚本', timestamp: 1 }],
  });
  try {
    assert.ok(find(container, (node) => node.attributes?.['data-message'] === 'restored'));
    assert.equal(globalThis.__chatTest.scrollAssignments.at(-1)?.hasMessages, true);
  } finally {
    await act(async () => root.unmount());
  }
});

test('mounted Chat wires stop to flush and persist pending text', async () => {
  const { container, root } = await mountChat();
  await emit({ type: 'TEXT_MESSAGE_START', role: 'assistant' });
  await emit({ type: 'TEXT_MESSAGE_CONTENT', delta: 'partial' });
  const stop = find(container, (node) => node.attributes?.['data-test'] === 'stop');

  await act(async () => Simulate.click(stop));

  const sessionManager = globalThis.__chatTest.sessionManager;
  assert.equal(sessionManager.saved.messages[0].content, 'partial');
  await act(async () => root.unmount());
});

test('mounted Chat clear and unmount cancel pending writes', async () => {
  const scheduled = new Map();
  let nextFrameId = 0;
  const originalRequestAnimationFrame = globalThis.requestAnimationFrame;
  const originalCancelAnimationFrame = globalThis.cancelAnimationFrame;
  globalThis.requestAnimationFrame = (callback) => {
    const id = ++nextFrameId;
    scheduled.set(id, callback);
    return id;
  };
  globalThis.cancelAnimationFrame = (id) => scheduled.delete(id);
  const { container, root } = await mountChat({
    showClearButton: true,
  });
  await emit({ type: 'TEXT_MESSAGE_START', role: 'assistant' });
  await emit({ type: 'TEXT_MESSAGE_CONTENT', delta: 'stale' });
  assert.equal(scheduled.size, 1);
  const clear = find(container, (node) => node.attributes?.title === '清除对话');
  await act(async () => Simulate.click(clear));
  const confirm = find(container, (node) => node.attributes?.['data-test'] === 'confirm-clear');
  await act(async () => Simulate.click(confirm));
  assert.equal(scheduled.size, 0);
  assert.equal(find(container, (node) => node.attributes?.['data-message']), null);
  const clearedSession = globalThis.__chatTest.sessionManager.getSession();
  const clearSaveCount = globalThis.__chatTest.sessionManager.saveCount || 0;
  await new Promise((resolve) => setTimeout(resolve, 20));
  assert.deepEqual(clearedSession.messages, []);
  assert.equal(globalThis.__chatTest.sessionManager.saveCount || 0, clearSaveCount);

  await emit({ type: 'TEXT_MESSAGE_START', role: 'assistant' });
  await emit({ type: 'TEXT_MESSAGE_CONTENT', delta: 'unmounted' });
  assert.equal(scheduled.size, 1);
  const unmountedSession = globalThis.__chatTest.sessionManager.getSession();
  const unmountSaveCount = globalThis.__chatTest.sessionManager.saveCount || 0;
  await act(async () => root.unmount());
  assert.equal(scheduled.size, 0);
  await new Promise((resolve) => setTimeout(resolve, 20));
  assert.equal(container.childNodes.length, 0);
  assert.equal(unmountedSession.messages[0].content, '');
  assert.equal(globalThis.__chatTest.sessionManager.saveCount || 0, unmountSaveCount);
  globalThis.requestAnimationFrame = originalRequestAnimationFrame;
  globalThis.cancelAnimationFrame = originalCancelAnimationFrame;
});

test('Chat 自动滚动只写消息区 scrollTop，源码不再调用 scrollIntoView', () => {
  const source = fs.readFileSync(sourcePath, 'utf8');
  assert.match(source, /const scroller = messagesScrollerRef\.current;/);
  assert.match(source, /scroller\.scrollTop\s*=\s*scroller\.scrollHeight/);
  assert.doesNotMatch(source, /scrollIntoView\s*\(/);
});

test('mounted Chat pins the transcript with the message scroller and does not scrollIntoView', async () => {
  globalThis.__chatTest.scrolls = 0;
  globalThis.__chatTest.scrollIntoViews = 0;
  globalThis.__chatTest.scrollAssignments = [];
  const { root } = await mountChat({ streamingTextBatching: false });
  await emit({ type: 'TEXT_MESSAGE_START', role: 'assistant' });
  await emit({ type: 'TEXT_MESSAGE_CONTENT', delta: 'tail' });

  assert.equal(globalThis.__chatTest.scrollIntoViews, 0);
  assert.ok(globalThis.__chatTest.scrollAssignments.length >= 1);
  for (const assignment of globalThis.__chatTest.scrollAssignments) {
    assert.equal(assignment.top, assignment.height);
    assert.equal(assignment.height, 640);
    assert.match(assignment.className, /\boverflow-y-auto\b/);
  }
  await act(async () => root.unmount());
});

test('mounted Chat honors the rollback prop and auto-scrolls every immediate delta', async () => {
  globalThis.__chatTest.scrolls = 0;
  const { root } = await mountChat({ streamingTextBatching: false });
  const scrollsAfterMount = globalThis.__chatTest.scrolls;
  await emit({ type: 'TEXT_MESSAGE_START', role: 'assistant' });
  await emit({ type: 'TEXT_MESSAGE_CONTENT', delta: 'a' });
  await emit({ type: 'TEXT_MESSAGE_CONTENT', delta: 'b' });

  const sessionManager = globalThis.__chatTest.sessionManager;
  assert.equal(sessionManager.getSession().messages[0].content, 'ab');
  assert.ok(globalThis.__chatTest.scrolls >= scrollsAfterMount + 2);
  await act(async () => root.unmount());
});

test('mounted Chat auto-scrolls only after the default batched frame commits', async () => {
  globalThis.__chatTest.scrolls = 0;
  const { root } = await mountChat();
  await emit({ type: 'TEXT_MESSAGE_START', role: 'assistant' });
  const scrollsAfterStart = globalThis.__chatTest.scrolls;
  await emit({ type: 'TEXT_MESSAGE_CONTENT', delta: 'batched' });

  assert.equal(globalThis.__chatTest.scrolls, scrollsAfterStart);
  await act(async () => new Promise((resolve) => setTimeout(resolve, 20)));
  assert.equal(globalThis.__chatTest.sessionManager.getSession().messages[0].content, 'batched');
  assert.equal(globalThis.__chatTest.scrolls, scrollsAfterStart + 1);
  await act(async () => root.unmount());
});

test('mounted Chat network-error and completion callbacks flush pending text', async () => {
  const errors = [];
  const { container, root } = await mountChat({
    sseUrl: 'https://example.test/chat',
    onError: (error) => errors.push(error.message),
  });
  const submit = find(container, (node) => node.attributes?.['data-test'] === 'submit');
  await act(async () => Simulate.click(submit));
  await emit({ type: 'TEXT_MESSAGE_START', role: 'assistant' });
  await emit({ type: 'TEXT_MESSAGE_CONTENT', delta: 'partial' });

  const originalConsoleError = console.error;
  console.error = () => {};
  try {
    await act(async () => globalThis.__chatTest.streamRun.onError(new Error('network')));
  } finally {
    console.error = originalConsoleError;
  }
  assert.deepEqual(errors, ['network']);
  assert.match(globalThis.__chatTest.sessionManager.saved.messages[1].content, /^partial/);
  assert.match(globalThis.__chatTest.sessionManager.saved.messages[1].content, /连接中断/);

  await emit({ type: 'TEXT_MESSAGE_CONTENT', delta: '-complete' });
  await act(async () => globalThis.__chatTest.streamRun.onComplete());
  const completed = globalThis.__chatTest.sessionManager.saved.messages[1].content;
  assert.match(completed, /^partial/);
  assert.match(completed, /-complete$/);
  assert.equal(completed.split('连接中断').length - 1, 1);
  await act(async () => root.unmount());
});

test('transport EOF without a terminal event keeps partial text and marks interruption', async () => {
  const { container, root } = await mountChat({ sseUrl: 'https://example.test/chat' });
  try {
    const submit = find(container, node => node.attributes?.['data-test'] === 'submit');
    await act(async () => Simulate.click(submit));
    await emit({ type: 'TEXT_MESSAGE_START', role: 'assistant' });
    await emit({ type: 'TEXT_MESSAGE_CONTENT', delta: 'incomplete answer' });
    await act(async () => globalThis.__chatTest.streamRun.onComplete());
    const text = globalThis.__chatTest.sessionManager.saved.messages[1].content;
    assert.match(text, /^incomplete answer/);
    assert.match(text, /连接中断/);
  } finally { await act(async () => root.unmount()); }
});


const sendCustomEvent = async (name, value) => {
  const frame = 'data: ' + JSON.stringify({ type: 'CUSTOM', name, value }) + '\n\n';
  await act(async () => globalThis.__chatTest.streamRun.onChunk(new TextEncoder().encode(frame)));
};

test('the chat request forwards all selected keys and keeps the legacy scalar', async () => {
  const { root, container } = await mountChat({
    sseUrl: 'https://example.test/chat',
    customData: { choice_options: ['from custom data'] },
  });
  const originalFetch = globalThis.fetch;
  const payloads = [];
  globalThis.fetch = async (_url, init) => {
    payloads.push(JSON.parse(init.body));
    return new Response(null);
  };
  try {
    const submit = find(container, node => node.attributes?.['data-test'] === 'submit');
    await act(async () => Simulate.click(submit));
    await globalThis.__chatTest.streamRun.request();
    assert.equal(payloads[0].choice_options, undefined);

    await sendCustomEvent('user_choice_request', {
      choice_id: 'targets',
      purpose: 'job_target',
      title: '请选择本次作业的执行目标。',
      multiple: true,
      options: ['节点 A', '节点 B'],
    });
    await emit({ type: 'RUN_FINISHED' });
    const select = find(container, node => node.attributes?.['data-test'] === 'submit-multiple');
    assert.ok(select);
    await act(async () => Simulate.click(select));
    await globalThis.__chatTest.streamRun.request();
    assert.equal(payloads[1].choice_id, 'targets');
    assert.equal(payloads[1].choice_option, '节点 A');
    assert.deepEqual(payloads[1].choice_options, ['节点 A', '节点 B']);
  } finally {
    globalThis.fetch = originalFetch;
    await act(async () => root.unmount());
  }
});

test('the composer keeps the current phase visible and waits for a real job number', async () => {
  const { root, container } = await mountChat({ sseUrl: 'https://example.test/chat' });
  const phase = () => find(container, node => node.attributes?.['data-chat-turn-status']);
  const phaseName = () => phase()?.attributes['data-chat-turn-status'];
  try {
    const submit = find(container, node => node.attributes?.['data-test'] === 'submit');
    await act(async () => Simulate.click(submit));
    assert.equal(phaseName(), 'working');
    assert.equal(phase().parentNode.attributes['data-chat-composer-status'], 'true');

    await sendCustomEvent('user_choice_request', {
      choice_id: 'confirm',
      purpose: 'job_confirmation',
      title: '执行这次作业？',
      options: ['确认执行', '取消'],
    });
    await emit({ type: 'RUN_FINISHED' });
    assert.equal(phaseName(), 'awaiting_confirmation');
    const confirm = find(container, node => node.attributes?.['data-test'] === '确认执行');
    assert.ok(confirm);
    await act(async () => Simulate.click(confirm));
    assert.equal(phaseName(), 'submitting_job');
    await act(async () => globalThis.__chatTest.streamRun.onAccepted());
    await emit({ type: 'RUN_STARTED' });
    await emit({ type: 'TEXT_MESSAGE_START', role: 'assistant' });
    await emit({ type: 'TEXT_MESSAGE_CONTENT', delta: '作业 #999 已下发。' });
    assert.equal(phaseName(), 'submitting_job');
    await sendCustomEvent('job_submitted', { task_id: 0 });
    assert.equal(phaseName(), 'submitting_job');
    await sendCustomEvent('job_submitted', { task_id: 41 });
    assert.equal(phaseName(), 'waiting_for_job');
    assert.ok(find(phase(), node => String(node.nodeValue ?? node.textContent ?? '').includes('#41')));
    await sendCustomEvent('job_task_outcome', { task_id: 41, status: 'verified' });
    assert.equal(phaseName(), 'checking_result');
    await emit({ type: 'RUN_FINISHED' });
    assert.equal(phase(), null);
  } finally {
    await act(async () => root.unmount());
  }
});

test('records the job task outcome independently of the stream and response text', async () => {
  const { root, container } = await mountChat({ sseUrl: 'https://example.test/chat' });
  try {
    const submit = find(container, node => node.attributes?.['data-test'] === 'submit');
    await act(async () => Simulate.click(submit));
    const outcome = { status: 'verification_failed', task_id: 87, reason: '核验失败' };
    await sendCustomEvent('job_task_outcome', outcome);
    await emit({ type: 'TEXT_MESSAGE_CONTENT', delta: '已执行，但未通过核验。' });
    await emit({ type: 'RUN_FINISHED' });

    const assistant = globalThis.__chatTest.sessionManager.saved.messages.find(message => message.sender === 'bot');
    assert.equal(assistant.content, '已执行，但未通过核验。');
    assert.deepEqual(assistant.metadata.jobTaskOutcome, outcome);
  } finally { await act(async () => root.unmount()); }
});

test('a live follow-up keeps failed checks after its current stage clears for confirmation', async () => {
  const { container, root } = await mountChat({ sseUrl: 'https://example.test/chat' });
  const hasText = (label) => Boolean(find(container, node => String(node.textContent || node.nodeValue || '').includes(label)));
  const activity = (stage, stepIndex = 1) =>
    sendCustomEvent('planned_execution_activity', { step_index: stepIndex, task_id: 18, activity: stage });
  try {
    const submit = find(container, node => node.attributes?.['data-test'] === 'submit');
    await act(async () => Simulate.click(submit));
    await emit({ type: 'TEXT_MESSAGE_START', role: 'assistant' });
    await emit({ type: 'TEXT_MESSAGE_CONTENT', delta: '已收到检查结果' });
    await sendCustomEvent('planned_execution_step', { phase: 'start', step_index: 1, total_steps: 2, objective: '应用检查结果' });
    await activity('drafting', 2);
    assert.equal(hasText('起草后续脚本'), false);
    await activity('drafting');
    assert.ok(hasText('正在根据作业 #18 的结果起草后续脚本'));
    assert.ok(hasText('已用时 0 秒'));
    await act(async () => new Promise(resolve => setTimeout(resolve, 1100)));
    assert.ok(hasText('已用时 1 秒'));
    await activity('drafting');
    assert.ok(hasText('已用时 1 秒'));
    const firstFailure = { task_id: 18, attempt: 1, stage: 'validation', reason: '缺少服务状态核验。' };
    const secondFailure = { task_id: 18, attempt: 2, stage: 'reviewing', reason: '核验结果没有影响脚本退出状态。' };
    const storedFailures = () => globalThis.__chatTest.sessionManager.saved.messages
      .find(message => message.sender === 'bot')?.metadata?.jobFollowupFailures;
    await sendCustomEvent('job_followup_check_failed', firstFailure);
    assert.deepEqual(storedFailures(), [firstFailure]);
    await activity('reviewing');
    assert.ok(hasText('正在审核作业 #18 的后续脚本'));
    assert.equal(hasText('起草后续脚本'), false);
    await sendCustomEvent('job_followup_check_failed', secondFailure);
    await sendCustomEvent('job_followup_check_failed', firstFailure);
    await sendCustomEvent('user_choice_request', { choice_id: 'next', title: '执行后续脚本？', options: ['确认', '取消'] });
    assert.equal(hasText('正在审核'), false);
    assert.equal(hasText('已用时'), false);
    assert.deepEqual(storedFailures(), [firstFailure, secondFailure]);
  } finally { await act(async () => root.unmount()); }
});

for (const terminal of ['RUN_FINISHED', 'RUN_ERROR', 'stop', 'end']) {
  test('live activity clears on ' + terminal, async () => {
    const { container, root } = await mountChat({ sseUrl: 'https://example.test/chat' });

    const timer = () => find(container, node => node.attributes?.role === 'timer');
    try {
      const submit = find(container, node => node.attributes?.['data-test'] === 'submit');
      await act(async () => Simulate.click(submit));
      await emit({ type: 'TEXT_MESSAGE_START', role: 'assistant' });
      const step = { step_index: 1, total_steps: 1, objective: '检查后续脚本' };
      await sendCustomEvent('planned_execution_step', { ...step, phase: 'start' });
      const progress = { step_index: 1, task_id: 87, activity: 'revising' };
      await sendCustomEvent('planned_execution_activity', progress);
      assert.ok(timer());
      if (terminal === 'end') {
        await sendCustomEvent('planned_execution_step', { ...step, phase: 'end' });
        await sendCustomEvent('planned_execution_activity', progress);
      } else if (terminal === 'stop') {
        const stop = find(container, node => node.attributes?.['data-test'] === 'stop');
        await act(async () => Simulate.click(stop));
      } else {
        await emit({ type: terminal, message: '流已结束' });
      }
      assert.equal(timer(), null);
    } finally { await act(async () => root.unmount()); }
  });
}
