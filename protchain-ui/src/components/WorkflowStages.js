'use client';

import { useState, useEffect } from 'react';
import {
  Alert,
  Button,
  Card,
  CardBody,
  Chip,
  Field,
  ProgressBar,
  Spinner,
  ToggleGroup,
} from '@/components/ui';
import { StageIcon, CheckIcon, PlayIcon, UploadIcon } from '@/components/StageIcons';
import { getIpfsGatewayUrl } from '@/lib/api';
import { colors, stageState } from '@/lib/designTokens.mjs';

export default function WorkflowStages({
  workflowId,
  currentStage,
  onStructureAnalysisComplete,
  onBindingSiteAnalysisComplete,
  onVirtualScreeningComplete,
  onMolecularDynamicsComplete,
  onLeadOptimizationComplete,
  onStageClick,
}) {
  const [pdbId, setPdbId] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [success, setSuccess] = useState(null);
  const [workflowData, setWorkflowData] = useState(null);
  const [completedStages, setCompletedStages] = useState(new Set());
  const [blockchainStages, setBlockchainStages] = useState({});

  // Compound library selection state
  const [compoundSource, setCompoundSource] = useState('fda_approved');
  const [compoundFile, setCompoundFile] = useState(null);
  const [uploadingCompounds, setUploadingCompounds] = useState(false);
  const [customCompoundsReady, setCustomCompoundsReady] = useState(false);
  const [compoundCount, setCompoundCount] = useState(0);
  // Docking method: "physics" (fast scoring) or "vina" (real Vina docking)
  const [dockingMethod, setDockingMethod] = useState('physics');
  const [compoundWarnings, setCompoundWarnings] = useState([]);
  // Which detected pocket to dock into. Rank one is the default because it is
  // the best single guess, but on twelve structures solved with a ligand it is
  // the real site nine times — so the choice belongs to the user, not to an
  // array index.
  const [bindingSites, setBindingSites] = useState([]);
  const [siteIndex, setSiteIndex] = useState(0);

  /*
    Which hetero groups belong in the receptor.

    Preparation keeps catalytic cofactors and drops the rest. That default is
    right more often than not, but no rule gets it right for every target:
    keeping an NAD blocks the site in an NAD-competitive campaign, and a
    conserved bridging water is sometimes part of the pocket. Both are
    comma-separated PDB residue codes, empty meaning "use the defaults".
  */
  const [keepHetero, setKeepHetero] = useState('');
  const [dropHetero, setDropHetero] = useState('');

  const asCodeList = (value) => {
    const codes = value
      .split(',')
      .map((code) => code.trim().toUpperCase())
      .filter(Boolean);
    return codes.length ? codes : undefined;
  };
  // Molecule range selection for large compound libraries
  const [rangeStart, setRangeStart] = useState(1);
  const [rangeEnd, setRangeEnd] = useState(500);
  // MD simulation parameters
  const [mdTemperature, setMdTemperature] = useState(300);
  const [mdSteps, setMdSteps] = useState(5000);
  const [mdMaxCompounds, setMdMaxCompounds] = useState(10);

  // Fetch workflow state on component mount and when workflowId changes
  useEffect(() => {
    const fetchWorkflowState = async () => {
      try {
        const token = localStorage.getItem('token');
        const headers = {};
        if (token) {
          headers.Authorization = `Bearer ${token}`;
        }
        
        const response = await fetch(`/api/v1/workflows/${workflowId}`, { headers });
        if (response.ok) {
          const data = await response.json();
          setWorkflowData(data);
          
          // Update completed stages based on API response
          if (data.completed_stages) {
            setCompletedStages(new Set(data.completed_stages));
          }
          
          // Fetch blockchain status from server
          try {
            const bcResponse = await fetch(`/api/workflow/${workflowId}/blockchain-status`);
            if (bcResponse.ok) {
              const bcData = await bcResponse.json();
              const stages = bcData.stages || {};
              setBlockchainStages(stages);
              data.blockchainByStage = stages;

              // Mark blockchain-committed stages as completed
              const newCompletedStages = new Set(data.completed_stages || []);
              Object.keys(stages).forEach(stageId => {
                if (stages[stageId]?.txHash) {
                  newCompletedStages.add(stageId);
                }
              });
              setCompletedStages(newCompletedStages);
              setWorkflowData({...data});
            }
          } catch (bcError) {
            // Non-fatal — blockchain status not available
          }
        }
      } catch (error) {
      }
    };

    if (workflowId) {
      fetchWorkflowState();
    }
  }, [workflowId]);

  // Refresh blockchain status from server after a stage completes
  const refreshBlockchainStatus = async () => {
    try {
      const bcResponse = await fetch(`/api/workflow/${workflowId}/blockchain-status`);
      if (bcResponse.ok) {
        const bcData = await bcResponse.json();
        const stages = bcData.stages || {};
        setBlockchainStages(stages);

        // Update workflowData with blockchain info
        setWorkflowData(prev => prev ? { ...prev, blockchainByStage: stages } : prev);
      }
    } catch (e) {
      // Non-fatal
    }
  };

  const stages = [
    {
      id: 'structure_preparation',
      title: 'Structure preparation',
      action: 'Prepare structure',
      description: 'Fetch a structure from the PDB, then clean and validate it for use downstream.',
    },
    {
      id: 'binding_site_analysis',
      title: 'Binding site analysis',
      action: 'Find binding sites',
      description: 'Locate candidate pockets on the prepared structure and rank them by druggability.',
    },
    {
      id: 'virtual_screening',
      title: 'Virtual screening',
      action: 'Run screening',
      description: 'Dock a compound library into the chosen pocket and score the poses.',
    },
    {
      id: 'molecular_dynamics',
      title: 'Molecular dynamics',
      action: 'Run simulation',
      description: 'Minimise and simulate the top complexes to see which hold together.',
    },
    {
      id: 'lead_optimization',
      title: 'Lead optimisation',
      action: 'Optimise leads',
      description: 'Assess the surviving compounds on drug-likeness and decide what advances.',
    },
  ];

  /**
   * Colour now means state, not position.
   *
   * Each stage used to carry its own shade from a five-step green ramp
   * (#4CAF50 through #2E7D32), so the colour told you where a stage sat in
   * the list — something the numbering already said — and nothing about
   * whether it had run. A reader could not tell a committed stage from a
   * pending one by colour alone.
   */
  const stageColor = (status) => stageState[status]?.color || stageState.pending.color;

  const getCurrentStageIndex = () => {
    // Use workflow data from API instead of currentStage prop
    const apiCurrentStage = workflowData?.stage || currentStage;
    return stages.findIndex(stage => stage.id === apiCurrentStage);
  };

  const getStageStatus = (stageId) => {
    // Check if stage is completed based on blockchain commits (from server)
    const isBlockchainCommitted = !!blockchainStages[stageId]?.txHash;

    if (isBlockchainCommitted) {
      return 'completed'; // Green checkmark — on-chain
    }

    // Check if stage is completed based on API data
    if (workflowData?.completed_stages?.includes(stageId)) {
      return 'completed';
    }

    // Sequential stage activation logic
    const stageOrder = ['structure_preparation', 'binding_site_analysis', 'virtual_screening', 'molecular_dynamics', 'lead_optimization'];
    const currentStageIndex = stageOrder.indexOf(stageId);

    // Structure preparation is always active initially
    if (stageId === 'structure_preparation') {
      return 'active';
    }

    // For subsequent stages, check if previous stage is completed
    if (currentStageIndex > 0) {
      const previousStage = stageOrder[currentStageIndex - 1];
      const isPreviousCompleted = !!blockchainStages[previousStage]?.txHash || workflowData?.completed_stages?.includes(previousStage);

      if (isPreviousCompleted) {
        return 'active';
      } else {
        return 'pending';
      }
    }

    return 'pending';
  };

  const handleStructureProcessing = async () => {
    if (!pdbId.trim()) {
      setError('Please enter a PDB ID');
      return;
    }

    setLoading(true);
    setError(null);
    setSuccess(null);

    try {
      
      // Get the auth token
      const token = localStorage.getItem('token');
      const headers = {
        'Content-Type': 'application/json',
      };
      if (token) {
        headers.Authorization = `Bearer ${token}`;
      }
      
      const response = await fetch(`/api/workflow/${workflowId}/structure`, {
        method: 'POST',
        headers,
        body: JSON.stringify({
          pdbId: pdbId.trim(),
          stage: 'structure_preparation'
        }),
      });

      if (!response.ok) {
        throw new Error(`Structure processing failed: ${response.statusText}`);
      }

      const results = await response.json();
      
      setSuccess('Structure processed successfully!');
      setCompletedStages(prev => new Set([...prev, 'structure_preparation']));

      // Refresh blockchain status to show tx hash / IPFS on the stage card
      await refreshBlockchainStatus();

      if (onStructureAnalysisComplete) {
        // Include the PDB ID that was searched in the results
        const resultsWithPdbId = {
          ...results,
          pdbId: pdbId.trim().toUpperCase()
        };
        onStructureAnalysisComplete(resultsWithPdbId);
      }
      
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  const handleBindingSiteAnalysis = async () => {
    setLoading(true);
    setError(null);
    setSuccess(null);

    try {
      
      // Get the auth token
      const token = localStorage.getItem('token');
      const headers = {
        'Content-Type': 'application/json',
      };
      if (token) {
        headers.Authorization = `Bearer ${token}`;
      }
      
      const response = await fetch(`/api/workflow/${workflowId}/direct-binding-site-analysis`, {
        method: 'POST',
        headers,
        body: JSON.stringify({
          stage: 'binding_site_analysis'
        }),
      });

      if (!response.ok) {
        throw new Error(`Binding site analysis failed: ${response.statusText}`);
      }

      const results = await response.json();
      
      setSuccess('Binding site analysis completed!');
      setCompletedStages(prev => new Set([...prev, 'binding_site_analysis']));

      // Refresh blockchain status to show tx hash / IPFS on the stage card
      await refreshBlockchainStatus();

      if (onBindingSiteAnalysisComplete) {
        onBindingSiteAnalysisComplete(results);
      }
      
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  // Load the detected pockets so the screening stage can offer a choice.
  useEffect(() => {
    if (!workflowId || !completedStages.has('binding_site_analysis')) return;
    let cancelled = false;
    (async () => {
      try {
        const response = await fetch(`/api/workflow/${workflowId}/results`);
        if (!response.ok) return;
        const data = await response.json();
        const sites =
          data?.results?.binding_site_analysis?.binding_sites ||
          data?.binding_site_analysis?.binding_sites ||
          [];
        if (!cancelled) setBindingSites(Array.isArray(sites) ? sites : []);
      } catch (_) {
        // Not fatal: without the list the stage falls back to rank one, which
        // is what it did before there was a choice at all.
      }
    })();
    return () => { cancelled = true; };
  }, [workflowId, completedStages]);

  const handleVirtualScreening = async () => {
    setLoading(true);
    setError(null);
    setSuccess(null);

    try {
      
      // Get the auth token
      const token = localStorage.getItem('token');
      const headers = {
        'Content-Type': 'application/json',
      };
      if (token) {
        headers.Authorization = `Bearer ${token}`;
      }
      
      const response = await fetch(`/api/workflow/${workflowId}/virtual-screening`, {
        method: 'POST',
        headers,
        body: JSON.stringify({
          compound_library: compoundSource,
          max_compounds: compoundSource === 'custom' ? (rangeEnd - rangeStart + 1) : 50,
          docking_method: dockingMethod,
          binding_site_index: siteIndex,
          keep_hetero: asCodeList(keepHetero),
          drop_hetero: asCodeList(dropHetero),
          compound_range_start: compoundSource === 'custom' ? rangeStart : undefined,
          compound_range_end: compoundSource === 'custom' ? rangeEnd : undefined,
        }),
      });

      if (!response.ok) {
        throw new Error(`Virtual screening failed: ${response.statusText}`);
      }

      const results = await response.json();

      setSuccess(
        results.hits_found != null
          ? `Docking finished. ${results.hits_found} of ${results.compounds_screened ?? '?'} compounds met both the score and the ligand-efficiency threshold.`
          : `Screening finished. ${results.compounds_screened ?? '?'} compounds ranked against this pocket — a ranking, not a prediction of activity.`
      );
      setCompletedStages(prev => new Set([...prev, 'virtual_screening']));

      // Refresh blockchain status to show tx hash / IPFS on the stage card
      await refreshBlockchainStatus();

      // Notify parent with virtual screening results
      if (onVirtualScreeningComplete) {
        onVirtualScreeningComplete(results);
      }
      
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  const handleCompoundUpload = async () => {
    if (!compoundFile) return;
    setUploadingCompounds(true);
    setError(null);

    try {
      const formData = new FormData();
      formData.append('file', compoundFile);

      const token = localStorage.getItem('token');
      const headers = {};
      if (token) headers.Authorization = `Bearer ${token}`;

      const response = await fetch(`/api/workflow/${workflowId}/upload-compounds`, {
        method: 'POST',
        headers,
        body: formData,
      });

      const data = await response.json();

      if (data.success) {
        setCustomCompoundsReady(true);
        setCompoundCount(data.count);
        setCompoundWarnings(data.warnings || []);
        setRangeStart(1);
        setRangeEnd(Math.min(data.count, 500));
        setSuccess(`${data.count} compounds parsed successfully!`);
      } else {
        setError(data.error || 'Failed to parse compounds');
        setCompoundWarnings(data.warnings || []);
      }
    } catch (err) {
      setError(`Compound upload failed: ${err.message}`);
    } finally {
      setUploadingCompounds(false);
    }
  };

  const handleMolecularDynamics = async () => {
    setLoading(true);
    setError(null);
    setSuccess(null);

    try {
      const token = localStorage.getItem('token');
      const headers = { 'Content-Type': 'application/json' };
      if (token) headers.Authorization = `Bearer ${token}`;

      const response = await fetch(`/api/workflow/${workflowId}/molecular-dynamics`, {
        method: 'POST',
        headers,
        body: JSON.stringify({
          temperature: mdTemperature,
          n_steps: mdSteps,
          max_compounds: mdMaxCompounds,
        }),
      });

      if (!response.ok) {
        const errData = await response.json().catch(() => ({}));
        throw new Error(errData.error || `MD simulation failed: ${response.statusText}`);
      }

      const results = await response.json();

      setSuccess(
        `Molecular dynamics completed! ${results.compounds_simulated || 0} compounds simulated, ` +
        `${results.stable_compounds || 0} stable.`
      );
      setCompletedStages(prev => new Set([...prev, 'molecular_dynamics']));

      // Refresh blockchain status to show tx hash / IPFS on the stage card
      await refreshBlockchainStatus();

      if (onMolecularDynamicsComplete) {
        onMolecularDynamicsComplete(results);
      }

    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  const handleLeadOptimization = async () => {
    setLoading(true);
    setError(null);
    setSuccess(null);

    try {
      const token = localStorage.getItem('token');
      const headers = { 'Content-Type': 'application/json' };
      if (token) headers.Authorization = `Bearer ${token}`;

      const response = await fetch(`/api/workflow/${workflowId}/lead-optimization`, {
        method: 'POST',
        headers,
        body: JSON.stringify({
          max_compounds: 20,
        }),
      });

      if (!response.ok) {
        const errData = await response.json().catch(() => ({}));
        throw new Error(errData.error || `Lead optimization failed: ${response.statusText}`);
      }

      const results = await response.json();

      setSuccess(
        `Lead optimization completed! ${results.compounds_analyzed || 0} compounds analyzed, ` +
        `${results.advance_count || 0} ready to advance.`
      );
      setCompletedStages(prev => new Set([...prev, 'lead_optimization']));

      // Refresh blockchain status
      await refreshBlockchainStatus();

      if (onLeadOptimizationComplete) {
        onLeadOptimizationComplete(results);
      }

    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  const handleStageAction = async (stageId) => {
    switch (stageId) {
      case 'structure_preparation':
        await handleStructureProcessing();
        break;
      case 'binding_site_analysis':
        await handleBindingSiteAnalysis();
        break;
      case 'virtual_screening':
        await handleVirtualScreening();
        break;
      case 'molecular_dynamics':
        await handleMolecularDynamics();
        break;
      case 'lead_optimization':
        await handleLeadOptimization();
        break;
      default:
        break;
    }
  };


  const COMPOUND_LIBRARIES = [
    { value: 'fda_approved', label: 'FDA approved (41)' },
    { value: 'fragments', label: 'Fragment set (15)' },
    { value: 'custom', label: 'Upload your own' },
  ];

  const DOCKING_METHODS = [
    { value: 'physics', label: 'Fast scoring' },
    { value: 'vina', label: 'Full docking' },
  ];

  const renderBlockchainRecord = (stage) => {
    const stageData = workflowData?.blockchainByStage?.[stage.id];
    const fallbackData = workflowData?.blockchain;
    const txHash = stageData?.txHash || fallbackData?.transaction_hash;
    const ipfsHash = stageData?.ipfsHash || fallbackData?.ipfs_hash;

    if (!txHash && !ipfsHash) return null;

    return (
      <div className="mb-4 rounded border border-success/30 bg-success-soft px-3 py-2.5">
        <p className="flex items-center gap-1.5 text-[12.5px] font-semibold text-success mb-1.5">
          <CheckIcon width={14} height={14} /> Recorded on chain
        </p>
        <dl className="space-y-1">
          {txHash && (
            <div className="flex items-baseline gap-2 text-[12px]">
              <dt className="text-ink-muted w-10 shrink-0">Tx</dt>
              <dd className="min-w-0">
                <a
                  href={`https://purechain-explorer.onrender.com/tx/${txHash}`}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="font-mono text-primary underline underline-offset-2 break-all"
                >
                  {txHash.substring(0, 16)}…
                </a>
              </dd>
            </div>
          )}
          {ipfsHash && (
            <div className="flex items-baseline gap-2 text-[12px]">
              <dt className="text-ink-muted w-10 shrink-0">IPFS</dt>
              <dd className="min-w-0">
                <a
                  href={`${getIpfsGatewayUrl()}/ipfs/${ipfsHash}`}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="font-mono text-primary underline underline-offset-2 break-all"
                >
                  {ipfsHash.substring(0, 16)}…
                </a>
              </dd>
            </div>
          )}
        </dl>
      </div>
    );
  };

  const renderStageCard = (stage) => {
    const status = getStageStatus(stage.id);
    const isActive = status === 'active';
    const isCompleted = status === 'completed';
    const isDone = isCompleted;
    const isPending = status === 'pending';
    const isClickable = isDone && onStageClick;
    const state = stageState[status] || stageState.pending;

    const actionDisabled =
      loading ||
      (stage.id === 'structure_preparation' && !pdbId.trim()) ||
      (stage.id === 'virtual_screening' && compoundSource === 'custom' && !customCompoundsReady);

    const body = (
      <>
        <div className="flex items-start gap-3 mb-3">
          <span
            className="shrink-0 inline-flex items-center justify-center w-10 h-10 rounded-full"
            style={{
              backgroundColor: isCompleted ? colors.success : state.soft,
              color: isCompleted ? colors.paper : stageColor(status),
            }}
          >
            {isCompleted ? <CheckIcon /> : <StageIcon stage={stage.id} />}
          </span>
          <div className="min-w-0 flex-1">
            <h3 className="font-display text-[18px] font-semibold leading-snug mb-1.5">
              {stage.title}
            </h3>
            <Chip tone={isCompleted ? 'success' : isActive ? 'info' : 'neutral'}>
              {state.label}
            </Chip>
          </div>
        </div>

        <p className="text-[13.5px] text-ink-soft leading-relaxed mb-4">{stage.description}</p>

        {/* Virtual screening options */}
        {stage.id === 'virtual_screening' && isActive && !isDone && (
          <div className="mb-4 space-y-4">
            <div>
              <p className="text-[13px] font-semibold mb-2">Docking method</p>
              <ToggleGroup
                label="Docking method"
                value={dockingMethod}
                onChange={setDockingMethod}
                options={DOCKING_METHODS}
              />
              {dockingMethod === 'vina' && (
                <p className="mt-2 text-[12.5px] text-ink-muted leading-relaxed">
                  Full docking searches for 3D poses rather than scoring a fixed one. It is the
                  more faithful of the two and takes roughly 5–10 minutes on the FDA library.
                </p>
              )}
              {dockingMethod === 'physics' && (
                <p className="mt-2 text-[12.5px] text-ink-muted leading-relaxed">
                  Fast scoring ranks compounds without searching for a pose. Useful for triage,
                  not for a binding claim.
                </p>
              )}
            </div>

            {bindingSites.length > 0 && (
              <div>
                <label
                  htmlFor="binding-site-choice"
                  className="block text-[13px] font-semibold mb-2"
                >
                  Pocket to dock into
                </label>
                <select
                  id="binding-site-choice"
                  value={siteIndex}
                  onChange={(e) => setSiteIndex(Number(e.target.value))}
                  className="w-full rounded border border-hairline-strong bg-surface px-3 py-2 text-[13.5px] min-h-[44px]"
                >
                  {bindingSites.map((site, i) => (
                    <option key={i} value={i}>
                      {`Rank ${i + 1} \u2014 ${Math.round(site.volume)} \u00C5\u00B3, `
                        + `${Array.isArray(site.nearby_residues) ? site.nearby_residues.length : 0} lining residues`
                        + (site.enclosure_score != null ? `, enclosure ${site.enclosure_score}` : '')}
                    </option>
                  ))}
                </select>
                <p className="mt-2 text-[12.5px] text-ink-muted leading-relaxed">
                  Pockets are ranked by volume. On twelve structures solved with their ligand,
                  rank one was the real site nine times and the real site was somewhere in the
                  list eleven times. The scores describe whichever pocket is chosen here.
                </p>
              </div>
            )}

            <details className="rounded border border-hairline-strong px-3 py-2">
              <summary className="text-[13px] font-semibold cursor-pointer">
                Receptor contents
              </summary>
              <p className="mt-2 text-[12.5px] text-ink-muted leading-relaxed">
                Water, buffer and the inhibitor the structure was solved with are
                removed. Catalytic cofactors &mdash; heme, FAD, NAD, PLP, iron&ndash;sulfur
                clusters and the like &mdash; are kept, because the enzyme cannot work
                without them. Docking cytochrome P450cam without its heme put the top
                camphor pose 2.9&nbsp;&Aring; out at rank six; keeping it gives
                0.5&nbsp;&Aring; at rank one.
              </p>
              <div className="mt-3 grid gap-3 sm:grid-cols-2">
                <div>
                  <label htmlFor="keep-hetero" className="block text-[12.5px] font-semibold mb-1">
                    Also keep
                  </label>
                  <input
                    id="keep-hetero"
                    type="text"
                    value={keepHetero}
                    onChange={(e) => setKeepHetero(e.target.value)}
                    placeholder="e.g. HOH, XYZ"
                    className="w-full rounded border border-hairline-strong bg-surface px-3 py-2 text-[13.5px] min-h-[44px]"
                  />
                  <p className="mt-1 text-[12px] text-ink-muted">
                    A cofactor the list does not know, or a conserved bridging water.
                  </p>
                </div>
                <div>
                  <label htmlFor="drop-hetero" className="block text-[12.5px] font-semibold mb-1">
                    Remove anyway
                  </label>
                  <input
                    id="drop-hetero"
                    type="text"
                    value={dropHetero}
                    onChange={(e) => setDropHetero(e.target.value)}
                    placeholder="e.g. NAD"
                    className="w-full rounded border border-hairline-strong bg-surface px-3 py-2 text-[13.5px] min-h-[44px]"
                  />
                  <p className="mt-1 text-[12px] text-ink-muted">
                    For screening against the cofactor site itself, or an apo form.
                  </p>
                </div>
              </div>
            </details>

            <div>
              <p className="text-[13px] font-semibold mb-2">Compound library</p>
              <ToggleGroup
                label="Compound library"
                value={compoundSource}
                onChange={(val) => {
                  setCompoundSource(val);
                  setError(null);
                }}
                options={COMPOUND_LIBRARIES}
              />
            </div>

            {compoundSource === 'custom' && (
              <div className="rounded border border-dashed border-hairline-strong bg-surface-muted p-3">
                {!customCompoundsReady ? (
                  <>
                    <div className="flex flex-wrap items-center gap-2 mb-2">
                      <label
                        className={[
                          'inline-flex items-center gap-2 rounded font-semibold text-[13px] px-3 py-2 min-h-[44px]',
                          'bg-surface text-ink border border-hairline-strong cursor-pointer hover:bg-surface-muted',
                          uploadingCompounds ? 'opacity-50 pointer-events-none' : '',
                        ].join(' ')}
                      >
                        <UploadIcon />
                        <span className="max-w-[16ch] truncate">
                          {compoundFile ? compoundFile.name : 'Choose CSV or SDF'}
                        </span>
                        <input
                          type="file"
                          className="sr-only"
                          accept=".csv,.sdf"
                          disabled={uploadingCompounds}
                          onChange={(e) => setCompoundFile(e.target.files?.[0] || null)}
                        />
                      </label>
                      <Button
                        size="sm"
                        onClick={handleCompoundUpload}
                        disabled={!compoundFile || uploadingCompounds}
                      >
                        {uploadingCompounds ? <Spinner size={16} label="Parsing" /> : 'Upload and parse'}
                      </Button>
                    </div>
                    <p className="text-[12.5px] text-ink-muted leading-relaxed">
                      A CSV needs a <strong className="font-semibold">name</strong> and a{' '}
                      <strong className="font-semibold">smiles</strong> column. Up to 20 MB.
                    </p>
                  </>
                ) : (
                  <div>
                    <div className="flex items-center gap-2 mb-3">
                      <Chip tone="success">{compoundCount} compounds parsed</Chip>
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => {
                          setCustomCompoundsReady(false);
                          setCompoundFile(null);
                          setCompoundCount(0);
                          setCompoundWarnings([]);
                          setRangeStart(1);
                          setRangeEnd(500);
                        }}
                      >
                        Change
                      </Button>
                    </div>

                    <p className="text-[13px] font-semibold mb-2">Which molecules to dock</p>
                    <div className="flex flex-wrap items-end gap-2 mb-1.5">
                      <Field
                        id="range-start"
                        label="From"
                        type="number"
                        className="w-24"
                        min={1}
                        max={compoundCount}
                        value={rangeStart}
                        onChange={(e) => {
                          const v = Math.max(1, Math.min(Number(e.target.value) || 1, compoundCount));
                          setRangeStart(v);
                          if (v > rangeEnd) setRangeEnd(v);
                        }}
                      />
                      <Field
                        id="range-end"
                        label="To"
                        type="number"
                        className="w-24"
                        min={rangeStart}
                        max={compoundCount}
                        value={rangeEnd}
                        onChange={(e) => {
                          const v = Math.max(
                            rangeStart,
                            Math.min(Number(e.target.value) || rangeStart, compoundCount)
                          );
                          setRangeEnd(v);
                        }}
                      />
                      <span className="text-[12.5px] text-ink-muted pb-3">of {compoundCount}</span>
                    </div>
                    <p className="text-[12.5px] text-ink-muted">
                      Will dock{' '}
                      <strong className="font-semibold tnum">
                        {Math.max(0, rangeEnd - rangeStart + 1)}
                      </strong>{' '}
                      molecule{rangeEnd - rangeStart !== 0 ? 's' : ''}.
                    </p>

                    {compoundWarnings.length > 0 && (
                      <Alert severity="warning" className="mt-3">
                        <span className="text-[12.5px]">
                          {compoundWarnings.length} warning
                          {compoundWarnings.length > 1 ? 's' : ''}: {compoundWarnings[0]}
                          {compoundWarnings.length > 1 &&
                            ` (and ${compoundWarnings.length - 1} more)`}
                        </span>
                      </Alert>
                    )}
                  </div>
                )}
              </div>
            )}
          </div>
        )}

        {/* On-chain record for completed stages */}
        {isCompleted && renderBlockchainRecord(stage)}

        {/* Molecular dynamics parameters */}
        {stage.id === 'molecular_dynamics' && isActive && !isDone && (
          <div className="mb-4">
            <p className="text-[12.5px] text-ink-muted leading-relaxed mb-3">
              Minimises and analyses the stability of the top compounds from virtual screening,
              using Lennard-Jones, Coulomb and hydrogen-bond terms.
            </p>
            <div className="grid grid-cols-3 gap-2">
              <Field
                id="md-temperature"
                label="Temp (K)"
                type="number"
                min={200}
                max={500}
                disabled={loading}
                value={mdTemperature}
                onChange={(e) => setMdTemperature(Number(e.target.value))}
              />
              <Field
                id="md-steps"
                label="Steps"
                type="number"
                min={1000}
                max={50000}
                step={1000}
                disabled={loading}
                value={mdSteps}
                onChange={(e) => setMdSteps(Number(e.target.value))}
              />
              <Field
                id="md-max-compounds"
                label="Compounds"
                type="number"
                min={1}
                max={50}
                disabled={loading}
                value={mdMaxCompounds}
                onChange={(e) => setMdMaxCompounds(Number(e.target.value))}
              />
            </div>
          </div>
        )}

        {/* Structure preparation input */}
        {stage.id === 'structure_preparation' && isActive && !isDone && (
          <Field
            id="pdb-id"
            label="PDB ID"
            className="mb-4"
            placeholder="e.g. 1ABC"
            disabled={loading}
            value={pdbId}
            onChange={(e) => setPdbId(e.target.value.toUpperCase())}
          />
        )}

        {isActive && !isDone && (
          <Button
            fullWidth
            onClick={() => handleStageAction(stage.id)}
            disabled={actionDisabled}
          >
            {loading ? <Spinner size={16} label="Running" /> : <PlayIcon />}
            {loading ? 'Running…' : stage.action}
          </Button>
        )}

        {isClickable && (
          <p className="mt-3 text-[12.5px] text-ink-muted">Select this card to see its results.</p>
        )}
      </>
    );

    return (
      <Card
        key={stage.id}
        as={isClickable ? 'button' : 'div'}
        type={isClickable ? 'button' : undefined}
        onClick={isClickable ? () => onStageClick(stage.id) : undefined}
        className={[
          'h-full text-left transition-shadow',
          isActive ? 'border-primary' : '',
          isPending ? 'opacity-60' : '',
          isClickable ? 'w-full cursor-pointer hover:shadow-card' : '',
        ].join(' ')}
      >
        <CardBody className="p-5">{body}</CardBody>
      </Card>
    );
  };

  const total = stages.length;
  const completed = stages.filter((s) => getStageStatus(s.id) === 'completed').length;
  const percentage = total > 0 ? (completed / total) * 100 : 0;

  return (
    <div className="w-full">
      <div className="mb-6">
        <div className="flex flex-wrap items-baseline justify-between gap-2 mb-2">
          <h2 className="font-display text-[22px] font-semibold tracking-[-0.01em]">
            Pipeline
          </h2>
          <p className="text-[13px] text-ink-muted tnum">
            {completed} of {total} stages recorded
          </p>
        </div>
        <ProgressBar value={percentage} label="Pipeline progress" />
      </div>

      {error && (
        <Alert severity="error" className="mb-4" onClose={() => setError(null)}>
          {error}
        </Alert>
      )}

      {success && (
        <Alert severity="success" className="mb-4" onClose={() => setSuccess(null)}>
          {success}
        </Alert>
      )}

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
        {stages.map((stage) => renderStageCard(stage))}
      </div>
    </div>
  );
}
