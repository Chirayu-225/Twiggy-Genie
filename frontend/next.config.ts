import type { NextConfig } from "next";

// Production: a static export in out/, served by FastAPI on the same origin as /api and /mcp.
// Development: `next dev` proxies the API to the local backend, so the UI still uses relative URLs.
const isDev = process.env.NODE_ENV === "development";
const backend = process.env.BACKEND_URL ?? "http://localhost:8000";

const nextConfig: NextConfig = {
  output: isDev ? undefined : "export",
  images: { unoptimized: true },
  trailingSlash: false,
  poweredByHeader: false,
  // Without this, Next.js picks a package-lock.json above the repo as the workspace root and warns.
  turbopack: {
    root: __dirname,
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
  ...(isDev
    ? {
        async rewrites() {
          return [
            { source: "/api/:path*", destination: `${backend}/api/:path*` },
            { source: "/mcp", destination: `${backend}/mcp` },
            { source: "/health", destination: `${backend}/health` },
          ];
        },
      }
    : {}),
};

export default nextConfig;
