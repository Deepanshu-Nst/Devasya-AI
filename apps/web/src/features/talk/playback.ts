export interface SourceLike {
  buffer: unknown;
  onended: (() => void) | null;
  connect(destination: unknown): unknown;
  start(when?: number): void;
  stop(): void;
}

export interface PlaybackContext {
  readonly currentTime: number;
  readonly destination: unknown;
  createBuffer(
    channels: number,
    length: number,
    sampleRate: number,
  ): {
    copyToChannel(source: Float32Array<ArrayBuffer>, channel: number): void;
    duration: number;
  };
  createBufferSource(): SourceLike;
}

/** Cap on the replay buffer (seconds of audio). Memory only. */
const MAX_REPLAY_SECONDS = 120;
const SCHEDULE_LEAD_S = 0.04;

/**
 * Gapless, turn-aware playback. Chunks are scheduled back to back on the audio clock; chunks of
 * any turn but the current one are dropped; `flush()` stops everything at once.
 */
export class PlaybackQueue {
  private readonly ctx: PlaybackContext;
  private readonly sampleRate: number;
  private currentTurn: number | null = null;
  private lastSeq = -1;
  private nextTime = 0;
  private readonly sources = new Set<SourceLike>();
  private recording: Float32Array[] = [];
  private recordedSamples = 0;
  private replay: Float32Array[] | null = null;
  private onChange: (() => void) | undefined;

  constructor(ctx: PlaybackContext, sampleRate: number, onChange?: () => void) {
    this.ctx = ctx;
    this.sampleRate = sampleRate;
    this.onChange = onChange;
  }

  get turnId(): number | null {
    return this.currentTurn;
  }

  /** True while any scheduled chunk is still sounding or waiting. */
  get active(): boolean {
    return this.sources.size > 0;
  }

  get hasReplay(): boolean {
    return this.replay !== null && this.replay.length > 0;
  }

  /** A new turn starts: whatever the previous turn still had queued is stopped first. */
  beginTurn(turnId: number): void {
    if (this.currentTurn !== turnId) {
      this.flush();
      this.currentTurn = turnId;
      this.lastSeq = -1;
    }
  }

  /** Stop and forget everything queued or playing (does not touch the replay buffer). */
  flush(): void {
    for (const source of this.sources) {
      source.onended = null;
      try {
        source.stop();
      } catch {
        // Already stopped or never started.
      }
    }
    const hadAudio = this.sources.size > 0;
    this.sources.clear();
    this.nextTime = 0;
    this.recording = [];
    this.recordedSamples = 0;
    if (hadAudio) this.onChange?.();
  }

  /** Interrupted: flush and refuse further audio until the next turn begins. */
  interrupt(): void {
    this.flush();
    this.currentTurn = null;
  }

  /** Returns false when the chunk was dropped. */
  enqueue(turnId: number, seq: number, samples: Float32Array<ArrayBuffer>): boolean {
    if (turnId !== this.currentTurn || seq <= this.lastSeq || samples.length === 0) return false;
    this.lastSeq = seq;
    if (this.recordedSamples + samples.length <= MAX_REPLAY_SECONDS * this.sampleRate) {
      this.recording.push(samples);
      this.recordedSamples += samples.length;
    }
    this.schedule(samples);
    return true;
  }

  /** The server finished the turn's audio: keep it for "replay last response". */
  completeTurn(turnId: number): void {
    if (turnId === this.currentTurn && this.recording.length > 0) {
      this.replay = this.recording;
      this.recording = [];
      this.recordedSamples = 0;
      this.onChange?.();
    }
  }

  /** Plays the last completed response again. Returns false when there is none. */
  replayLast(): boolean {
    if (!this.replay || this.replay.length === 0) return false;
    this.flush();
    this.currentTurn = null;
    for (const chunk of this.replay) this.schedule(chunk as Float32Array<ArrayBuffer>);
    return true;
  }

  /** Session end: stop everything and drop the replay buffer. */
  clear(): void {
    this.flush();
    this.currentTurn = null;
    this.replay = null;
  }

  private schedule(samples: Float32Array<ArrayBuffer>): void {
    const buffer = this.ctx.createBuffer(1, samples.length, this.sampleRate);
    buffer.copyToChannel(samples, 0);
    const source = this.ctx.createBufferSource();
    source.buffer = buffer;
    source.connect(this.ctx.destination);
    const startAt = Math.max(this.ctx.currentTime + SCHEDULE_LEAD_S, this.nextTime);
    this.nextTime = startAt + buffer.duration;
    source.onended = () => {
      this.sources.delete(source);
      this.onChange?.();
    };
    this.sources.add(source);
    source.start(startAt);
    this.onChange?.();
  }
}
