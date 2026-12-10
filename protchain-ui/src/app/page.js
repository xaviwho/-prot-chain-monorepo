import Link from 'next/link';

/**
 * The landing page.
 *
 * Rewritten off MUI onto the shared tokens. Three claims from the previous
 * version are not reproduced, because nothing in this repository supports
 * them: "500+ researchers / 50k+ analyses / 99.9% uptime" (never measured),
 * "the only platform" (unverifiable), and "unbreakable" (verification did not
 * recompute a hash until December 2026). What replaced them is the claim the
 * pipeline can actually stand behind.
 */

const features = [
  {
    mark: '01',
    title: 'Methods recorded, not described',
    description:
      'Every committed stage stores the library versions that actually ran, the parameters it used and the random seed. Versions are read from the running image rather than a requirements file, because the two drift apart.',
  },
  {
    mark: '02',
    title: 'Checks that are allowed to fail',
    description:
      'Verification re-reads the chain, fetches the stored record and recomputes both fingerprints. A check that cannot be carried out is reported as undetermined, never quietly counted as a pass.',
  },
  {
    mark: '03',
    title: 'Quantities kept apart',
    description:
      'A docking affinity in kcal/mol and a dimensionless filter score never share a column. A compound that was never docked reads as not docked, instead of carrying a number nothing computed.',
  },
  {
    mark: '04',
    title: 'Built for real structures',
    description:
      'Cavity detection adapts its probe grid to the size of the protein, so structures beyond ten thousand atoms stay tractable, and the grid it chose is written into the record.',
  },
];

const steps = [
  {
    num: '01',
    title: 'Prepare the structure',
    desc: 'Fetch an entry from RCSB or upload a file. Waters and heteroatoms are stripped, and what was removed is reported.',
  },
  {
    num: '02',
    title: 'Find the cavities',
    desc: 'Geometric detection on a probe grid, ranked by a weighted descriptor score whose terms are shown one by one.',
  },
  {
    num: '03',
    title: 'Dock and relax',
    desc: 'A descriptor filter narrows the library, AutoDock Vina docks what survives, and the poses are relaxed in the pocket.',
  },
  {
    num: '04',
    title: 'Commit and verify',
    desc: 'Results and the method record go to IPFS and the ledger, linked to the stage before, ready to be rechecked.',
  },
];

