'use client';

/**
 * Line-art icons for the pipeline stages.
 *
 * These replace the Material icon set, which drew from a generic product
 * vocabulary (a magnifying glass for screening, a trending-up arrow for lead
 * optimisation) that said nothing about what the stage does. Each icon here
 * is a flat drawing of the thing itself: a helix, a pocket on a surface, a
 * compound grid against a target, a trajectory, a compound being refined.
 *
 * They are stroked with currentColor at 1.6 so they sit at the same visual
 * weight as the body text around them.
 */

const base = {
  width: 22,
  height: 22,
  viewBox: '0 0 24 24',
  fill: 'none',
  stroke: 'currentColor',
  strokeWidth: 1.6,
  strokeLinecap: 'round',
  strokeLinejoin: 'round',
  'aria-hidden': true,
};

/* A double helix — structure preparation. */
function HelixIcon(props) {
  return (
    <svg {...base} {...props}>
      <path d="M8 3c0 4 8 5 8 9s-8 5-8 9" />
      <path d="M16 3c0 4-8 5-8 9s8 5 8 9" />
      <path d="M9.2 7.5h5.6M9.2 16.5h5.6M8 12h8" />
    </svg>
  );
}

/* A cleft in a surface — binding site analysis. */
function PocketIcon(props) {
  return (
    <svg {...base} {...props}>
      <path d="M3 17c2.5 0 3-5 5-5s2.2 3 4 3 2-6 4.5-6S21 13 21 17" />
      <path d="M3 21h18" />
      <circle cx="12" cy="7.5" r="1.6" />
    </svg>
  );
}

/* Compounds ranked against a target — virtual screening. */
function ScreenIcon(props) {
  return (
    <svg {...base} {...props}>
      <rect x="3" y="4" width="7" height="7" rx="1" />
      <rect x="3" y="14" width="7" height="6" rx="1" />
      <path d="M14 7h7M14 11h5M14 16h7M14 20h4" />
    </svg>
  );
}

/* A trajectory over time — molecular dynamics. */
function TrajectoryIcon(props) {
  return (
    <svg {...base} {...props}>
      <path d="M3 12c2-6 4 6 6 0s4 6 6 0 4 4 6 1" />
      <path d="M3 20h18" />
      <circle cx="6.5" cy="7.5" r="1.3" />
    </svg>
  );
}

/* A compound being refined — lead optimisation. */
function RefineIcon(props) {
  return (
    <svg {...base} {...props}>
      <path d="M9 3v5.2L4.6 17a2 2 0 0 0 1.8 3h5.1" />
      <path d="M15 3v5.2l1.4 2.8" />
      <path d="M7.5 3h9" />
      <path d="M17.5 14.5v6M14.5 17.5h6" />
    </svg>
  );
}

const STAGE_ICONS = {
  structure_preparation: HelixIcon,
  binding_site_analysis: PocketIcon,
  virtual_screening: ScreenIcon,
  molecular_dynamics: TrajectoryIcon,
  lead_optimization: RefineIcon,
};

export function StageIcon({ stage, ...props }) {
  const Icon = STAGE_ICONS[stage] || HelixIcon;
  return <Icon {...props} />;
}

export function CheckIcon(props) {
  return (
    <svg {...base} {...props}>
      <path d="M20 6 9 17l-5-5" />
    </svg>
  );
}

export function PlayIcon(props) {
  return (
    <svg {...base} width={16} height={16} {...props}>
      <path d="M7 4.5 19 12 7 19.5Z" />
    </svg>
  );
}

export function UploadIcon(props) {
  return (
    <svg {...base} width={16} height={16} {...props}>
      <path d="M12 16V4M7.5 8.5 12 4l4.5 4.5" />
      <path d="M4 16v2.5A1.5 1.5 0 0 0 5.5 20h13a1.5 1.5 0 0 0 1.5-1.5V16" />
    </svg>
  );
}

export function LinkIcon(props) {
  return (
    <svg {...base} width={13} height={13} {...props}>
      <path d="M10 13a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1.7 1.7" />
      <path d="M14 11a4 4 0 0 0-5.7 0l-3 3A4 4 0 0 0 11 19.7l1.7-1.7" />
    </svg>
  );
}

export default StageIcon;
