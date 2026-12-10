'use client';

import { useState, useEffect } from 'react';
import { useParams, useRouter } from 'next/navigation';
import Link from 'next/link';
import WorkflowStages from '@/components/WorkflowStages';
import WorkflowResults from '@/components/WorkflowResults';
import AIChatPanel from '@/components/AIChatPanel';
import ResearchContext from '@/components/ResearchContext';
import { Alert, Button, Chip, EmptyState, Spinner, Tabs } from '@/components/ui';

const TABS = [
  { value: 0, label: 'Pipeline' },
  { value: 1, label: 'Results' },
  { value: 2, label: 'Research context' },
];

function TabPanel({ children, value, index }) {
  if (value !== index) return null;
  return (
    <div role="tabpanel" className="py-7">
      {children}
    </div>
  );
}

function BackIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
      <path d="M19 12H5M12 19l-7-7 7-7" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

export default function WorkflowDetailPage() {
  const [workflow, setWorkflow] = useState(null);
  const [results, setResults] = useState(null);
  const [stage, setStage] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [activeTab, setActiveTab] = useState(0);
  const [proteinInfo, setProteinInfo] = useState(null);
  const [chatOpen, setChatOpen] = useState(false);
  const [stageError, setStageError] = useState(null);
  const [stageLoading, setStageLoading] = useState(null);
  const params = useParams();
  const router = useRouter();

  useEffect(() => {
    const fetchWorkflow = async () => {
      try {
        const token = localStorage.getItem('token');
        const headers = {};
        if (token) {
          headers.Authorization = `Bearer ${token}`;
        }

        const response = await fetch(`/api/v1/workflows/${params.id}`, { headers });
        if (!response.ok) {
          throw new Error(`Failed to fetch workflow: ${response.statusText}`);
        }
        const responseData = await response.json();

        const workflowData = responseData.data || responseData;

        setWorkflow(workflowData);
        setStage(workflowData.stage || 'structure_preparation');

        const proteinName = extractProteinName(workflowData.name);
        setProteinInfo({
          name: proteinName,
          pdbId: extractPDBId(workflowData.name) || 'Unknown',
          description: getProteinDescription(proteinName),
        });
      } catch (err) {
        setError(err.message);
      } finally {
        setLoading(false);
      }
    };

    if (params.id) {
      fetchWorkflow();
    }
  }, [params.id]);

  const extractProteinName = (workflowName) => {
    if (workflowName?.toLowerCase().includes('amyloid')) return 'Amyloid Beta';
    if (workflowName?.toLowerCase().includes('insulin')) return 'Insulin';
    if (workflowName?.toLowerCase().includes('hemoglobin')) return 'Hemoglobin';
    if (workflowName?.toLowerCase().includes('lysozyme')) return 'Lysozyme';
    return 'Unknown Protein';
  };

  const extractPDBId = (workflowName) => {
    const pdbMatch = workflowName?.match(/[0-9][A-Za-z0-9]{3}/);
    return pdbMatch ? pdbMatch[0].toUpperCase() : null;
  };

  const getProteinDescription = (proteinName) => {
    const descriptions = {
      'Amyloid Beta': "Peptide associated with Alzheimer's disease pathology",
      Insulin: 'Hormone regulating glucose metabolism',
      Hemoglobin: 'Oxygen-carrying protein in red blood cells',
      Lysozyme: 'Antimicrobial enzyme found in secretions',
      'Unknown Protein': 'Protein structure for drug discovery analysis',
    };
    return descriptions[proteinName] || 'Protein structure for analysis';
  };

  const getWorkflowTitle = () => {
    if (!workflow) return 'Loading…';

    let pdbId = null;

    if (workflow.results) {
      try {
        const resultsData =
          typeof workflow.results === 'string' ? JSON.parse(workflow.results) : workflow.results;
        pdbId = resultsData?.pdb_id || resultsData?.pdbId || resultsData?.Pdb_Id;
      } catch (e) {
        // Results are not JSON — fall through to the workflow name
      }
    }

    if (!pdbId) {
      pdbId = extractPDBId(workflow.name);
    }

    return workflow.name || pdbId || 'Workflow';
  };

  /**
   * The stage label shown in the header.
   *
   * Previously every stage reported colour "success", so the chip looked like
   * a verdict while only ever naming where the run had got to. It is now a
   * neutral position marker, and the stage cards below carry the real state.
   */
  const getStageLabel = () => {
    const labels = {
      structure_preparation: 'Structure preparation',
      binding_site_analysis: 'Binding site analysis',
      virtual_screening: 'Virtual screening',
      molecular_dynamics: 'Molecular dynamics',
      lead_optimization: 'Lead optimisation',
    };
    return labels[stage] || 'Not started';
  };

  const cacheStageResults = (stageId, stageResults) => {
    try {
      const cached = JSON.parse(localStorage.getItem('stageResults') || '{}');
      if (!cached[params.id]) cached[params.id] = {};
      cached[params.id][stageId] = stageResults;
      localStorage.setItem('stageResults', JSON.stringify(cached));
    } catch (e) {
      // localStorage full or corrupt — ignore
    }
  };

  const handleStructureAnalysisComplete = (analysisResults) => {
    setResults(analysisResults);
    setStage('structure_preparation');
    cacheStageResults('structure_preparation', analysisResults);
    setActiveTab(1);
  };

  const handleBindingSiteAnalysisComplete = (analysisResults) => {
    setResults(analysisResults);
    setStage('binding_site_analysis');
    cacheStageResults('binding_site_analysis', analysisResults);
    setActiveTab(1);
  };

  const handleVirtualScreeningComplete = (screeningResults) => {
    const merged = { ...results, virtual_screening: screeningResults };
    setResults(merged);
    setStage('virtual_screening');
    cacheStageResults('virtual_screening', merged);
    setActiveTab(1);
  };

  const handleMolecularDynamicsComplete = (mdResults) => {
    const merged = { ...results, molecular_dynamics: mdResults };
    setResults(merged);
    setStage('molecular_dynamics');
    cacheStageResults('molecular_dynamics', merged);
    setActiveTab(1);
  };

  const handleLeadOptimizationComplete = (loResults) => {
    const merged = { ...results, lead_optimization: loResults };
    setResults(merged);
    setStage('lead_optimization');
    cacheStageResults('lead_optimization', merged);
    setActiveTab(1);
  };

  /**
   * Open a completed stage's results.
   *
   * This used to read the localStorage cache and, when it found nothing,
   * return silently — so clicking a stage completed in an earlier session, in
   * another browser, or by anyone else did precisely nothing and gave no
   * reason. The cache is now only the fast path: a miss falls back to the
   * stored results on the server, and a failure says so.
   */
  const handleStageClick = async (stageId) => {
    setStageError(null);

    try {
      const cached = JSON.parse(localStorage.getItem('stageResults') || '{}');
      const cachedResults = cached[params.id]?.[stageId];
      if (cachedResults) {
        setResults(cachedResults);
        setStage(stageId);
        setActiveTab(1);
        return;
      }
    } catch (e) {
      // A corrupt cache is not a reason to stop; fall through to the server.
    }

    setStageLoading(stageId);
    try {
      const token = localStorage.getItem('token');
      const headers = {};
      if (token) headers.Authorization = `Bearer ${token}`;

      const response = await fetch(`/api/workflow/${params.id}/results`, { headers });
      if (!response.ok) {
        throw new Error(
          response.status === 404
            ? 'No stored results were found for this workflow.'
            : `The server returned ${response.status}.`
        );
      }

      const stored = await response.json();
      setResults(stored);
      setStage(stageId);
      cacheStageResults(stageId, stored);
      setActiveTab(1);
    } catch (err) {
      setStageError(
        `Could not open the results for this stage. ${err.message} ` +
          'The stage is recorded as complete, so the results exist somewhere — ' +
          'they are just not reachable from here.'
      );
    } finally {
      setStageLoading(null);
    }
  };

  if (loading) {
    return (
      <div className="max-w-content mx-auto px-6 sm:px-10 py-10">
        <div className="flex items-center justify-center gap-3 min-h-[50vh] text-ink-muted">
          <Spinner size={28} label="Loading workflow" />
          <p className="text-[15px]">Loading workflow…</p>
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="max-w-content mx-auto px-6 sm:px-10 py-10">
        <Alert severity="error" className="mb-5">
          <strong className="font-semibold">Could not load this workflow.</strong> {error}
        </Alert>
        <Button variant="secondary" onClick={() => router.push('/workflows')}>
          <BackIcon /> Back to workflows
        </Button>
      </div>
    );
  }

  if (!workflow) {
    return (
      <div className="max-w-content mx-auto px-6 sm:px-10 py-10">
        <Alert severity="warning" className="mb-5">
          Workflow not found.
        </Alert>
        <Button variant="secondary" onClick={() => router.push('/workflows')}>
          <BackIcon /> Back to workflows
        </Button>
      </div>
    );
  }

  const createdLabel = (() => {
    if (workflow.created_at) {
      const date = new Date(workflow.created_at);
      if (!Number.isNaN(date.getTime())) return date.toLocaleDateString();
    }
    return null;
  })();

  return (
    <div className="max-w-content mx-auto px-6 sm:px-10 py-8">
      <Link
        href="/workflows"
        className="inline-flex items-center gap-2 text-[13.5px] font-medium text-ink-muted hover:text-ink mb-5 min-h-[44px]"
      >
        <BackIcon /> Back to workflows
      </Link>

      <header className="pb-7 border-b border-hairline mb-1">
        <h1 className="font-display text-[36px] font-semibold tracking-[-0.02em] leading-tight mb-2">
          {getWorkflowTitle()}
        </h1>
        <p className="text-[14.5px] text-ink-soft mb-4 max-w-[70ch]">
          {proteinInfo?.description || 'Protein structure analysis and drug discovery pipeline.'}
        </p>
        <div className="flex flex-wrap gap-2">
          <Chip tone="info">{getStageLabel()}</Chip>
          {proteinInfo?.pdbId !== 'Unknown' && <Chip>PDB {proteinInfo.pdbId}</Chip>}
          {createdLabel && <Chip>Created {createdLabel}</Chip>}
        </div>
      </header>

      <Tabs value={activeTab} onChange={setActiveTab} items={TABS} />

      <TabPanel value={activeTab} index={0}>
        {stageError && (
          <Alert severity="error" className="mb-5" onClose={() => setStageError(null)}>
            {stageError}
          </Alert>
        )}
        {stageLoading && (
          <div className="flex items-center gap-2.5 mb-5 text-[13.5px] text-ink-muted">
            <Spinner size={16} label="Opening results" /> Opening the stored results…
          </div>
        )}
        <WorkflowStages
          workflowId={params.id}
          currentStage={stage}
          onStructureAnalysisComplete={handleStructureAnalysisComplete}
          onBindingSiteAnalysisComplete={handleBindingSiteAnalysisComplete}
          onVirtualScreeningComplete={handleVirtualScreeningComplete}
          onMolecularDynamicsComplete={handleMolecularDynamicsComplete}
          onLeadOptimizationComplete={handleLeadOptimizationComplete}
          onStageClick={handleStageClick}
        />
      </TabPanel>

      <TabPanel value={activeTab} index={1}>
        {results ? (
          <WorkflowResults
            results={results}
            stage={stage}
            workflow={workflow}
            onProceedToNextStage={(nextStage) => {
              setStage(nextStage);
              setActiveTab(0);
            }}
          />
        ) : (
          <EmptyState
            title="Nothing has been run yet"
            action={<Button onClick={() => setActiveTab(0)}>Go to the pipeline</Button>}
          >
            Run a stage and its results appear here, together with the record of the
            method that produced them.
          </EmptyState>
        )}
      </TabPanel>

      <TabPanel value={activeTab} index={2}>
        <ResearchContext
          pdbId={proteinInfo?.pdbId !== 'Unknown' ? proteinInfo?.pdbId : null}
          proteinName={proteinInfo?.name !== 'Unknown Protein' ? proteinInfo?.name : null}
        />
      </TabPanel>

      {/* Assistant launcher */}
      <button
        type="button"
        onClick={() => setChatOpen(true)}
        aria-label="Open the research assistant"
        className="fixed bottom-6 right-6 z-[90] inline-flex items-center gap-2 bg-ink text-paper rounded-full pl-5 pr-6 py-4 min-h-[52px] shadow-lifted hover:bg-black transition-colors"
      >
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
          <path d="M21 12a8 8 0 0 1-8 8H7l-4 3V12a8 8 0 0 1 8-8h2a8 8 0 0 1 8 8Z" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
        <span className="text-[14px] font-semibold">Ask</span>
      </button>

      <AIChatPanel
        open={chatOpen}
        onClose={() => setChatOpen(false)}
        workflowId={params.id}
        workflowResults={results}
        stage={stage}
        workflow={workflow}
      />
    </div>
  );
}
