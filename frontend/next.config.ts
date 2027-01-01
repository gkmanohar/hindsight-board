import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // No Next.js badge in the corner: the README starts the app with `npm run dev`, and it would show on a projector.
  devIndicators: false,
  cacheComponents: true,
  partialPrefetching: true,
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
