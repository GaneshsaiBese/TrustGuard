/** @type {import('next').NextConfig} */
const apiTarget = process.env.API_PROXY_TARGET || "http://localhost:8000";
const nextConfig = {
  output: "standalone",
  async rewrites() {
    return [
      { source: "/api/:path*", destination: `${apiTarget}/api/:path*` },
      { source: "/uploads/:path*", destination: `${apiTarget}/uploads/:path*` },
    ];
  },
};

export default nextConfig;
