export interface SseFrame {
  event: string;
  id?: string;
  data: string;
}

/**
 * Incrementally parses Server-Sent Event frames from a UTF-8 ReadableStream,
 * handling arbitrary chunk splits, CRLF/LF line endings, and multi-line data fields.
 */
export async function* iterateSseFrames(
  stream: ReadableStream<Uint8Array>,
  signal?: AbortSignal
): AsyncGenerator<SseFrame> {
  const reader = stream.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";

  try {
    while (true) {
      if (signal?.aborted) {
        break;
      }
      const { value, done } = await reader.read();
      if (done) {
        break;
      }
      buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");

      let sepIndex = buffer.indexOf("\n\n");
      while (sepIndex !== -1) {
        const rawBlock = buffer.slice(0, sepIndex);
        buffer = buffer.slice(sepIndex + 2);
        const frame = parseSseBlock(rawBlock);
        if (frame !== null) {
          yield frame;
        }
        sepIndex = buffer.indexOf("\n\n");
      }
    }

    buffer += decoder.decode().replace(/\r\n/g, "\n");
    const trailing = parseSseBlock(buffer);
    if (trailing !== null) {
      yield trailing;
    }
  } finally {
    try {
      await reader.cancel();
    } catch {
      // Ignore cancel errors on already-closed streams
    }
    reader.releaseLock();
  }
}

export function parseSseBlock(rawBlock: string): SseFrame | null {
  const trimmed = rawBlock.trim();
  if (!trimmed) {
    return null;
  }

  let eventName = "message";
  let eventId: string | undefined;
  const dataLines: string[] = [];

  for (const line of rawBlock.split("\n")) {
    if (!line || line.startsWith(":")) {
      continue;
    }
    const colonIdx = line.indexOf(":");
    const field = colonIdx === -1 ? line : line.slice(0, colonIdx);
    let val = colonIdx === -1 ? "" : line.slice(colonIdx + 1);
    if (val.startsWith(" ")) {
      val = val.slice(1);
    }

    if (field === "event") {
      eventName = val;
    } else if (field === "id") {
      eventId = val;
    } else if (field === "data") {
      dataLines.push(val);
    }
  }

  if (dataLines.length === 0) {
    return null;
  }

  const frame: SseFrame = {
    event: eventName,
    data: dataLines.join("\n"),
  };
  if (eventId !== undefined) {
    frame.id = eventId;
  }
  return frame;
}
