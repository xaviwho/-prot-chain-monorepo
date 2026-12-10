/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,

  // Required by Dockerfile.prod, which copies .next/standalone.
  // Keep this here: Next resolves next.config.js before next.config.mjs, so a
  // second config file would be silently ignored.
  output: 'standalone',

  /*
    Keep ethers out of the server bundle.

    Bundled, webpack applied @ethersproject/web's `browser` field and server
    code got the browser transport, which calls fetch with `referrer: "client"`.
    That is legal in a browser and not in undici, which throws
    `TypeError: Referrer "client" is not a valid URL`. ethers reports that as
    `missing response ... serverError={}`, so every chain write failed with what
    looked like an unreachable node while the node was answering fine.

    Left external, Node resolves ethers itself and gets the Node transport.
  */
  serverExternalPackages: ['ethers'],

  async rewrites() {
    return [
      // This rule ensures that requests to our local API route are handled by Next.js
      // and not proxied to the backend. It effectively does nothing, letting the request fall through.
      {
        source: '/api/v1/protein/:path*',
        destination: '/api/v1/protein/:path*',
      },
      // Proxy workflows API calls to AWS backend
      {
        source: '/api/v1/workflows',
        destination: `${process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8082'}/api/v1/workflows`,
      },
      {
        source: '/api/v1/workflows/:path*',
        destination: `${process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8082'}/api/v1/workflows/:path*`,
      },
      // This is the general proxy rule for all other /api/v1 calls.
      {
        source: '/api/v1/:path*',
        destination: `${process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8082'}/api/v1/:path*`,
      },
    ]
  },
  webpack: (config, { isServer }) => {
    // Fix for electron-fetch and other electron modules in browser
    if (!isServer) {
      config.resolve.fallback = {
        ...config.resolve.fallback,
        electron: false,
        fs: false,
        net: false,
        tls: false,
        crypto: false,
        stream: false,
        http: false,
        https: false,
        os: false,
        url: false,
        assert: false,
      };
      
      // Add module resolution aliases to prevent electron-fetch from loading
      config.resolve.alias = {
        ...config.resolve.alias,
        'electron-fetch': false,
        'electron': false,
      };
    }
    
    // Exclude problematic modules from bundling
    config.externals = config.externals || [];
    if (!isServer) {
      config.externals.push({
        electron: 'electron',
        'electron-fetch': 'electron-fetch',
      });
    }
    
    // Ignore specific modules that cause issues
    const webpack = require('webpack');
    config.plugins = config.plugins || [];
    config.plugins.push(
      new webpack.IgnorePlugin({
        resourceRegExp: /^electron$/,
      })
    );
    
    return config;
  },
}

// Triggering a server restart to resolve API route resolution issues.
module.exports = nextConfig
