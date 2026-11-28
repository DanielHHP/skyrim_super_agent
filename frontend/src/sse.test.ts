import { describe, expect, it } from "vitest";

import type { ChatStreamEvent } from "./api";
import { SseParser, consumeChatStream } from "./sse";

describe("chat SSE parser", () => {
  it("handles CRLF, comments, multiple data lines and packed events", () => {
    const parser = new SseParser();
    const frames = parser.feed(
      [
        ": keep-alive",
        "event: output",
        'data: {"type":"output","session_id":"s",',
        'data: "run_id":"r","sequence":3,"data":{"text":"学"}}',
        "",
        "event: finished",
        'data: {"type":"finished","session_id":"s","run_id":"r","sequence":4,"data":{"saved":true}}',
        "",
        "",
      ].join("\r\n"),
    );
    expect(frames).toHaveLength(2);
    expect(JSON.parse(frames[0].data)).toMatchObject({
      type: "output",
      data: { text: "学" },
    });
    expect(frames[1].event).toBe("finished");
  });

  it("decodes a Chinese character split across byte chunks", async () => {
    const text =
      'event: output\ndata: {"type":"output","session_id":"s","run_id":"r","sequence":1,"data":{"text":"学","truncated":false}}\n\n';
    const bytes = new TextEncoder().encode(text);
    const split = bytes.indexOf(0xe5) + 1;
    const chunks = [bytes.slice(0, split), bytes.slice(split)];
    let index = 0;
    const response = {
      body: {
        getReader: () => ({
          read: async () => {
            if (index >= chunks.length) {
              return { done: true, value: undefined };
            }
            const value = chunks[index];
            index += 1;
            return { done: false, value };
          },
        }),
      },
    } as unknown as Response;
    const received: ChatStreamEvent[] = [];

    await consumeChatStream(response, (event) => received.push(event));

    expect(received).toHaveLength(1);
    expect(received[0].data.text).toBe("学");
  });

  it("flushes a final event even without a trailing blank line", () => {
    const parser = new SseParser();
    parser.feed(
      'event: error\ndata: {"type":"error","session_id":"s","run_id":"r","sequence":2,"data":{"message":"x"}}',
    );
    const frames = parser.finish();
    expect(frames).toHaveLength(1);
    expect(frames[0].event).toBe("error");
  });
});
