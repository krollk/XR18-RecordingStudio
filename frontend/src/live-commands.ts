type Socket = Pick<WebSocket, "readyState" | "send" | "close">;
type Pending = {
  resolve: (value: unknown) => void;
  reject: (error: Error) => void;
  timer: ReturnType<typeof setTimeout>;
};

// Reuse the established meter connection: transport changes must not wait for
// another DNS lookup/TCP connection. Never replay a command after disconnect.
export class LiveCommands {
  private socket: Socket | null = null;
  private pending = new Map<string, Pending>();
  private sequence = 0;
  private timeout: number;

  constructor(timeout = 5000) {
    this.timeout = timeout;
  }

  attach(socket: Socket) {
    this.disconnect(this.socket);
    this.socket = socket;
  }

  disconnect(socket: Socket | null) {
    if (socket !== this.socket) return;
    this.socket = null;
    for (const item of this.pending.values()) {
      clearTimeout(item.timer);
      item.reject(
        new Error(
          "Recorder connection lost. Check the transport after reconnecting.",
        ),
      );
    }
    this.pending.clear();
  }

  receive(message: unknown): boolean {
    if (
      !message ||
      typeof message !== "object" ||
      !("type" in message) ||
      message.type !== "command-result"
    )
      return false;
    if (!("id" in message) || typeof message.id !== "string") return true;
    const reply = message as {
      id: string;
      error?: string;
      code?: string;
      result?: unknown;
    };
    const item = this.pending.get(reply.id);
    if (item) {
      clearTimeout(item.timer);
      this.pending.delete(reply.id);
      if (reply.error)
        item.reject(
          Object.assign(new Error(reply.error), { code: reply.code }),
        );
      else item.resolve(reply.result);
    }
    return true;
  }

  send<T>(command: string, payload: unknown): Promise<T> {
    const socket = this.socket;
    if (!socket || socket.readyState !== 1)
      return Promise.reject(
        new Error("Recorder is reconnecting. Try again when connected."),
      );
    const id = String(++this.sequence);
    return new Promise<T>((resolve, reject) => {
      const timer = setTimeout(() => {
        this.pending.delete(id);
        reject(
          new Error(
            "No reply from the recorder. Check the transport after reconnecting.",
          ),
        );
        this.disconnect(socket);
        socket.close();
      }, this.timeout);
      this.pending.set(id, {
        resolve: (value) => resolve(value as T),
        reject,
        timer,
      });
      try {
        socket.send(
          JSON.stringify({ client: "xr18-studio", id, command, payload }),
        );
      } catch (error) {
        clearTimeout(timer);
        this.pending.delete(id);
        reject(error);
      }
    });
  }
}
