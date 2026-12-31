import type { MetadataRoute } from "next";

/**
 * PWA foundation: installable manifest only. There is no service worker or
 * offline support yet.
 */
export default function manifest(): MetadataRoute.Manifest {
  return {
    name: "Devasya",
    short_name: "Devasya",
    description: "Talk to Devasya about your notes and documents.",
    start_url: "/ask",
    scope: "/",
    display: "standalone",
    background_color: "#f9f8f6",
    theme_color: "#1f1e1c",
    icons: [
      { src: "/icon.svg", sizes: "any", type: "image/svg+xml", purpose: "any" },
      { src: "/icon-maskable.svg", sizes: "any", type: "image/svg+xml", purpose: "maskable" },
    ],
  };
}
