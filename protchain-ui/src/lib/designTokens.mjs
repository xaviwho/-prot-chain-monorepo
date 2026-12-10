/**
 * ProtChain design tokens — the single source of truth for the interface.
 *
 * Three consumers read this file and must not drift apart:
 *   1. tailwind.config.mjs  — utility classes (bg-paper, text-ink, ...)
 *   2. src/app/globals.css  — CSS custom properties, for hand-written CSS
 *   3. src/components/ThemeRegistry.js — the MUI theme
 *
 * The third matters most right now. Around thirty files import MUI and the
 * app had no ThemeProvider at all, so every one of them rendered in MUI's
 * default blue regardless of what the rest of the interface did. Feeding the
 * MUI theme from the same tokens is what makes the screens that have not been
 * rewritten by hand still look like the same product.
 *
 * Colours are named for their role, not their hue, so a palette change does
 * not require renaming anything.
 */

/**
 * The palette is drawn from laboratory stains and molecular-visualisation
 * convention rather than from a generic product palette: Coomassie blue for
 * actions, a muted SYBR green for verified states, ethidium orange for
 * caveats, ponceau red for failures, over warm archival paper.
 */
export const colors = {
  // Surfaces
  paper: '#F7F5EF',          // app background
  surface: '#FFFFFF',        // cards, tables, inputs
  surfaceMuted: '#F3F0E7',   // table headers, inactive chips
  banner: '#D9E8D2',         // the light green masthead
  bannerBorder: '#BFD6B6',

  // Text on light surfaces
  ink: '#16261D',            // headings and primary text
  inkSoft: '#4A5B52',        // body copy
  inkMuted: '#6B7A72',       // captions, labels (4.5:1 on paper)
  inkFaint: '#9A9486',       // values that were deliberately not computed

  // Lines
  hairline: '#E3DFD2',
  hairlineStrong: '#D5D0C0',

  // Action — Coomassie blue. Reserved for things you can click.
  primary: '#1A4C8B',
  primaryDark: '#123766',
  primarySoft: '#E7EDF5',

  // Verified / committed
  success: '#2F7D5B',
  successSoft: '#E8F2EC',

  // Ran, but with something the reader must know
  caveat: '#D2601A',
  caveatSoft: '#FBF0E8',

  // Failed a check
  danger: '#B23A48',
  dangerSoft: '#FBEDEF',

  // Dark panels: structure viewers, hero, footer
  deep: '#16261D',
  deepAlt: '#101C16',
  deepLine: '#2C3F34',
  onDeep: '#E8F2EC',
  onDeepMuted: '#8FA99B',

  // Molecular rendering, kept here so viewers and legends agree
  helix: '#5FA98A',
  sheet: '#4E95C9',
  ligand: '#E8B04B',
  pocket: '#D2601A',
};

/**
 * Pipeline stage states. WorkflowStages used a five-step green ramp in which
 * every stage had its own colour, so colour carried no information. Here
 * colour means state and nothing else.
 */
export const stageState = {
  completed: { color: colors.success, soft: colors.successSoft, label: 'Committed' },
  caveat: { color: colors.caveat, soft: colors.caveatSoft, label: 'Ran with caveat' },
  active: { color: colors.primary, soft: colors.primarySoft, label: 'Ready to run' },
  pending: { color: '#C9C3B4', soft: colors.surfaceMuted, label: 'Not run' },
  failed: { color: colors.danger, soft: colors.dangerSoft, label: 'Failed' },
};

/**
 * Font stacks. The CSS variables are defined by next/font in layout.js; the
 * fallbacks matter because a stage table must stay legible before the webfont
 * arrives.
 */
export const fonts = {
  display: "var(--font-display), 'Spectral', Georgia, 'Times New Roman', serif",
  body: "var(--font-body), 'IBM Plex Sans', system-ui, -apple-system, sans-serif",
  mono: "var(--font-mono), 'IBM Plex Mono', ui-monospace, 'SFMono-Regular', monospace",
};

export const radii = {
  sm: '3px',
  md: '4px',
  lg: '6px',
  xl: '8px',
  full: '999px',
};

/** Minimum interactive target, per WCAG. Do not lower it. */
export const sizing = {
  touchTarget: '44px',
  control: '48px',
  bannerHeight: '68px',
  contentMax: '1280px',
};

export default { colors, stageState, fonts, radii, sizing };
