/**
 * Human names for Kokoro voice ids such as `af_heart` → "Heart (American English, female)".
 * The first letter is the language, the second the voice's gender. Ids that do not follow
 * this pattern are shown as they are, under "Other voices".
 */
const LANGUAGES: readonly (readonly [string, string])[] = [
  ["a", "American English"],
  ["b", "British English"],
  ["e", "Spanish"],
  ["f", "French"],
  ["h", "Hindi"],
  ["i", "Italian"],
  ["j", "Japanese"],
  ["p", "Portuguese (Brazil)"],
  ["z", "Mandarin"],
];
const LANGUAGE_BY_PREFIX = new Map(LANGUAGES);
const LANGUAGE_ORDER = new Map(LANGUAGES.map(([prefix], index) => [prefix, index]));
const GENDERS: Record<string, string> = { f: "female", m: "male" };
const OTHER = "Other voices";

const KOKORO_ID = /^([a-z])([fm])_([a-z0-9]+)$/i;

export interface VoiceInfo {
  id: string;
  name: string;
  language: string;
  label: string;
}

function titleCase(word: string): string {
  return word.charAt(0).toUpperCase() + word.slice(1).toLowerCase();
}

export function voiceInfo(id: string): VoiceInfo {
  const match = KOKORO_ID.exec(id);
  const language = match ? LANGUAGE_BY_PREFIX.get(match[1]!.toLowerCase()) : undefined;
  if (!match || !language) return { id, name: id, language: OTHER, label: id };
  const name = titleCase(match[3]!);
  const gender = GENDERS[match[2]!.toLowerCase()]!;
  return { id, name, language, label: `${name} (${language}, ${gender})` };
}

export function voiceLabel(id: string): string {
  return voiceInfo(id).label;
}

export interface VoiceGroup {
  language: string;
  voices: VoiceInfo[];
}

/** Voices grouped by language (in a fixed language order), sorted by name within a group. */
export function groupVoices(ids: readonly string[]): VoiceGroup[] {
  const groups = new Map<string, VoiceInfo[]>();
  for (const id of ids) {
    const info = voiceInfo(id);
    const list = groups.get(info.language) ?? [];
    list.push(info);
    groups.set(info.language, list);
  }
  const order = (language: string) => {
    const prefix = LANGUAGES.find(([, name]) => name === language)?.[0];
    return prefix === undefined ? LANGUAGES.length : (LANGUAGE_ORDER.get(prefix) ?? 0);
  };
  return [...groups.entries()]
    .sort(([a], [b]) => order(a) - order(b))
    .map(([language, voices]) => ({
      language,
      voices: voices.sort((a, b) => a.label.localeCompare(b.label)),
    }));
}
