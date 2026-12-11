export const HEARTBEAT_INTERVAL_MS = 60_000;

export const CONSOLE_ACTIVITY_EVENTS = ['pointerdown', 'keydown', 'scroll', 'wheel'] as const;

type Cancel = () => void;

type Schedule = (delayMs: number, run: () => void) => Cancel;

interface ConsoleIdleClockOptions {
  now: () => number;
  schedule: Schedule;
  sendHeartbeat: () => Promise<number | null>;
  readDeadline: () => Promise<number | null>;
  listenWake?: (wake: () => void) => Cancel;
}

export interface ConsoleIdleClock {
  start: (deadlineSeconds: number) => void;
  stop: () => void;
  noteActivity: () => void;
}

export const createConsoleIdleClock = ({
  now,
  schedule,
  sendHeartbeat,
  readDeadline,
  listenWake,
}: ConsoleIdleClockOptions): ConsoleIdleClock => {
  let stopped = true;
  let deadlineSeconds = 0;
  let probeFollowUpUsed = false;
  let lastHeartbeatAt = 0;
  let probing = false;
  let cancelDeadline: Cancel | undefined;
  let cancelTrailing: Cancel | undefined;
  let cancelWake: Cancel | undefined;

  const clearTimers = () => {
    cancelDeadline?.();
    cancelTrailing?.();
    cancelDeadline = undefined;
    cancelTrailing = undefined;
  };

  const arm = (seconds: number) => {
    if (stopped) {
      return;
    }
    probeFollowUpUsed = false;
    deadlineSeconds = seconds;
    cancelDeadline?.();
    const delay = Math.max(0, seconds * 1000 - now());
    cancelDeadline = schedule(delay, () => {
      cancelDeadline = undefined;
      if (stopped) {
        return;
      }
      if (now() + 50 < deadlineSeconds * 1000) {
        arm(deadlineSeconds);
        return;
      }
      void probe();
    });
  };

  const probe = async () => {
    if (stopped || probing) {
      return;
    }
    probing = true;
    try {
      const next = await readDeadline();
      if (stopped) {
        return;
      }
      if (next == null) {
        stop();
        return;
      }
      if (next * 1000 > now()) {
        arm(next);
        return;
      }
      if (probeFollowUpUsed) {
        cancelDeadline?.();
        cancelDeadline = undefined;
        return;
      }
      probeFollowUpUsed = true;
      cancelDeadline?.();
      cancelDeadline = schedule(1000, () => {
        cancelDeadline = undefined;
        void probe();
      });
    } catch {
      stop();
    } finally {
      probing = false;
    }
  };

  const flushHeartbeat = async () => {
    if (stopped) {
      return;
    }
    if (lastHeartbeatAt !== 0 && now() - lastHeartbeatAt < HEARTBEAT_INTERVAL_MS) {
      return;
    }
    lastHeartbeatAt = now();
    try {
      const next = await sendHeartbeat();
      if (stopped || next == null) {
        return;
      }
      arm(next);
    } catch {
      return;
    }
  };

  const noteActivity = () => {
    if (stopped) {
      return;
    }
    const elapsed = now() - lastHeartbeatAt;
    if (lastHeartbeatAt !== 0 && elapsed < HEARTBEAT_INTERVAL_MS) {
      if (cancelTrailing) {
        return;
      }
      cancelTrailing = schedule(HEARTBEAT_INTERVAL_MS - elapsed, () => {
        cancelTrailing = undefined;
        void flushHeartbeat();
      });
      return;
    }
    void flushHeartbeat();
  };

  const start = (seconds: number) => {
    stop();
    stopped = false;
    lastHeartbeatAt = 0;
    arm(seconds);
    cancelWake = listenWake?.(() => {
      if (stopped) {
        return;
      }
      if (now() + 50 >= deadlineSeconds * 1000) {
        void probe();
      }
    });
  };

  const stop = () => {
    stopped = true;
    clearTimers();
    cancelWake?.();
    cancelWake = undefined;
  };

  return { start, stop, noteActivity };
};

export const bindConsoleActivity = (
  note: () => void,
  target: EventTarget = window,
): Cancel => {
  const listener = () => note();
  CONSOLE_ACTIVITY_EVENTS.forEach((name) => {
    target.addEventListener(name, listener, { capture: true, passive: true });
  });
  return () => {
    CONSOLE_ACTIVITY_EVENTS.forEach((name) => {
      target.removeEventListener(name, listener, true);
    });
  };
};
