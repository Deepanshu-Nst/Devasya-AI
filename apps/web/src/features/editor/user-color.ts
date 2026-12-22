/** Hues spread around the wheel; saturation and lightness keep text readable on both themes. */
const PALETTE_SIZE = 12;

function hashString(value: string): number {
  // FNV-1a, 32-bit.
  let hash = 0x811c9dc5;
  for (let i = 0; i < value.length; i += 1) {
    hash ^= value.charCodeAt(i);
    hash = Math.imul(hash, 0x01000193) >>> 0;
  }
  return hash >>> 0;
}

/** Deterministic cursor/avatar color for a user id. */
export function colorForUserId(userId: string): string {
  const slot = hashString(userId) % PALETTE_SIZE;
  const hue = Math.round((slot * 360) / PALETTE_SIZE);
  return `hsl(${hue} 65% 45%)`;
}
