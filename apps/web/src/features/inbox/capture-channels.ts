import { FileUp, Globe, Mic, Type, type LucideIcon } from "lucide-react";

export interface CaptureChannel {
  id: "voice" | "text" | "documents" | "web";
  label: string;
  description: string;
  icon: LucideIcon;
  /** Milestone in which this channel is planned. */
  milestone: "M4" | "M5";
}

/** Capture channels planned (M4, voice M5). None are functional in M1. */
export const CAPTURE_CHANNELS: readonly CaptureChannel[] = [
  {
    id: "voice",
    label: "Voice",
    description: "Speak a note and have it transcribed.",
    icon: Mic,
    milestone: "M5",
  },
  {
    id: "text",
    label: "Text",
    description: "Jot down a quick thought.",
    icon: Type,
    milestone: "M4",
  },
  {
    id: "documents",
    label: "Documents",
    description: "Upload files to be read and filed.",
    icon: FileUp,
    milestone: "M4",
  },
  {
    id: "web",
    label: "Web",
    description: "Save a link or clip from the web.",
    icon: Globe,
    milestone: "M4",
  },
];
