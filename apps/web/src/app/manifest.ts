import type { MetadataRoute } from "next";

/**
 * PWA foundation: installable manifest only. A service worker and offline
 * support are planned and intentionally not added yet.
 */
export default function manifest(): MetadataRoute.Manifest {
  return {
    name: "Devasya",
    short_name: "Devasya",
    description: "The workspace that keeps itself up to date.",
    start_url: "/inbox",
    scope: "/",
    display: "standalone",
    background_color: "#fbfbfc",
    theme_color: "#1b1d26",
    icons: [
      { src: "/icon.svg", sizes: "any", type: "image/svg+xml", purpose: "any" },
      { src: "/icon-maskable.svg", sizes: "any", type: "image/svg+xml", purpose: "maskable" },
    ],
  };
}
