import { colors, fonts, radii } from './src/lib/designTokens.mjs';

/** @type {import('tailwindcss').Config} */
export default {
  content: [
    './src/pages/**/*.{js,ts,jsx,tsx,mdx}',
    './src/components/**/*.{js,ts,jsx,tsx,mdx}',
    './src/app/**/*.{js,ts,jsx,tsx,mdx}',
  ],
  theme: {
    extend: {
      // Role-named colours, straight from the token file. Use these instead
      // of arbitrary values like bg-[#16a34a], which is what scattered the
      // old palette across the app in the first place.
      colors: {
        paper: colors.paper,
        surface: colors.surface,
        'surface-muted': colors.surfaceMuted,
        banner: colors.banner,
        'banner-border': colors.bannerBorder,

        ink: colors.ink,
        'ink-soft': colors.inkSoft,
        'ink-muted': colors.inkMuted,
        'ink-faint': colors.inkFaint,

        hairline: colors.hairline,
        'hairline-strong': colors.hairlineStrong,

        primary: colors.primary,
        'primary-dark': colors.primaryDark,
        'primary-soft': colors.primarySoft,

        success: colors.success,
        'success-soft': colors.successSoft,
        caveat: colors.caveat,
        'caveat-soft': colors.caveatSoft,
        danger: colors.danger,
        'danger-soft': colors.dangerSoft,

        deep: colors.deep,
        'deep-alt': colors.deepAlt,
        'deep-line': colors.deepLine,
        'on-deep': colors.onDeep,
        'on-deep-muted': colors.onDeepMuted,

        helix: colors.helix,
        sheet: colors.sheet,
        ligand: colors.ligand,
        pocket: colors.pocket,

        // Kept so any remaining `bg-background` / `text-foreground` keeps working.
        background: 'var(--background)',
        foreground: 'var(--foreground)',
      },

      fontFamily: {
        display: [fonts.display],
        sans: [fonts.body],
        mono: [fonts.mono],
      },

      borderRadius: {
        DEFAULT: radii.md,
        sm: radii.sm,
        md: radii.md,
        lg: radii.lg,
        xl: radii.xl,
      },

      // One soft elevation. The interface is otherwise flat and uses borders,
      // so a second shadow would read as a different design language.
      boxShadow: {
        card: '0 1px 2px rgba(22, 38, 29, 0.04)',
        lifted: '0 4px 16px rgba(22, 38, 29, 0.08)',
      },

      maxWidth: {
        content: '1280px',
      },
    },
  },
  plugins: [],
};
