'use client';

/**
 * The MUI theme, built from the shared design tokens.
 *
 * Around thirty files in this app import MUI, and until now there was no
 * ThemeProvider anywhere. Every one of them rendered in MUI's stock blue
 * (#1976d2) with Roboto, next to Tailwind screens using a different palette
 * and a different font. That mismatch is the main reason the interface read
 * as two products stitched together.
 *
 * Mounting this once in the root layout restyles all of them at the source,
 * without touching their markup.
 *
 * CssBaseline is deliberately NOT included: Tailwind's preflight already
 * normalises the document, and running both would mean two resets fighting
 * over the same elements.
 */

import { createTheme, ThemeProvider } from '@mui/material/styles';
import { CacheProvider } from '@emotion/react';
import createCache from '@emotion/cache';
import { useServerInsertedHTML } from 'next/navigation';
import { useMemo, useState } from 'react';
import { colors, fonts, radii, sizing } from '@/lib/designTokens.mjs';

/**
 * Emotion renders MUI's styles into a cache at render time. Under the App
 * Router that cache is never flushed into the server response unless
 * something does it explicitly, so MUI screens arrive unstyled and are
 * corrected a moment later on the client — a visible flash on every load.
 *
 * useServerInsertedHTML hands the rules collected during the server render to
 * Next, which writes them into the document.
 */
function useEmotionCache() {
  const [{ cache, flush }] = useState(() => {
    const cache = createCache({ key: 'mui', prepend: true });
    cache.compat = true;

    const inserted = [];
    const prevInsert = cache.insert;
    cache.insert = (...args) => {
      const serialized = args[1];
      if (cache.inserted[serialized.name] === undefined) {
        inserted.push(serialized.name);
      }
      return prevInsert(...args);
    };

    const flush = () => {
      const names = inserted.slice();
      inserted.length = 0;
      return names;
    };

    return { cache, flush };
  });

  useServerInsertedHTML(() => {
    const names = flush();
    if (names.length === 0) return null;

    let styles = '';
    for (const name of names) {
      styles += cache.inserted[name];
    }

    return (
      <style
        key={cache.key}
        data-emotion={`${cache.key} ${names.join(' ')}`}
        dangerouslySetInnerHTML={{ __html: styles }}
      />
    );
  });

  return cache;
}

export default function ThemeRegistry({ children }) {
  const cache = useEmotionCache();

  const theme = useMemo(
    () =>
      createTheme({
        palette: {
          mode: 'light',
          primary: {
            main: colors.primary,
            dark: colors.primaryDark,
            light: colors.primarySoft,
            contrastText: colors.paper,
          },
          secondary: {
            main: colors.success,
            light: colors.successSoft,
            contrastText: colors.paper,
          },
          success: { main: colors.success, light: colors.successSoft },
          warning: { main: colors.caveat, light: colors.caveatSoft },
          error: { main: colors.danger, light: colors.dangerSoft },
          info: { main: colors.primary, light: colors.primarySoft },
          background: {
            default: colors.paper,
            paper: colors.surface,
          },
          text: {
            primary: colors.ink,
            secondary: colors.inkSoft,
            disabled: colors.inkFaint,
          },
          divider: colors.hairline,
        },

        shape: { borderRadius: parseInt(radii.md, 10) },

        typography: {
          fontFamily: fonts.body,
          // Headings take the serif, matching the rule in globals.css so a
          // Typography h2 and a plain <h2> look the same.
          h1: { fontFamily: fonts.display, fontWeight: 600, letterSpacing: '-0.02em' },
          h2: { fontFamily: fonts.display, fontWeight: 600, letterSpacing: '-0.015em' },
          h3: { fontFamily: fonts.display, fontWeight: 600, letterSpacing: '-0.01em' },
          h4: { fontFamily: fonts.display, fontWeight: 600 },
          h5: { fontFamily: fonts.display, fontWeight: 600 },
          h6: { fontFamily: fonts.display, fontWeight: 600 },
          button: { textTransform: 'none', fontWeight: 600, letterSpacing: 0 },
          overline: { letterSpacing: '0.1em', fontWeight: 600 },
        },

        components: {
          MuiButton: {
            // MUI's default raised button carries a shadow this interface
            // does not use anywhere else.
            defaultProps: { disableElevation: true },
            styleOverrides: {
              root: {
                borderRadius: radii.md,
                minHeight: sizing.touchTarget,
                paddingInline: 20,
              },
              outlined: { borderColor: colors.hairlineStrong, color: colors.ink },
            },
          },

          MuiCard: {
            defaultProps: { elevation: 0 },
            styleOverrides: {
              root: {
                border: `1px solid ${colors.hairline}`,
                borderRadius: radii.lg,
                backgroundImage: 'none',
              },
            },
          },

          MuiPaper: {
            defaultProps: { elevation: 0 },
            styleOverrides: {
              root: { backgroundImage: 'none' },
              outlined: { borderColor: colors.hairline },
            },
          },

          // The masthead is the light green band from the design.
          MuiAppBar: {
            defaultProps: { elevation: 0, color: 'transparent' },
            styleOverrides: {
              root: {
                backgroundColor: colors.banner,
                color: colors.ink,
                borderBottom: `1px solid ${colors.bannerBorder}`,
                backgroundImage: 'none',
              },
            },
          },

          MuiChip: {
            styleOverrides: {
              root: { borderRadius: radii.sm, fontWeight: 500 },
              outlined: { borderColor: colors.hairlineStrong },
            },
          },

          MuiOutlinedInput: {
            styleOverrides: {
              root: { backgroundColor: colors.surface, borderRadius: radii.md },
              notchedOutline: { borderColor: colors.hairlineStrong },
            },
          },

          MuiTableCell: {
            styleOverrides: {
              root: {
                borderBottomColor: colors.hairline,
                fontVariantNumeric: 'tabular-nums',
              },
              head: {
                backgroundColor: colors.surfaceMuted,
                color: colors.inkMuted,
                fontWeight: 600,
                fontSize: '0.75rem',
                letterSpacing: '0.06em',
                textTransform: 'uppercase',
              },
            },
          },

          MuiAlert: {
            styleOverrides: {
              root: { borderRadius: radii.md },
              standardSuccess: { backgroundColor: colors.successSoft, color: colors.ink },
              standardWarning: { backgroundColor: colors.caveatSoft, color: colors.ink },
              standardError: { backgroundColor: colors.dangerSoft, color: colors.ink },
              standardInfo: { backgroundColor: colors.primarySoft, color: colors.ink },
            },
          },

          MuiDialog: {
            styleOverrides: {
              paper: { borderRadius: radii.lg, border: `1px solid ${colors.hairline}` },
            },
          },

          MuiTooltip: {
            styleOverrides: {
              tooltip: {
                backgroundColor: colors.deep,
                color: colors.onDeep,
                fontSize: '0.78rem',
                borderRadius: radii.sm,
              },
            },
          },

          MuiLink: {
            defaultProps: { underline: 'hover' },
            styleOverrides: { root: { color: colors.primary, fontWeight: 500 } },
          },
        },
      }),
    []
  );

  return (
    <CacheProvider value={cache}>
      <ThemeProvider theme={theme}>{children}</ThemeProvider>
    </CacheProvider>
  );
}
