import { getBlocks, getIndexStatus, type BlockRow, type IndexStatus } from "./db";

/** Polls `read` until `accept` passes. Throws with the last value's shape on timeout. */
export async function poll<T>(
  description: string,
  read: () => Promise<T>,
  accept: (value: T) => boolean,
  timeoutMs = 30_000,
): Promise<T> {
  const deadline = Date.now() + timeoutMs;
  let last: T | undefined;
  for (;;) {
    last = await read();
    if (accept(last)) return last;
    if (Date.now() > deadline) {
      throw new Error(`Timed out waiting for ${description}`);
    }
    await new Promise((resolve) => setTimeout(resolve, 400));
  }
}

/** The collab server projected the page and a block with this text exists. */
export function waitForBlockText(
  pageId: string,
  text: string,
  timeoutMs?: number,
): Promise<BlockRow[]> {
  return poll(
    `block text "${text.slice(0, 30)}" in the projection`,
    () => getBlocks(pageId),
    (blocks) => blocks.some((b) => b.text.includes(text)),
    timeoutMs,
  );
}

/** The ARQ worker embedded the latest projection of the page. */
export function waitForIndexed(pageId: string, timeoutMs = 90_000): Promise<IndexStatus> {
  return poll(
    "the ARQ worker to index the page",
    () => getIndexStatus(pageId),
    (status): status is IndexStatus =>
      status !== null &&
      status.status === "indexed" &&
      (status.indexed_revision ?? -1) >= status.projected_revision,
    timeoutMs,
  ) as Promise<IndexStatus>;
}
