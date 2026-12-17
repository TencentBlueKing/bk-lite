import { Socket, createConnection } from "node:net";
import { createInterface } from "node:readline";

export function connect() {
  const socket = process.platform === "win32"
    ? createConnection(process.env.OPSPILOT_PIPE!)
    : new Socket({ fd: Number(process.env.OPSPILOT_FD), readable: true, writable: true });
  const lines = createInterface({ input: socket, crlfDelay: Infinity })[Symbol.asyncIterator]();
  let sequence = 0;

  async function* request(type: string, payload: unknown) {
    const id = ++sequence;
    socket.write(JSON.stringify({ type, id, payload }) + "\n");
    while (true) {
      const line = await lines.next();
      if (line.done) throw new Error("OpsPilot host disconnected");
      const frame = JSON.parse(line.value);
      if (frame.id !== id || frame.error) throw new Error("OpsPilot host rejected request");
      if (frame.done) return;
      yield frame.data;
    }
  }

  async function call(type: string, payload: unknown) {
    let result;
    for await (const value of request(type, payload)) result = value;
    return result;
  }

  return { call, request, close: () => socket.destroy() };
}

export type Bridge = ReturnType<typeof connect>;
