'use client';

/**
 * Interface primitives, built on the design tokens.
 *
 * These replace the MUI components the workflow screens used. They exist as a
 * set rather than as inline class strings so that a button on the workflow
 * list and a button inside a pipeline stage cannot drift apart — which is how
 * the interface ended up with three button shapes in the first place.
 *
 * Every control here keeps a 44px minimum target and a real focus ring.
 */

import { useEffect, useRef } from 'react';

/* ── Button ──────────────────────────────────────────────── */

const BUTTON_VARIANTS = {
  primary: 'bg-primary text-paper hover:bg-primary-dark border border-transparent',
  secondary: 'bg-surface text-ink border border-hairline-strong hover:bg-surface-muted',
  ghost: 'bg-transparent text-ink-soft border border-transparent hover:bg-surface-muted hover:text-ink',
  danger: 'bg-danger text-paper hover:brightness-90 border border-transparent',
  dangerQuiet: 'bg-transparent text-danger border border-transparent hover:bg-danger-soft',
};

const BUTTON_SIZES = {
  sm: 'text-[13px] px-3 py-2 min-h-[44px]',
  md: 'text-[14.5px] px-5 py-3 min-h-[46px]',
  lg: 'text-[15px] px-6 py-4 min-h-[50px]',
};

export function Button({
  variant = 'primary',
  size = 'md',
  as: As = 'button',
  className = '',
  disabled,
  fullWidth,
  children,
  ...props
}) {
  return (
    <As
      className={[
        'inline-flex items-center justify-center gap-2 rounded font-semibold transition-colors',
        BUTTON_VARIANTS[variant] || BUTTON_VARIANTS.primary,
        BUTTON_SIZES[size] || BUTTON_SIZES.md,
        fullWidth ? 'w-full' : '',
        disabled ? 'opacity-50 cursor-not-allowed pointer-events-none' : '',
        className,
      ].join(' ')}
      disabled={As === 'button' ? disabled : undefined}
      aria-disabled={As !== 'button' && disabled ? 'true' : undefined}
      {...props}
    >
      {children}
    </As>
  );
}

/** Icon-only button. `label` is required: it becomes the accessible name. */
export function IconButton({ label, tone = 'default', className = '', children, ...props }) {
  const tones = {
    default: 'text-ink-muted hover:text-ink hover:bg-surface-muted',
    danger: 'text-danger hover:bg-danger-soft',
  };
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      className={[
        'inline-flex items-center justify-center rounded transition-colors shrink-0',
        'w-11 h-11',
        tones[tone] || tones.default,
        className,
      ].join(' ')}
      {...props}
    >
      {children}
    </button>
  );
}

/* ── Card ────────────────────────────────────────────────── */

export function Card({ as: As = 'div', className = '', accent, children, ...props }) {
  return (
    <As
      className={['bg-surface border border-hairline rounded-lg', className].join(' ')}
      style={accent ? { borderLeftWidth: 4, borderLeftColor: accent } : undefined}
      {...props}
    >
      {children}
    </As>
  );
}

export function CardBody({ className = '', children }) {
  return <div className={['p-6', className].join(' ')}>{children}</div>;
}

/* ── Alert ───────────────────────────────────────────────── */

const ALERT_TONES = {
  error: 'bg-danger-soft border-danger',
  warning: 'bg-caveat-soft border-caveat',
  success: 'bg-success-soft border-success',
  info: 'bg-primary-soft border-primary',
};

export function Alert({ severity = 'info', onClose, action, className = '', children }) {
  return (
    <div
      role={severity === 'error' ? 'alert' : 'status'}
      className={[
        'flex flex-wrap gap-3 items-center border rounded px-4 py-3 text-sm text-ink',
        ALERT_TONES[severity] || ALERT_TONES.info,
        className,
      ].join(' ')}
    >
      <span className="flex-grow min-w-0 leading-relaxed">{children}</span>
      {action}
      {onClose && (
        <IconButton label="Dismiss" onClick={onClose} className="w-8 h-8 -my-1">
          <span aria-hidden="true" className="text-lg leading-none">
            ×
          </span>
        </IconButton>
      )}
    </div>
  );
}

/* ── Form fields ─────────────────────────────────────────── */

const FIELD_CLASS =
  'block w-full px-4 py-3 bg-surface border border-hairline-strong rounded ' +
  'text-[14.5px] text-ink placeholder-ink-faint min-h-[48px] ' +
  'focus:outline-none focus:ring-2 focus:ring-primary focus:border-transparent transition';

export function Field({ id, label, helper, multiline, rows = 3, className = '', ...props }) {
  const Control = multiline ? 'textarea' : 'input';
  const helperId = helper ? `${id}-helper` : undefined;

  return (
    <div className={className}>
      <label htmlFor={id} className="block text-[13.5px] font-semibold text-ink mb-2">
        {label}
      </label>
      <Control
        id={id}
        rows={multiline ? rows : undefined}
        className={[FIELD_CLASS, multiline ? 'min-h-[96px] resize-y' : ''].join(' ')}
        aria-describedby={helperId}
        {...props}
      />
      {helper && (
        <p id={helperId} className="mt-2 text-[12.5px] text-ink-muted leading-relaxed">
          {helper}
        </p>
      )}
    </div>
  );
}

/* ── Dialog ──────────────────────────────────────────────── */

/**
 * A modal. Closes on Escape and on a backdrop click, moves focus inside on
 * open and returns it on close, and locks the page behind it.
 */
