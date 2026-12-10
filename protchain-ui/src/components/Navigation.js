'use client';

import { useState, useEffect } from 'react';
import Link from 'next/link';
import Image from 'next/image';
import { logoutUser } from '@/lib/api';
import { getValidToken } from '@/lib/tokenUtils';
import { usePathname } from 'next/navigation';

export default function Navigation() {
  const [isAuthenticated, setIsAuthenticated] = useState(false);
  const [userName, setUserName] = useState('');
  const [userInitials, setUserInitials] = useState('');
  const pathname = usePathname();

  const checkAuth = () => {
    const token = getValidToken();
    if (token) {
      setIsAuthenticated(true);
      try {
        const payload = JSON.parse(atob(token.split('.')[1]));
        const name = payload.name || payload.email || 'User';
        setUserName(name);
        setUserInitials(
          name.split(' ').map(n => n[0]).join('').toUpperCase().slice(0, 2)
        );
      } catch {
        setUserName('User');
        setUserInitials('U');
      }
    } else {
      setIsAuthenticated(false);
      setUserName('');
      setUserInitials('');
    }
  };

  useEffect(() => {
    checkAuth();
    window.addEventListener('storage', checkAuth);
    return () => window.removeEventListener('storage', checkAuth);
  }, [pathname]);

  const handleLogout = () => {
    logoutUser();
    setIsAuthenticated(false);
  };

  const isActive = (path) => pathname === path;

  return (
    <nav className="bg-banner border-b border-banner-border sticky top-0 z-50">
      <div className="max-w-content mx-auto px-4 sm:px-6">
        <div className="flex items-center justify-between h-[68px] gap-4">
          {/* The ProtChain wordmark. It carries the name itself, so setting
              the name again in type beside it would only compete with it. */}
          <Link href="/" className="flex items-center shrink-0" aria-label="ProtChain home">
            <Image
              src="/logo.png"
              alt="ProtChain"
              width={150}
              height={48}
              priority
              className="h-11 w-auto"
            />
          </Link>

          {/* Nav Links */}
          <div className="hidden md:flex items-center gap-1">
            {[
              { href: '/workflows', label: 'Workflows' },
              { href: '/organizations', label: 'Organizations' },
              { href: '/invitations', label: 'Invitations' },
              { href: '/pureprot', label: 'CLI Tools' },
              { href: '/protein', label: 'Protein Analysis' },
            ].map(({ href, label }) => (
              <Link
                key={href}
                href={href}
                className={`px-3 py-2 rounded text-sm transition-colors ${
                  isActive(href)
                    ? 'font-semibold text-ink border-b-2 border-success rounded-none'
                    : 'font-medium text-ink-soft hover:text-ink hover:bg-white/50'
                }`}
              >
                {label}
              </Link>
            ))}
          </div>

          {/* Auth */}
          <div className="flex items-center gap-2">
            {isAuthenticated ? (
              <>
                <Link
                  href="/account"
                  className="flex items-center gap-2 px-2 py-1.5 rounded hover:bg-white/60 transition-colors min-h-[44px]"
                >
                  <div className="w-[34px] h-[34px] rounded-full bg-success text-paper flex items-center justify-center text-xs font-semibold shrink-0">
                    {userInitials}
                  </div>
                  <span className="text-sm font-medium text-ink hidden lg:inline max-w-[120px] truncate">
                    {userName}
                  </span>
                </Link>
                <button
                  onClick={handleLogout}
                  className="text-sm font-medium text-ink-soft hover:text-ink px-3 py-2 rounded transition-colors min-h-[44px]"
                >
                  Logout
                </button>
              </>
            ) : (
              <>
                <Link
                  href="/login"
                  className="text-sm font-medium text-ink-soft hover:text-ink px-3 py-2 transition-colors min-h-[44px] flex items-center"
                >
                  Log in
                </Link>
                <Link
                  href="/signup"
                  className="text-sm font-semibold bg-primary text-paper px-4 py-2 rounded hover:bg-primary-dark transition-colors min-h-[44px] flex items-center"
                >
                  Sign Up
                </Link>
              </>
            )}
          </div>
        </div>
      </div>
    </nav>
  );
}
