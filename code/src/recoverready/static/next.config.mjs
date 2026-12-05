// Resolve the public setting at startup so a production build can use a different local API.
process.env.RECOVERREADY_API_UPSTREAM =
  process.env.NEXT_PUBLIC_API_BASE_URL || "http://127.0.0.1:8080";

export default {
  agentRules: false,
  devIndicators: false,
  experimental: { agentUpgrade: false },
  poweredByHeader: false,
  reactStrictMode: false,
};