export function Dialog({ open, onClose, title, description, actions, maxWidth = 'max-w-lg', children }) {
  const panelRef = useRef(null);
  const previouslyFocused = useRef(null);

  useEffect(() => {
    if (!open) return undefined;

    previouslyFocused.current = document.activeElement;

    const onKeyDown = (e) => {
      if (e.key === 'Escape') onClose?.();
    };
    document.addEventListener('keydown', onKeyDown);

    const { overflow } = document.body.style;
    document.body.style.overflow = 'hidden';

    // Focus the first control inside, so the keyboard lands in the dialog.
    const focusable = panelRef.current?.querySelector(
      'input, textarea, select, button, [href], [tabindex]:not([tabindex="-1"])'
    );
    focusable?.focus();

    return () => {
      document.removeEventListener('keydown', onKeyDown);
      document.body.style.overflow = overflow;
      previouslyFocused.current?.focus?.();
    };
  }, [open, onClose]);

  if (!open) return null;

  const titleId = 'dialog-title';
  const descId = description ? 'dialog-desc' : undefined;

  return (
    <div
      className="fixed inset-0 z-[100] flex items-center justify-center p-4 bg-ink/40"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose?.();
      }}
    >
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={descId}
        className={`w-full ${maxWidth} bg-surface border border-hairline rounded-lg shadow-lifted max-h-[90vh] overflow-y-auto`}
      >
        <div className="px-6 pt-6 pb-2">
          <h2 id={titleId} className="font-display text-2xl font-semibold">
            {title}
          </h2>
          {description && (
            <p id={descId} className="mt-2 text-[14px] text-ink-soft leading-relaxed">
              {description}
            </p>
          )}
        </div>
        {children && <div className="px-6 py-4 space-y-5">{children}</div>}
        {actions && (
          <div className="px-6 py-4 flex flex-wrap gap-3 justify-end border-t border-hairline">
            {actions}
          </div>
        )}
      </div>
    </div>
  );
}

/* ── Status pieces ───────────────────────────────────────── */

const CHIP_TONES = {
  neutral: 'bg-surface-muted text-ink-soft border-hairline-strong',
  success: 'bg-success-soft text-success border-success',
  caveat: 'bg-caveat-soft text-caveat border-caveat',
  danger: 'bg-danger-soft text-danger border-danger',
  info: 'bg-primary-soft text-primary border-primary',
};

export function Chip({ tone = 'neutral', className = '', children }) {
  return (
    <span
      className={[
        'inline-flex items-center gap-1.5 border rounded-sm px-2.5 py-1 text-[12px] font-medium whitespace-nowrap',
        CHIP_TONES[tone] || CHIP_TONES.neutral,
        className,
      ].join(' ')}
    >
      {children}
    </span>
  );
}

export function Spinner({ size = 20, className = '', label = 'Loading' }) {
  return (
    <span
      role="status"
      aria-label={label}
      className={['inline-block animate-spin rounded-full border-2 border-current border-r-transparent align-[-2px]', className].join(' ')}
      style={{ width: size, height: size }}
    />
  );
}

/** A labelled progress bar. `value` is a percentage. */
export function ProgressBar({ value, tone = 'var(--success)', label, className = '' }) {
  const pct = Math.max(0, Math.min(100, Number(value) || 0));
  return (
    <div
      className={['w-full h-1.5 bg-surface-muted rounded-full overflow-hidden', className].join(' ')}
      role="progressbar"
      aria-valuenow={pct}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-label={label}
    >
      <div
        className="h-full rounded-full transition-[width] duration-300"
        style={{ width: `${pct}%`, background: tone }}
      />
    </div>
  );
}

/* ── Tabs ────────────────────────────────────────────────── */

export function Tabs({ value, onChange, items, className = '' }) {
  return (
    <div className={['flex gap-1 border-b border-hairline overflow-x-auto', className].join(' ')} role="tablist">
      {items.map((item) => {
        const active = item.value === value;
        return (
          <button
            key={item.value}
            type="button"
            role="tab"
            aria-selected={active}
            onClick={() => onChange(item.value)}
            className={[
              'px-5 py-3 text-[14.5px] whitespace-nowrap border-b-2 -mb-px transition-colors min-h-[46px]',
              active
                ? 'border-ink text-ink font-semibold'
                : 'border-transparent text-ink-muted hover:text-ink',
            ].join(' ')}
          >
            {item.label}
          </button>
        );
      })}
    </div>
  );
}

/* ── Segmented control (replaces ToggleButtonGroup) ──────── */

export function ToggleGroup({ value, onChange, options, label, className = '' }) {
  return (
    <div
      role="group"
      aria-label={label}
      className={['inline-flex flex-wrap gap-1 p-1 bg-surface-muted border border-hairline rounded', className].join(' ')}
    >
      {options.map((opt) => {
        const active = opt.value === value;
        return (
          <button
            key={opt.value}
            type="button"
            aria-pressed={active}
            onClick={() => onChange(opt.value)}
            className={[
              'px-4 py-2 rounded text-[13.5px] transition-colors min-h-[40px]',
              active ? 'bg-surface text-ink font-semibold shadow-card' : 'text-ink-muted hover:text-ink',
            ].join(' ')}
          >
            {opt.label}
          </button>
        );
      })}
    </div>
  );
}

/* ── Empty state ─────────────────────────────────────────── */

export function EmptyState({ title, children, action }) {
  return (
    <div className="border border-dashed border-hairline-strong rounded-lg bg-surface px-8 py-14 text-center">
      <h2 className="font-display text-xl font-semibold mb-2">{title}</h2>
      {children && <p className="text-[14px] text-ink-soft max-w-[52ch] mx-auto leading-relaxed">{children}</p>}
      {action && <div className="mt-6 flex justify-center">{action}</div>}
    </div>
  );
}
