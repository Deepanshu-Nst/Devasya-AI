// AudioWorklet: microphone -> 16 kHz mono PCM16LE 20 ms frames + local VAD.
// Audio is only handed to the main thread by postMessage; nothing is stored or logged here.
import { CaptureCore } from "./capture-core.js";

if (typeof registerProcessor === "function") {
  class DevasyaCaptureProcessor extends AudioWorkletProcessor {
    constructor(options) {
      super();
      const opts = options?.processorOptions ?? {};
      this.core = new CaptureCore({ inputRate: sampleRate, sensitivity: opts.sensitivity ?? 0.5 });
      this.port.onmessage = (event) => {
        const data = event.data;
        if (data && data.type === "sensitivity") this.core.setSensitivity(Number(data.value));
      };
    }

    process(inputs) {
      const channel = inputs[0] && inputs[0][0];
      if (channel) {
        for (const frame of this.core.push(channel)) {
          this.port.postMessage(
            {
              pcm: frame.pcm.buffer,
              level: frame.level,
              speaking: frame.speaking,
              event: frame.event,
            },
            [frame.pcm.buffer],
          );
        }
      }
      return true;
    }
  }
  registerProcessor("devasya-capture", DevasyaCaptureProcessor);
}
