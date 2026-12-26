import { PHASE_DEVELOPMENT_SERVER } from "next/constants.js";

/** @type {import('next').NextConfig} */
const backend = process.env.BACKEND_URL || "http://127.0.0.1:8000";
const nextConfig = (phase) => ({
  // The production build has its own folder, so building never disturbs a running "npm run dev".
  distDir: process.env.NEXT_DIST_DIR || (phase === PHASE_DEVELOPMENT_SERVER ? ".next" : ".next-prod"),
  reactStrictMode: true,
  devIndicators: false, // its button would cover the account menu
  webpack(config, { dev }) {
    // The on-disk webpack cache serialises into very large buffers, which is what failed
    // with "Array buffer allocation failed" on this machine. Keep the dev cache in memory.
    if (dev) config.cache = { type: "memory", maxGenerations: 1 };
    return config;
  },
  // Only small JSON calls use this proxy. Video, frames, images, uploads and event
  // streams go straight to the backend (see mediaBase in src/lib/api.ts).
  async rewrites() {
    return [
      { source: "/api/:path*", destination: `${backend}/api/:path*` },
    ];
  },
});
export default nextConfig;
