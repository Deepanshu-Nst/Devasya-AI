// Pure capture logic shared by the AudioWorklet (capture-processor.js) and the unit tests.
// No DOM, no AudioWorklet globals, no storage: audio only ever leaves through postMessage.

export const TARGET_RATE = 16000;
export const FRAME_MS = 20;
export const FRAME_SAMPLES = (TARGET_RATE * FRAME_MS) / 1000; // 320

/** Box-filter downsampler (averages every input sample into the output sample it covers). */
export class Resampler {
  constructor(inputRate, outputRate = TARGET_RATE) {
    this.ratio = inputRate / outputRate;
    this.acc = 0;
    this.weight = 0;
  }

  /** @param {Float32Array} input @returns {Float32Array} */
  process(input) {
    const out = [];
    for (let i = 0; i < input.length; i += 1) {
      const x = input[i];
      let remaining = 1;
      while (remaining > 1e-9) {
        const take = Math.min(remaining, this.ratio - this.weight);
        this.acc += x * take;
        this.weight += take;
        remaining -= take;
        if (this.weight >= this.ratio - 1e-9) {
          out.push(this.acc / this.ratio);
          this.acc = 0;
          this.weight = 0;
        }
      }
    }
    return Float32Array.from(out);
  }
}

/** Float [-1, 1] to little-endian-ready signed 16-bit samples. */
export function floatToPcm16(input) {
  const out = new Int16Array(input.length);
  for (let i = 0; i < input.length; i += 1) {
    const s = Math.max(-1, Math.min(1, input[i]));
    out[i] = Math.round(s < 0 ? s * 0x8000 : s * 0x7fff);
  }
  return out;
}

export function rmsOf(samples) {
  if (samples.length === 0) return 0;
  let sum = 0;
  for (let i = 0; i < samples.length; i += 1) sum += samples[i] * samples[i];
  return Math.sqrt(sum / samples.length);
}

export function toDb(rms) {
  return rms <= 1e-6 ? -120 : 20 * Math.log10(rms);
}

/** Absolute speech threshold in dBFS for a sensitivity of 0 (least) to 1 (most sensitive). */
export function thresholdDb(sensitivity) {
  const s = Math.max(0, Math.min(1, sensitivity));
  return -28 - s * 24;
}

/** Energy VAD with a noise-floor guard, a start debounce and a hangover. One call per frame. */
export class EnergyVad {
  constructor({ sensitivity = 0.5, startFrames = 6, hangoverFrames = 20 } = {}) {
    this.sensitivity = sensitivity;
    this.startFrames = startFrames;
    this.hangoverFrames = hangoverFrames;
    this.noiseFloorDb = -70;
    this.loud = 0;
    this.quiet = 0;
    this.speaking = false;
  }

  setSensitivity(value) {
    this.sensitivity = Math.max(0, Math.min(1, value));
  }

  reset() {
    this.loud = 0;
    this.quiet = 0;
    this.speaking = false;
  }

  /** @returns {{ speaking: boolean, event: "start" | "end" | null, level: number }} */
  update(frameRms) {
    const db = toDb(frameRms);
    const threshold = Math.max(thresholdDb(this.sensitivity), this.noiseFloorDb + 10);
    const isLoud = db > threshold;
    if (!isLoud) {
      // Follow the floor down quickly and up slowly; speech frames never raise it.
      this.noiseFloorDb = db < this.noiseFloorDb ? db : this.noiseFloorDb * 0.995 + db * 0.005;
    }
    let event = null;
    if (isLoud) {
      this.loud += 1;
      this.quiet = 0;
      if (!this.speaking && this.loud >= this.startFrames) {
        this.speaking = true;
        event = "start";
      }
    } else {
      this.loud = 0;
      if (this.speaking) {
        this.quiet += 1;
        if (this.quiet >= this.hangoverFrames) {
          this.speaking = false;
          this.quiet = 0;
          event = "end";
        }
      }
    }
    const level = Math.max(0, Math.min(1, (db + 60) / 50));
    return { speaking: this.speaking, event, level };
  }
}

/** Turns arbitrary render blocks at the device rate into 20 ms PCM16 frames at 16 kHz. */
export class CaptureCore {
  constructor({ inputRate, sensitivity = 0.5 }) {
    this.resampler = new Resampler(inputRate, TARGET_RATE);
    this.vad = new EnergyVad({ sensitivity });
    this.pending = new Float32Array(0);
  }

  setSensitivity(value) {
    this.vad.setSensitivity(value);
  }

  /** @param {Float32Array} block @returns {Array<{pcm: Int16Array, level: number, speaking: boolean, event: string|null}>} */
  push(block) {
    const down = this.resampler.process(block);
    const merged = new Float32Array(this.pending.length + down.length);
    merged.set(this.pending, 0);
    merged.set(down, this.pending.length);
    const frames = [];
    let offset = 0;
    while (merged.length - offset >= FRAME_SAMPLES) {
      const chunk = merged.subarray(offset, offset + FRAME_SAMPLES);
      offset += FRAME_SAMPLES;
      const vad = this.vad.update(rmsOf(chunk));
      frames.push({ pcm: floatToPcm16(chunk), ...vad });
    }
    this.pending = merged.slice(offset);
    return frames;
  }
}