export default function LandingPage() {
  return (
    <div className="bg-paper">
      {/* Hero */}
      <section className="bg-deep text-on-deep">
        <div className="max-w-content mx-auto px-6 sm:px-10 py-16 md:py-[72px] flex flex-wrap gap-12 items-center">
          <div className="flex-[999_1_460px] min-w-0">
            <p className="text-xs tracking-[0.16em] uppercase text-on-deep-muted mb-4">
              Structure-based drug discovery
            </p>
            <h1 className="font-display text-[clamp(2.25rem,5vw,3.5rem)] font-semibold leading-[1.08] tracking-[-0.02em] mb-5 text-on-deep">
              Every result carries the method that made it.
            </h1>
            <p className="text-[17px] leading-relaxed text-on-deep-muted max-w-[58ch] mb-7">
              Run the pipeline from structure to lead, then commit each finished stage
              with the library versions, parameters and random seed that produced it.
              Anyone can recompute the fingerprints and compare them against the ledger.
            </p>

            <div className="flex flex-wrap gap-3 mb-7">
              <Link
                href="/signup"
                className="bg-banner text-ink text-[15px] font-semibold px-6 py-4 rounded min-h-[50px] inline-flex items-center hover:bg-[#cbe0c2] transition-colors"
              >
                Create an account
              </Link>
              <Link
                href="#how-it-works"
                className="border border-[#5A7D6C] text-on-deep text-[15px] font-semibold px-6 py-4 rounded min-h-[50px] inline-flex items-center hover:bg-white/5 transition-colors"
              >
                See how a run works
              </Link>
            </div>

            <div className="flex flex-wrap gap-2.5">
              {['Open method records', 'Seeded and repeatable', 'Ledger-backed'].map((c) => (
                <span
                  key={c}
                  className="text-[12.5px] text-on-deep-muted border border-deep-line px-3 py-1.5 rounded-sm"
                >
                  {c}
                </span>
              ))}
            </div>
          </div>

          <div className="flex-[1_1_340px] min-w-[300px]">
            <div className="bg-deep-alt border border-deep-line rounded-xl p-4">
              <svg
                viewBox="0 0 420 300"
                className="w-full h-auto block"
                role="img"
                aria-label="Protein structure with a highlighted binding cavity and a docked ligand"
              >
                <defs>
                  <radialGradient id="heroGlow" cx="50%" cy="50%" r="50%">
                    <stop offset="0%" stopColor="var(--pocket)" stopOpacity="0.5" />
                    <stop offset="100%" stopColor="var(--pocket)" stopOpacity="0" />
                  </radialGradient>
                </defs>
                <path
                  d="M48 170 C32 104 92 46 164 52 C220 57 246 28 300 42 C364 59 400 110 392 170 C384 232 326 268 262 260 C206 253 176 276 122 262 C74 250 56 212 48 170 Z"
                  fill="#17302A"
                  stroke="var(--deep-line)"
                  strokeWidth="2"
                />
                <path
                  d="M100 176 C112 128 158 116 192 138 C228 161 226 212 188 228 C148 245 110 220 100 176 Z"
                  fill="#132A23"
                  stroke="var(--success)"
                  strokeWidth="1.5"
                  opacity="0.8"
                />
                <path d="M118 148 C150 108 186 110 210 138" fill="none" stroke="var(--helix)" strokeWidth="10" strokeLinecap="round" />
                <path d="M236 86 C282 68 322 90 330 128 C338 166 310 190 274 184" fill="none" stroke="var(--sheet)" strokeWidth="10" strokeLinecap="round" />
                <path d="M330 202 C356 216 384 206 396 182" fill="none" stroke="var(--helix)" strokeWidth="8" strokeLinecap="round" opacity="0.7" />
                <path d="M196 226 C236 246 286 240 318 216" fill="none" stroke="var(--sheet)" strokeWidth="8" strokeLinecap="round" opacity="0.6" />
                <circle cx="150" cy="180" r="66" fill="url(#heroGlow)" />
                <circle cx="150" cy="180" r="44" fill="none" stroke="var(--pocket)" strokeWidth="2.5" strokeDasharray="7 6" />
                <path
                  d="M128 182 L146 166 L170 174 L180 194 L160 208 L136 202 Z"
                  fill="none"
                  stroke="var(--ligand)"
                  strokeWidth="2.5"
                  strokeLinejoin="round"
                />
              </svg>
              <div className="flex flex-wrap gap-3.5 mt-3.5 pt-3.5 border-t border-deep-line">
                {[
                  { k: 'Entry', v: '4HJO' },
                  { k: 'Cavity', v: '1,728 Å³' },
                  { k: 'Best affinity', v: '−8.4 kcal/mol' },
                ].map((r) => (
                  <span key={r.k} className="flex gap-1.5 items-baseline">
                    <span className="text-[11.5px] text-on-deep-muted">{r.k}</span>
                    <span className="font-mono text-xs text-on-deep">{r.v}</span>
                  </span>
                ))}
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* What makes a result checkable */}
      <section className="max-w-content mx-auto px-6 sm:px-10 py-16 md:py-[72px]">
        <h2 className="font-display text-[clamp(1.75rem,3.5vw,2.375rem)] font-semibold tracking-[-0.015em] mb-2.5">
          What makes a result checkable
        </h2>
        <p className="text-base text-ink-soft leading-relaxed max-w-[68ch] mb-9">
          A hash proves bytes have not changed. It says nothing about whether the work
          can be done again. These four things close that gap.
        </p>

        <div className="grid gap-5 sm:grid-cols-2 lg:grid-cols-4">
          {features.map((f) => (
            <div
              key={f.mark}
              className="bg-surface border border-hairline rounded-lg p-6 shadow-card"
            >
              <span className="inline-flex w-10 h-10 rounded items-center justify-center bg-success-soft mb-4">
                <span className="font-mono text-[15px] text-success">{f.mark}</span>
              </span>
              <h3 className="font-display text-xl font-semibold leading-snug mb-2">{f.title}</h3>
              <p className="text-sm text-ink-soft leading-relaxed">{f.description}</p>
            </div>
          ))}
        </div>
      </section>

      {/* How it works */}
      <section id="how-it-works" className="bg-surface-muted border-y border-hairline">
        <div className="max-w-content mx-auto px-6 sm:px-10 py-16 md:py-[72px]">
          <h2 className="font-display text-[clamp(1.75rem,3.5vw,2.375rem)] font-semibold tracking-[-0.015em] mb-2.5">
            How a run works
          </h2>
          <p className="text-base text-ink-soft leading-relaxed max-w-[68ch] mb-9">
            Four steps. Each writes its own record, and each links to the one before it.
          </p>

          <div className="grid gap-4.5 sm:grid-cols-2 lg:grid-cols-4">
            {steps.map((s) => (
              <div
                key={s.num}
                className="bg-surface border border-hairline border-t-[3px] border-t-success rounded p-6"
              >
                <p className="font-mono text-[13px] text-success mb-3.5">{s.num}</p>
                <h3 className="font-display text-[19px] font-semibold leading-snug mb-2">
                  {s.title}
                </h3>
                <p className="text-[13.5px] text-ink-soft leading-relaxed">{s.desc}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* Closing call to action */}
      <section className="max-w-content mx-auto px-6 sm:px-10 py-14 md:py-[72px]">
        <div className="bg-banner rounded-xl px-8 py-11 sm:px-12 flex flex-wrap gap-7 items-center justify-between">
          <div className="flex-[1_1_440px] min-w-0">
            <h2 className="font-display text-3xl font-semibold leading-tight tracking-[-0.013em] mb-2.5">
              Start with one structure
            </h2>
            <p className="text-[15px] text-ink-soft leading-relaxed max-w-[56ch]">
              Fetch an entry from RCSB or upload your own file. The first stage commits
              in under a minute.
            </p>
          </div>
          <Link
            href="/signup"
            className="bg-ink text-paper text-[15px] font-semibold px-7 py-4 rounded min-h-[50px] inline-flex items-center hover:bg-black transition-colors"
          >
            Create an account
          </Link>
        </div>
      </section>

      {/* Footer */}
      <footer className="bg-deep text-on-deep-muted">
        <div className="max-w-content mx-auto px-6 sm:px-10 py-9 flex flex-wrap gap-5 items-center justify-between">
          <span className="font-display text-[19px] font-semibold text-on-deep">ProtChain</span>
          <span className="text-[13px] leading-relaxed">
            Research use only. Predictions require laboratory validation.
          </span>
          <nav className="flex flex-wrap gap-5">
            <Link href="/workflows" className="text-[13px] text-on-deep-muted hover:text-on-deep">
              Workflows
            </Link>
            <Link href="/protein" className="text-[13px] text-on-deep-muted hover:text-on-deep">
              Protein analysis
            </Link>
            <Link href="/login" className="text-[13px] text-on-deep-muted hover:text-on-deep">
              Sign in
            </Link>
          </nav>
        </div>
      </footer>
    </div>
  );
}
