'use client';

import { useState } from 'react';
import Link from 'next/link';
import Image from 'next/image';
import { authenticateUser } from '@/lib/api';
import { useRouter } from 'next/navigation';

export default function LoginPage() {
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const router = useRouter();

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError('');
    setLoading(true);

    try {
      await authenticateUser(email, password);
      window.location.href = '/workflows';
    } catch (err) {
      setError(err.message || 'Invalid email or password');
    } finally {
      setLoading(false);
    }
  };

  const field =
    'block w-full px-4 py-3 bg-surface border border-hairline-strong rounded ' +
    'text-[15px] text-ink placeholder-ink-faint min-h-[48px] ' +
    'focus:outline-none focus:ring-2 focus:ring-primary focus:border-transparent transition';

  return (
    <div className="min-h-screen flex flex-wrap">
      {/* Left panel — a structure, not a gradient. The old panel used a dark
          blue wash and a dot grid that said nothing about the work. */}
      <div className="hidden lg:flex lg:w-1/2 bg-deep text-on-deep flex-col justify-between px-14 py-14">
        {/* The wordmark is drawn in dark ink, so on this panel it sits on a
            light plate rather than being inverted — inverting it would throw
            away the green of the mark. */}
        <Link href="/" className="w-fit bg-paper rounded-md px-4 py-2.5" aria-label="ProtChain home">
          <Image src="/logo.png" alt="ProtChain" width={150} height={48} className="h-9 w-auto" />
        </Link>

        <div>
          <svg
            viewBox="0 0 420 220"
            className="w-full max-w-[420px] h-auto block mb-9"
            role="img"
            aria-label="Protein structure with a highlighted binding cavity"
          >
            <defs>
              <radialGradient id="loginGlow" cx="50%" cy="50%" r="50%">
                <stop offset="0%" stopColor="var(--pocket)" stopOpacity="0.45" />
                <stop offset="100%" stopColor="var(--pocket)" stopOpacity="0" />
              </radialGradient>
            </defs>
            <path
              d="M44 128 C30 76 84 32 148 38 C196 42 220 18 268 30 C324 44 362 86 354 132 C346 180 294 208 238 200 C190 194 162 212 114 200 C72 190 52 160 44 128 Z"
              fill="#1C342B"
              stroke="var(--deep-line)"
              strokeWidth="2"
            />
            <path
              d="M96 134 C106 96 144 88 172 106 C202 125 198 166 166 178 C132 190 102 170 96 134 Z"
              fill="var(--deep-alt)"
              stroke="var(--success)"
              strokeWidth="1.5"
              opacity="0.8"
            />
            <path d="M112 110 C140 76 172 78 192 102" fill="none" stroke="var(--helix)" strokeWidth="9" strokeLinecap="round" />
            <path d="M216 62 C256 46 292 66 298 100 C304 132 280 152 248 148" fill="none" stroke="var(--sheet)" strokeWidth="9" strokeLinecap="round" />
            <path d="M300 160 C322 172 346 164 356 144" fill="none" stroke="var(--helix)" strokeWidth="7" strokeLinecap="round" opacity="0.65" />
            <circle cx="140" cy="138" r="56" fill="url(#loginGlow)" />
            <circle cx="140" cy="138" r="37" fill="none" stroke="var(--pocket)" strokeWidth="2.5" strokeDasharray="7 6" />
          </svg>

          <h1 className="font-display text-[36px] font-semibold leading-tight tracking-[-0.6px] mb-3.5 text-on-deep">
            Welcome back
          </h1>
          <p className="text-base leading-relaxed text-on-deep-muted max-w-[46ch]">
            Pick up a run where you left it. Every stage you committed is still on the
            ledger, together with the method record that produced it.
          </p>
        </div>

        {/*
          The previous panel claimed 500+ researchers, 50k+ analyses and 99.9%
          uptime. Nothing in this codebase measures any of them, so they are
          not printed here. Replace these with figures you can show, or delete
          the block.
        */}
        <div className="flex flex-wrap gap-8">
          {[
            { value: '[NUMBER]', label: 'Researchers' },
            { value: '[NUMBER]', label: 'Runs committed' },
            { value: '[NUMBER]', label: 'Stages verified' },
          ].map((s) => (
            <div key={s.label} className="min-w-[110px]">
              <div className="font-mono text-[21px] leading-tight text-[#9FD6B6]">{s.value}</div>
              <div className="text-[11px] uppercase tracking-[0.13em] text-on-deep-muted mt-1.5">
                {s.label}
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* Right panel — form */}
      <div className="flex-1 min-w-[300px] flex flex-col justify-center py-12 px-4 sm:px-6 lg:px-16 bg-paper">
        <div className="w-full max-w-[400px] mx-auto">
          <div className="flex justify-center lg:hidden mb-8">
            <Link href="/" aria-label="ProtChain home">
              <Image src="/logo.png" alt="ProtChain" width={150} height={48} className="h-10 w-auto" />
            </Link>
          </div>

          <h2 className="font-display text-3xl font-semibold tracking-[-0.4px] mb-1.5">Sign in</h2>
          <p className="text-[14.5px] text-ink-soft mb-8">
            No account yet?{' '}
            <Link href="/signup" className="font-semibold text-primary hover:text-primary-dark">
              Create one
            </Link>
            .
          </p>

          <form className="space-y-5" onSubmit={handleSubmit}>
            {error && (
              <div
                role="alert"
                className="bg-danger-soft border border-danger text-ink px-4 py-3 rounded text-sm"
              >
                {error}
              </div>
            )}

            <div>
              <label htmlFor="email" className="block text-[13.5px] font-semibold text-ink mb-2">
                Email
              </label>
              <input
                id="email"
                name="email"
                type="email"
                autoComplete="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                className={field}
                placeholder="you@university.edu"
              />
            </div>

            <div>
              <label htmlFor="password" className="block text-[13.5px] font-semibold text-ink mb-2">
                Password
              </label>
              <input
                id="password"
                name="password"
                type="password"
                autoComplete="current-password"
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                className={field}
                placeholder="Enter your password"
              />
            </div>

            <div className="flex flex-wrap gap-4 items-center justify-between">
              <label
                htmlFor="remember"
                className="flex items-center gap-2.5 text-[13.5px] text-ink-soft cursor-pointer min-h-[44px]"
              >
                <input
                  id="remember"
                  name="remember"
                  type="checkbox"
                  className="h-[17px] w-[17px] rounded border-hairline-strong accent-success"
                />
                Keep me signed in
              </label>
              <Link
                href="/forgot-password"
                className="text-[13.5px] font-semibold text-primary hover:text-primary-dark"
              >
                Forgot password?
              </Link>
            </div>

            <button
              type="submit"
              disabled={loading}
              className={`w-full py-3.5 px-5 rounded text-[15px] font-semibold text-paper bg-primary hover:bg-primary-dark transition min-h-[50px] ${
                loading ? 'opacity-50 cursor-not-allowed' : ''
              }`}
            >
              {loading ? 'Signing in…' : 'Sign in'}
            </button>
          </form>

          <p className="mt-7 text-[12.5px] text-ink-muted leading-relaxed">
            Research use only. Results produced here require laboratory validation
            before any clinical or regulatory use.
          </p>
        </div>
      </div>
    </div>
  );
}
