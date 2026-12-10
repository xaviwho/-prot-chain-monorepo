'use client';

import { useState } from 'react';
import Link from 'next/link';
import Image from 'next/image';
import { registerUser } from '@/lib/api';
import { useRouter } from 'next/navigation';

export default function SignUpPage() {
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const router = useRouter();

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError('');

    if (password !== confirmPassword) {
      setError('Passwords do not match');
      return;
    }

    setLoading(true);

    try {
      await registerUser(name, email, password);
      window.location.href = '/workflows';
    } catch (err) {
      setError(err.message || 'Registration failed. Please try again.');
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
      {/* Left panel — the same dark plate as the sign-in screen, so the two
          read as one product. The old panel used a slate gradient and a dot
          grid borrowed from a generic SaaS template. */}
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
            aria-label="A pipeline of five stages, each committed to a ledger"
          >
            {/* Five stages on a chain — what an account gets you. */}
            <line x1="46" y1="112" x2="374" y2="112" stroke="var(--deep-line)" strokeWidth="2" />
            {[46, 128, 210, 292, 374].map((cx, i) => (
              <g key={cx}>
                <circle
                  cx={cx}
                  cy="112"
                  r="19"
                  fill="var(--deep-alt)"
                  stroke={i < 3 ? 'var(--helix)' : 'var(--deep-line)'}
                  strokeWidth="2.5"
                />
                {i < 3 && (
                  <path
                    d={`M${cx - 7} 112 l5 5 l9 -10`}
                    fill="none"
                    stroke="var(--helix)"
                    strokeWidth="2.5"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                  />
                )}
                <rect
                  x={cx - 13}
                  y="150"
                  width="26"
                  height="9"
                  rx="2"
                  fill={i < 3 ? 'var(--helix)' : 'var(--deep-line)'}
                  opacity={i < 3 ? '0.75' : '0.4'}
                />
                <line
                  x1={cx}
                  y1="131"
                  x2={cx}
                  y2="150"
                  stroke="var(--deep-line)"
                  strokeWidth="1.5"
                  strokeDasharray="3 3"
                />
              </g>
            ))}
            <path
              d="M60 64 C110 34 160 76 210 50 C258 25 310 62 360 44"
              fill="none"
              stroke="var(--sheet)"
              strokeWidth="7"
              strokeLinecap="round"
              opacity="0.55"
            />
          </svg>

          <h1 className="font-display text-[36px] font-semibold leading-tight tracking-[-0.6px] mb-3.5 text-on-deep">
            Make the record as you go
          </h1>
          <p className="text-base leading-relaxed text-on-deep-muted max-w-[46ch]">
            Each stage you run is hashed with the method that produced it — the
            parameters, the seed, the resolved library versions — and written to the
            ledger before the next stage begins.
          </p>
        </div>

        <ul className="space-y-3 text-[14px] text-on-deep-muted">
          {[
            'Five-stage pipeline, from structure to lead',
            'A provenance record attached to every result',
            'Results addressable on IPFS and on chain',
          ].map((item) => (
            <li key={item} className="flex items-start gap-3">
              <svg
                width="17"
                height="17"
                viewBox="0 0 24 24"
                fill="none"
                stroke="var(--helix)"
                strokeWidth="2.5"
                strokeLinecap="round"
                strokeLinejoin="round"
                className="mt-0.5 shrink-0"
                aria-hidden="true"
              >
                <path d="M20 6 9 17l-5-5" />
              </svg>
              <span>{item}</span>
            </li>
          ))}
        </ul>
      </div>

      {/* Right panel — form */}
      <div className="flex-1 min-w-[300px] flex flex-col justify-center py-12 px-4 sm:px-6 lg:px-16 bg-paper">
        <div className="w-full max-w-[400px] mx-auto">
          <div className="flex justify-center lg:hidden mb-8">
            <Link href="/" aria-label="ProtChain home">
              <Image src="/logo.png" alt="ProtChain" width={150} height={48} className="h-10 w-auto" />
            </Link>
          </div>

          <h2 className="font-display text-3xl font-semibold tracking-[-0.4px] mb-1.5">
            Create your account
          </h2>
          <p className="text-[14.5px] text-ink-soft mb-8">
            Already have one?{' '}
            <Link href="/login" className="font-semibold text-primary hover:text-primary-dark">
              Sign in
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
              <label htmlFor="name" className="block text-[13.5px] font-semibold text-ink mb-2">
                Full name
              </label>
              <input
                id="name"
                name="name"
                type="text"
                autoComplete="name"
                required
                value={name}
                onChange={(e) => setName(e.target.value)}
                className={field}
                placeholder="Your name"
              />
            </div>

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
                autoComplete="new-password"
                required
                minLength={8}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                className={field}
                placeholder="At least 8 characters"
              />
            </div>

            <div>
              <label
                htmlFor="confirm-password"
                className="block text-[13.5px] font-semibold text-ink mb-2"
              >
                Confirm password
              </label>
              <input
                id="confirm-password"
                name="confirm-password"
                type="password"
                autoComplete="new-password"
                required
                value={confirmPassword}
                onChange={(e) => setConfirmPassword(e.target.value)}
                className={field}
                placeholder="Repeat your password"
              />
            </div>

            <button
              type="submit"
              disabled={loading}
              className={`w-full py-3.5 px-5 rounded text-[15px] font-semibold text-paper bg-primary hover:bg-primary-dark transition min-h-[50px] ${
                loading ? 'opacity-50 cursor-not-allowed' : ''
              }`}
            >
              {loading ? 'Creating account…' : 'Create account'}
            </button>
          </form>

          <p className="text-center text-[12.5px] text-ink-muted mt-6 leading-relaxed">
            By signing up you agree to our{' '}
            <Link href="/terms" className="font-semibold text-primary hover:text-primary-dark">
              Terms of Service
            </Link>{' '}
            and{' '}
            <Link href="/privacy" className="font-semibold text-primary hover:text-primary-dark">
              Privacy Policy
            </Link>
            .
          </p>

          <p className="mt-6 text-[12.5px] text-ink-muted leading-relaxed">
            Research use only. Results produced here require laboratory validation
            before any clinical or regulatory use.
          </p>
        </div>
      </div>
    </div>
  );
}
