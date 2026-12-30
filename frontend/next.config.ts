import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  output: "standalone",
  // Next must not write its own AGENTS.md here: the rules are in the one of the project
  agentRules: false,
  experimental: { agentUpgrade: false },
};

export default nextConfig;
