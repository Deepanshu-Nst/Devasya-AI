/** Binary frame header of server -> client audio (contract section 7). */
export const HEADER_SIZE = 12;
const MAGIC_0 = 0x44; // "D"
const MAGIC_1 = 0x56; // "V"
const VERSION = 1;
const KIND_TTS_PCM = 1;

export interface AudioFrame {
  turnId: number;
  seq: number;
  /** Mono PCM16LE samples converted to floats in [-1, 1). */
  samples: Float32Array<ArrayBuffer>;
}

/** Returns null for anything that is not a well-formed TTS frame (never throws). */
export function parseAudioFrame(data: ArrayBuffer): AudioFrame | null {
  if (data.byteLength < HEADER_SIZE) return null;
  const view = new DataView(data);
  if (
    view.getUint8(0) !== MAGIC_0 ||
    view.getUint8(1) !== MAGIC_1 ||
    view.getUint8(2) !== VERSION ||
    view.getUint8(3) !== KIND_TTS_PCM
  ) {
    return null;
  }
  const bytes = data.byteLength - HEADER_SIZE;
  const count = Math.floor(bytes / 2);
  const samples = new Float32Array(count);
  for (let i = 0; i < count; i += 1) {
    samples[i] = view.getInt16(HEADER_SIZE + i * 2, true) / 0x8000;
  }
  return { turnId: view.getUint32(4, false), seq: view.getUint32(8, false), samples };
}

/** Builds a frame; used by tests and the in-browser fake server. */
export function buildAudioFrame(turnId: number, seq: number, pcm: Int16Array): ArrayBuffer {
  const out = new ArrayBuffer(HEADER_SIZE + pcm.length * 2);
  const view = new DataView(out);
  view.setUint8(0, MAGIC_0);
  view.setUint8(1, MAGIC_1);
  view.setUint8(2, VERSION);
  view.setUint8(3, KIND_TTS_PCM);
  view.setUint32(4, turnId, false);
  view.setUint32(8, seq, false);
  for (let i = 0; i < pcm.length; i += 1) view.setInt16(HEADER_SIZE + i * 2, pcm[i] ?? 0, true);
  return out;
}
