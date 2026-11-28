import type { ChatStreamEvent } from "./api";

type Frame = {
  event: string;
  data: string;
};

export class SseParser {
  private buffer = "";
  private fallbackEvent = "message";

  feed(text: string): Frame[] {
    this.buffer += text;
    const frames: Frame[] = [];
    while (true) {
      const boundary = /\r?\n\r?\n/.exec(this.buffer);
      if (!boundary || boundary.index === undefined) {
        break;
      }
      const raw = this.buffer.slice(0, boundary.index);
      this.buffer = this.buffer.slice(
        boundary.index + boundary[0].length,
      );
      const frame = this.parseFrame(raw);
      if (frame) {
        frames.push(frame);
      }
    }
    return frames;
  }

  finish(): Frame[] {
    if (!this.buffer.trim()) {
      this.buffer = "";
      return [];
    }
    const raw = this.buffer;
    this.buffer = "";
    const frame = this.parseFrame(raw);
    return frame ? [frame] : [];
  }

  private parseFrame(raw: string): Frame | null {
    let event = this.fallbackEvent;
    const data: string[] = [];
    for (const line of raw.split(/\r?\n/)) {
      if (!line || line.startsWith(":")) {
        continue;
      }
      const separator = line.indexOf(":");
      const field = separator < 0 ? line : line.slice(0, separator);
      let value = separator < 0 ? "" : line.slice(separator + 1);
      if (value.startsWith(" ")) {
        value = value.slice(1);
      }
      if (field === "event" && value) {
        event = value;
      } else if (field === "data") {
        data.push(value);
      }
    }
    if (!data.length) {
      return null;
    }
    return { event, data: data.join("\n") };
  }
}

export async function consumeChatStream(
  response: Response,
  onEvent: (event: ChatStreamEvent) => void,
): Promise<void> {
  if (!response.body) {
    throw new Error("浏览器没有收到可读取的响应流");
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder("utf-8");
  const parser = new SseParser();
  const deliver = (frames: Frame[]) => {
    for (const frame of frames) {
      let parsed: unknown;
      try {
        parsed = JSON.parse(frame.data);
      } catch {
        throw new Error("服务端流式事件格式无效");
      }
      if (
        !parsed ||
        typeof parsed !== "object" ||
        !("type" in parsed) ||
        typeof parsed.type !== "string"
      ) {
        throw new Error("服务端流式事件缺少类型");
      }
      const event = parsed as ChatStreamEvent;
      if (frame.event !== event.type) {
        throw new Error("服务端流式事件名与内容不一致");
      }
      onEvent(event);
    }
  };

  while (true) {
    const { value, done } = await reader.read();
    if (done) {
      break;
    }
    deliver(parser.feed(decoder.decode(value, { stream: true })));
  }
  deliver(parser.feed(decoder.decode()));
  deliver(parser.finish());
}
