import type { NextConfig } from "next";

// Where FastAPI runs. On Vercel this is the Render address.
const BACKEND_URL = process.env.BACKEND_URL ?? "http://127.0.0.1:8000";

const nextConfig: NextConfig = {
  // Gzip makes Next.js hold back streamed text, so chat would arrive in lumps.
  compress: false,

  poweredByHeader: false,

  turbopack: {
    rules: {
      "*.css": { loaders: ["@tailwindcss/turbopack"], as: "*.css" },
    },
  },

  async headers() {
    const headers = [
      { key: "X-Content-Type-Options", value: "nosniff" },
      { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
      { key: "Content-Security-Policy", value: "frame-ancestors 'none'" }, // nobody can hide us inside their page
    ];
    return [{ source: "/:path*", headers }];
  },

  // One public address for everything: Next.js forwards these paths to FastAPI.
  // Don't create app/api/* in this project, because real pages win over rewrites.
  async rewrites() {
    return [
      { source: "/api/:path*", destination: `${BACKEND_URL}/api/:path*` },
      { source: "/mcp", destination: `${BACKEND_URL}/mcp` },
      { source: "/mcp/:token", destination: `${BACKEND_URL}/mcp/:token` }, // for clients with no box for a token
    ];
  },
};

export default nextConfig;
