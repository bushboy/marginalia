import type { NextConfig } from "next";
import path from "node:path";
import { loadEnvConfig } from "@next/env";

loadEnvConfig(path.resolve(process.cwd(), "../.."));

const agentUrl = process.env.AGENT_API_URL || "http://127.0.0.1:8000";

const nextConfig: NextConfig = {
  output: "standalone",
  outputFileTracingRoot: path.join(process.cwd()),
  cacheComponents: true,
  partialPrefetching: true,
  // Stay inside this app. A package-lock in the user home sits above the repo.
  turbopack: {
    root: process.cwd(),
  },
  async rewrites() {
    return [
      {
        source: "/api/:path*",
        destination: `${agentUrl}/api/:path*`,
      },
      {
        source: "/mcp",
        destination: `${agentUrl}/mcp`,
      },
      {
        source: "/.well-known/:path*",
        destination: `${agentUrl}/.well-known/:path*`,
      },
    ];
  },
};

export default nextConfig;
