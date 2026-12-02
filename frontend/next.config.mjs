/** @type {import('next').NextConfig} */
// Local `npm run dev`: defaults to 127.0.0.1:8000
// Docker image build: set BACKEND_URL=http://api:8000 (compose service DNS)
const backendUrl = process.env.BACKEND_URL || "http://127.0.0.1:8000";

const nextConfig = {
  reactStrictMode: true,
  output: "standalone",
  // AI generation batches can take minutes; the default rewrite-proxy timeout (30s) drops them.
  experimental: {
    proxyTimeout: 600_000,
  },
  async rewrites() {
    return [
      {
        source: "/api/v1/:path*",
        destination: `${backendUrl}/v1/:path*`,
      },
    ];
  },
};

export default nextConfig;

