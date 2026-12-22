import { describe, expect, it } from "vitest";

import { groupVoices, voiceLabel } from "./voice-names";

describe("voiceLabel", () => {
  it("names Kokoro voices by language and gender", () => {
    expect(voiceLabel("af_heart")).toBe("Heart (American English, female)");
    expect(voiceLabel("bm_george")).toBe("George (British English, male)");
    expect(voiceLabel("ef_dora")).toBe("Dora (Spanish, female)");
    expect(voiceLabel("ff_siwis")).toBe("Siwis (French, female)");
    expect(voiceLabel("hm_omega")).toBe("Omega (Hindi, male)");
    expect(voiceLabel("if_sara")).toBe("Sara (Italian, female)");
    expect(voiceLabel("jf_alpha")).toBe("Alpha (Japanese, female)");
    expect(voiceLabel("pm_alex")).toBe("Alex (Portuguese (Brazil), male)");
    expect(voiceLabel("zm_yunyang")).toBe("Yunyang (Mandarin, male)");
  });

  it("keeps unknown ids as they are", () => {
    expect(voiceLabel("custom-voice")).toBe("custom-voice");
    expect(voiceLabel("xf_test")).toBe("xf_test");
  });
});

describe("groupVoices", () => {
  it("groups by language in a fixed order and sorts by name", () => {
    const groups = groupVoices(["zm_yunyang", "bm_george", "af_sky", "custom", "af_heart"]);
    expect(groups.map((g) => g.language)).toEqual([
      "American English",
      "British English",
      "Mandarin",
      "Other voices",
    ]);
    expect(groups[0]!.voices.map((v) => v.id)).toEqual(["af_heart", "af_sky"]);
  });
});
