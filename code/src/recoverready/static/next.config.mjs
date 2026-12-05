const api = new URL(process.env.NEXT_PUBLIC_API_BASE_URL || "http://127.0.0.1:8080");
process.env.RECOVERREADY_API_UPSTREAM = api.origin;

export default {
  agentRules: false,
  devIndicators: false,
  experimental: { agentUpgrade: false },
  poweredByHeader: false,
  reactStrictMode: false,
  output: "standalone",
  async rewrites() {
    return ["/console", "/console/assets/:asset", "/health", "/openapi.json"].map(source => ({
      source,
      destination: api.origin + source,
    }));
  },
};
