import { afterEach, describe, expect, it, vi } from 'vitest';

import {
  CONSOLE_ACTIVITY_EVENTS,
  HEARTBEAT_INTERVAL_MS,
  bindConsoleActivity,
  createConsoleIdleClock,
} from '@/utils/consoleIdleClock';

interface Timer {
  at: number;
  run: () => void;
  cancelled: boolean;
}

const startSeconds = 1_700_000_000;

const harness = () => {
  let now = startSeconds * 1000;
  const timers: Timer[] = [];
  const heartbeats: number[] = [];
  const probes: number[] = [];
  let heartbeatDeadline = startSeconds + 7200;
  let probeDeadline: number | null = startSeconds + 10;
  let probeError: Error | null = null;

  const schedule = (delayMs: number, run: () => void) => {
    const timer: Timer = { at: now + delayMs, run, cancelled: false };
    timers.push(timer);
    return () => {
      timer.cancelled = true;
    };
  };

  const advance = (ms: number) => {
    now += ms;
    const due = timers
      .filter((timer) => !timer.cancelled && timer.at <= now)
      .sort((left, right) => left.at - right.at);
    due.forEach((timer) => {
      timer.cancelled = true;
      timer.run();
    });
  };

  const clock = createConsoleIdleClock({
    now: () => now,
    schedule,
    sendHeartbeat: async () => {
      heartbeats.push(now);
      return heartbeatDeadline;
    },
    readDeadline: async () => {
      probes.push(now);
      if (probeError) {
        throw probeError;
      }
      return probeDeadline;
    },
  });

  return {
    clock,
    advance,
    heartbeats,
    probes,
    setHeartbeatDeadline: (seconds: number) => {
      heartbeatDeadline = seconds;
    },
    setProbeDeadline: (seconds: number | null) => {
      probeDeadline = seconds;
    },
    failProbe: () => {
      probeError = new Error('unauthorized');
    },
  };
};

const settle = async () => {
  await Promise.resolve();
  await Promise.resolve();
  await Promise.resolve();
};

describe('console idle clock', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('probes when the wall clock reaches the login deadline and keeps a later one', async () => {
    const { clock, advance, probes, heartbeats, setProbeDeadline } = harness();
    clock.start(startSeconds + 10);
    advance(9_000);
    expect(probes).toEqual([]);

    setProbeDeadline(startSeconds + 40);
    advance(1_000);
    await settle();
    expect(probes).toHaveLength(1);
    expect(heartbeats).toEqual([]);

    advance(20_000);
    expect(probes).toHaveLength(1);
    advance(10_000);
    await settle();
    expect(probes).toHaveLength(2);
    clock.stop();
  });

  it('probes once more when the deadline is not later and then keeps activity', async () => {
    const { clock, advance, probes, heartbeats, setProbeDeadline } = harness();
    clock.start(startSeconds + 5);
    setProbeDeadline(startSeconds + 5);
    advance(5_000);
    await settle();
    expect(probes).toHaveLength(1);

    advance(1_000);
    await settle();
    expect(probes).toHaveLength(2);

    advance(5_000);
    await settle();
    expect(probes).toHaveLength(2);

    clock.noteActivity();
    await settle();
    expect(heartbeats).toHaveLength(1);
    clock.stop();
  });

  it('stops after a failed probe and does not send another heartbeat', async () => {
    const { clock, advance, probes, heartbeats, failProbe } = harness();
    clock.start(startSeconds + 5);
    failProbe();
    advance(5_000);
    await settle();
    expect(probes).toHaveLength(1);

    clock.noteActivity();
    advance(HEARTBEAT_INTERVAL_MS);
    await settle();
    expect(heartbeats).toEqual([]);
    expect(probes).toHaveLength(1);
  });

  it('sends a heartbeat on activity and at most one more per minute', async () => {
    const { clock, advance, heartbeats, setHeartbeatDeadline } = harness();
    clock.start(startSeconds + 3600);
    clock.noteActivity();
    clock.noteActivity();
    await settle();
    expect(heartbeats).toHaveLength(1);

    setHeartbeatDeadline(startSeconds + 7200);
    advance(HEARTBEAT_INTERVAL_MS - 1);
    expect(heartbeats).toHaveLength(1);
    advance(1);
    await settle();
    expect(heartbeats).toHaveLength(2);

    advance(3_600_000);
    expect(heartbeats).toHaveLength(2);
    clock.stop();
  });

  it('moves the local deadline to the heartbeat result', async () => {
    const { clock, advance, probes, setHeartbeatDeadline } = harness();
    clock.start(startSeconds + 30);
    setHeartbeatDeadline(startSeconds + 90);
    clock.noteActivity();
    await settle();

    advance(30_000);
    expect(probes).toEqual([]);
    advance(60_000);
    await settle();
    expect(probes).toHaveLength(1);
    clock.stop();
  });

  it('treats pointer, key, scroll, and wheel as activity', () => {
    const note = vi.fn();
    const unbind = bindConsoleActivity(note);
    CONSOLE_ACTIVITY_EVENTS.forEach((name) => {
      window.dispatchEvent(new Event(name));
    });
    window.dispatchEvent(new Event('mousemove'));
    unbind();
    window.dispatchEvent(new Event('pointerdown'));

    expect(CONSOLE_ACTIVITY_EVENTS).toEqual(['pointerdown', 'keydown', 'scroll', 'wheel']);
    expect(note).toHaveBeenCalledTimes(CONSOLE_ACTIVITY_EVENTS.length);
  });
});
