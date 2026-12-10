import { Spectral, IBM_Plex_Sans, IBM_Plex_Mono } from 'next/font/google';
import Navigation from '@/components/Navigation';
import ClientErrorBoundary from '@/components/ClientErrorBoundary';
import ThemeRegistry from '@/components/ThemeRegistry';
import './globals.css';

/**
 * Three faces, each with a job.
 *
 * Spectral is a scholarly serif and carries headings, which is the convention
 * the journals this work is written for already use. IBM Plex Sans runs the
 * interface. IBM Plex Mono holds every figure, identifier and hash, so values
 * line up in a column and a transaction hash never wraps unpredictably.
 *
 * These replace Geist, which is Vercel's house font and said nothing about
 * what this application is.
 */
const spectral = Spectral({
  variable: '--font-display',
  subsets: ['latin'],
  weight: ['400', '600', '700'],
  display: 'swap',
});

const plexSans = IBM_Plex_Sans({
  variable: '--font-body',
  subsets: ['latin'],
  weight: ['400', '500', '600'],
  display: 'swap',
});

const plexMono = IBM_Plex_Mono({
  variable: '--font-mono',
  subsets: ['latin'],
  weight: ['400', '500'],
  display: 'swap',
});

export const metadata = {
  title: 'ProtChain',
  description:
    'Structure-based drug discovery with a recorded method for every committed result.',
};

export default function RootLayout({ children }) {
  return (
    <html lang="en">
      <head>
        <script src="https://3dmol.org/build/3Dmol-min.js"></script>
      </head>
      <body
        className={`${spectral.variable} ${plexSans.variable} ${plexMono.variable} antialiased bg-paper text-ink min-h-screen`}
      >
        <ThemeRegistry>
          <Navigation />
          <ClientErrorBoundary>
            <main>{children}</main>
          </ClientErrorBoundary>
        </ThemeRegistry>
      </body>
    </html>
  );
}
