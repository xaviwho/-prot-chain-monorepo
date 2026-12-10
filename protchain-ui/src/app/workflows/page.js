'use client';

import { useState, useEffect } from 'react';
import Link from 'next/link';
import OnboardingManager from '../../components/OnboardingManager';
import {
  Alert,
  Button,
  Card,
  Chip,
  Dialog,
  EmptyState,
  Field,
  IconButton,
} from '@/components/ui';
import { stageState } from '@/lib/designTokens.mjs';

/** The pipeline, in order. Shared by the progress bar and the stage legend. */
const STAGE_ORDER = [
  { id: 'structure_preparation', label: 'Structure Preparation', short: 'Structure' },
  { id: 'binding_site_analysis', label: 'Binding Site Analysis', short: 'Cavities' },
  { id: 'virtual_screening', label: 'Virtual Screening', short: 'Screening' },
  { id: 'molecular_dynamics', label: 'Molecular Dynamics', short: 'Dynamics' },
  { id: 'lead_optimization', label: 'Lead Optimization', short: 'Optimisation' },
];

function TrashIcon() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
      <path d="M3 6h18M8 6V4h8v2M19 6l-1 14H6L5 6" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

export default function WorkflowsPage() {
  // Initialize workflows from localStorage if available
  const getInitialWorkflows = () => {
    if (typeof window !== 'undefined') {
      try {
        const cached = localStorage.getItem('cachedWorkflows');
        if (cached) {
          return JSON.parse(cached);
        }
      } catch (e) {
        // Ignore corrupt cache
      }
    }
    return [];
  };

  const [workflows, setWorkflows] = useState(getInitialWorkflows);
  const [showNewWorkflowDialog, setShowNewWorkflowDialog] = useState(false);
  const [showDeleteDialog, setShowDeleteDialog] = useState(false);
  const [workflowToDelete, setWorkflowToDelete] = useState(null);
  const [newWorkflowName, setNewWorkflowName] = useState('');
  const [newWorkflowDescription, setNewWorkflowDescription] = useState('');
  const [error, setError] = useState(null);
  const [invalidToken, setInvalidToken] = useState(false);
  const [userId, setUserId] = useState(null);
  const [blockchainStatuses, setBlockchainStatuses] = useState({});

  const handleLogout = () => {
    localStorage.removeItem('token');
    window.location.href = '/';
  };

  const fetchWorkflows = async () => {
    try {
      const cachedWorkflows = localStorage.getItem('cachedWorkflows');
      if (cachedWorkflows) {
        try {
          setWorkflows(JSON.parse(cachedWorkflows));
        } catch (e) {
          // Ignore corrupt cache
        }
      }

      let token = localStorage.getItem('token');
      if (!token) {
        const cookies = document.cookie.split(';');
        const tokenCookie = cookies.find((c) => c.trim().startsWith('token='));
        if (tokenCookie) {
          token = tokenCookie.split('=')[1];
        }
      }

      if (!token || token.split('.').length !== 3) {
        setError('Authentication error - please log out and log in again');
        setInvalidToken(true);
        return;
      }

      try {
        const payload = JSON.parse(atob(token.split('.')[1]));
        if (payload.user_id) {
          setUserId(payload.user_id);
        }
      } catch (e) {
        // JWT payload parse failed — non-critical
      }

      const timestamp = new Date().getTime();
      const res = await fetch(`/api/v1/workflows?_=${timestamp}`, {
        method: 'GET',
        headers: {
          Authorization: `Bearer ${token}`,
          'Content-Type': 'application/json',
        },
        cache: 'no-store',
        credentials: 'include',
      });

      if (!res.ok) {
        if (res.status === 401) {
          setError('Authentication error - please log out and log in again');
          setInvalidToken(true);
          return;
        }
        throw new Error(`Failed to fetch workflows: ${res.status} ${res.statusText}`);
      }

      const responseText = await res.text();
      let data;
      try {
        data = JSON.parse(responseText);
      } catch (jsonError) {
        throw new Error('Invalid response format from server');
      }

      let workflowData = [];
      if (data === null || data === undefined) {
        workflowData = [];
      } else if (Array.isArray(data)) {
        workflowData = data;
      } else if (data && typeof data === 'object') {
        if (Array.isArray(data.data)) {
          workflowData = data.data;
        } else if (data.success === true && data.data === null) {
          workflowData = [];
        } else if (data.success === true && typeof data.data === 'object' && !Array.isArray(data.data)) {
          workflowData = [data.data];
        } else if (Array.isArray(data.payload)) {
          workflowData = data.payload;
        } else if (Array.isArray(data.workflows)) {
          workflowData = data.workflows;
        } else if (data.id && data.name) {
          workflowData = [data];
        } else {
          setError('Could not retrieve workflows from server response');
        }
      }

      if (workflowData && workflowData.length > 0) {
        const sanitizedWorkflows = workflowData.map((w) => ({
          id: w.id,
          name: w.name || 'Unnamed Workflow',
          description: w.description || '',
          status: w.status || 'draft',
          created_at: w.created_at || new Date().toISOString(),
          updated_at: w.updated_at || w.created_at || new Date().toISOString(),
        }));

        localStorage.setItem('cachedWorkflows', JSON.stringify(sanitizedWorkflows));
        setWorkflows(sanitizedWorkflows);
        setError(null);
      } else if (workflowData) {
        setWorkflows([]);
        setError(null);
      }
    } catch (err) {
      setError(err.message);
    }
  };

  useEffect(() => {
    fetchWorkflows();

    const handleStorageChange = (event) => {
      if (event.key === 'cachedWorkflows' && event.newValue) {
        try {
          setWorkflows(JSON.parse(event.newValue));
        } catch (e) {
          // Ignore corrupt data from other tabs
        }
      }
    };

    window.addEventListener('storage', handleStorageChange);
    return () => window.removeEventListener('storage', handleStorageChange);
  }, []);

  // Per-stage commit status, used for the progress segments on each card
  useEffect(() => {
    if (workflows.length === 0) return;
    const fetchStatuses = async () => {
      const statuses = {};
      await Promise.all(
        workflows.map(async (w) => {
          try {
            const res = await fetch(`/api/workflow/${w.id}/blockchain-status`);
            if (res.ok) {
              const data = await res.json();
              statuses[w.id] = data.stages || {};
            }
          } catch (_) {
            /* ignore */
          }
        })
      );
      setBlockchainStatuses(statuses);
    };
    fetchStatuses();
  }, [workflows]);

  const handleCreateWorkflow = async () => {
    try {
      if (!newWorkflowName) {
        throw new Error('Workflow name is required');
      }
      setError(null);

      const token = localStorage.getItem('token');

      if (!token || token.split('.').length !== 3) {
        setError('Authentication error - please log out and log in again');
        setInvalidToken(true);
        return;
      }

      const response = await fetch(`/api/v1/workflows`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({
          name: newWorkflowName || 'New Workflow',
          description: newWorkflowDescription || 'A new protein analysis workflow',
        }),
      });

      if (!response.ok) {
        let detail = 'Failed to create workflow';
        try {
          const data = await response.json();
          detail = data?.error || data?.message || detail;
        } catch (_) {
          try {
            detail = await response.text();
          } catch (_) {
            // Fallback to default error
          }
        }
        throw new Error(detail);
      }

      const responseData = await response.json();

      let createdWorkflow = null;
      if (responseData?.success === true && responseData?.data) {
        createdWorkflow = responseData.data;
      } else if (responseData?.id) {
        createdWorkflow = responseData;
      } else if (responseData?.data?.id) {
        createdWorkflow = responseData.data;
      }

      if (createdWorkflow) {
        const currentWorkflows = [...(workflows || [])];
        const newWorkflows = [createdWorkflow, ...currentWorkflows];

        localStorage.setItem('cachedWorkflows', JSON.stringify(newWorkflows));
        setWorkflows(newWorkflows);
      }
      setNewWorkflowName('');
      setNewWorkflowDescription('');
      setShowNewWorkflowDialog(false);
    } catch (err) {
      setError(err.message);
    }
  };

  const openDeleteDialog = (workflow) => {
    setWorkflowToDelete(workflow);
    setShowDeleteDialog(true);
  };

  const closeDeleteDialog = () => {
    setWorkflowToDelete(null);
    setShowDeleteDialog(false);
  };

  const handleDeleteWorkflow = async () => {
    if (!workflowToDelete) return;

    try {
      const token = localStorage.getItem('token');
      const res = await fetch(`/api/v1/workflows/${workflowToDelete.id}`, {
        method: 'DELETE',
        headers: {
          Authorization: `Bearer ${token}`,
        },
      });

      if (!res.ok) {
        let detail = 'Failed to delete workflow';
        try {
          const data = await res.json();
          detail = data?.error || data?.message || detail;
        } catch (_) {
          try {
            const text = await res.text();
            if (text) detail = `${detail} (status ${res.status}): ${text}`;
          } catch (_) {}
        }
        throw new Error(detail);
      }

      setWorkflows(workflows.filter((w) => w.id !== workflowToDelete.id));
      closeDeleteDialog();
    } catch (err) {
      setError(err.message);
    }
  };

  /**
   * How far a workflow has run.
   *
   * A stage counts as done only once it carries a commit, so the bar reports
   * what is on the ledger rather than what the UI hopes has happened.
   */
  const getStageProgress = (workflow) => {
    const bcStages = blockchainStatuses[workflow.id] || {};

    const statusMap = {
      structure_processed: 1,
      completed: STAGE_ORDER.length,
    };
    const backendCompleted = statusMap[workflow.status] || 0;

    /*
      A stage that ran and a stage that is on the ledger are different things,
      and this card used to print both as "committed". When a commit fails —
      the node is unreachable, the endpoint drops the request — the stage still
      finishes and the backend still advances its status, so the count would
      claim a ledger entry that does not exist. They are now counted apart:
      `committed` has a transaction hash behind it, `ranOnly` does not.
    */
    let committed = 0;
    let ranOnly = 0;
    let nextLabel = STAGE_ORDER[0].label;
    let stopped = false;

    const segments = STAGE_ORDER.map((stage, i) => {
      const hasRecord = !!bcStages[stage.id]?.txHash;
      const ran = hasRecord || !!bcStages[stage.id] || i < backendCompleted;

      if (ran && !stopped) {
        if (hasRecord) {
          committed++;
          return 'completed';
        }
        ranOnly++;
        return 'caveat';
      }
      if (!stopped) {
        stopped = true;
        nextLabel = stage.label;
        return 'active';
      }
      return 'pending';
    });

    const total = STAGE_ORDER.length;
    const finished = committed + ranOnly;
    const done = finished === total;

    let label;
    if (ranOnly > 0) {
      label = `${ranOnly} ran without a ledger entry`;
    } else if (done) {
      label = 'All stages committed';
    } else {
      label = `Next: ${nextLabel}`;
    }

    return {
      segments,
      committed,
      ranOnly,
      total,
      label,
      tone: ranOnly > 0 ? 'caveat' : done ? 'success' : finished > 0 ? 'info' : 'neutral',
      badge: ranOnly > 0 ? 'Needs attention' : done ? 'Complete' : finished > 0 ? 'In progress' : 'Not started',
    };
  };

  const renderWorkflowCard = (workflow) => {
    const progress = getStageProgress(workflow);

    return (
      <Card key={workflow.id} className="flex flex-col">
        <div className="p-6 flex-grow">
          <div className="flex items-start justify-between gap-3 mb-1">
            <h2 className="font-display text-xl font-semibold leading-snug">
              <Link
                href={`/workflows/${workflow.id}`}
                className="text-ink hover:text-primary transition-colors"
              >
                {workflow.name}
              </Link>
            </h2>
            <Chip tone={progress.tone}>{progress.badge}</Chip>
          </div>

          {workflow.description && (
            <p className="text-[13.5px] text-ink-soft leading-relaxed mb-4 line-clamp-2">
              {workflow.description}
            </p>
          )}

          {/* One segment per stage. Colour means state, not position. */}
          <div className="flex gap-1 mb-2.5" aria-hidden="true">
            {progress.segments.map((state, i) => (
              <span
                key={STAGE_ORDER[i].id}
                className="flex-grow h-1.5 rounded-full"
                style={{ background: stageState[state].color }}
              />
            ))}
          </div>
          <p className="text-[12.5px] text-ink-muted">
            <span className="font-mono">
              {progress.committed}/{progress.total}
            </span>{' '}
            stages committed · {progress.label}
          </p>
        </div>

        <div className="px-6 py-4 border-t border-hairline flex items-center gap-3">
          <span className="text-[12.5px] text-ink-muted flex-grow min-w-0 truncate">
            Updated {new Date(workflow.updated_at || workflow.created_at).toLocaleDateString()}
          </span>
          <Button as={Link} href={`/workflows/${workflow.id}`} size="sm">
            Open
          </Button>
          <IconButton
            label={`Delete workflow ${workflow.name}`}
            tone="danger"
            onClick={() => openDeleteDialog(workflow)}
          >
            <TrashIcon />
          </IconButton>
        </div>
      </Card>
    );
  };

  return (
    <div className="max-w-content mx-auto px-6 sm:px-10 py-10">
      {error && (
        <Alert
          severity="error"
          className="mb-6"
          onClose={() => setError(null)}
          action={
            invalidToken && (
              <Button variant="secondary" size="sm" onClick={handleLogout}>
                Re-login
              </Button>
            )
          }
        >
          {error}
        </Alert>
      )}

      <div className="flex flex-wrap gap-5 items-end justify-between mb-8">
        <div>
          <h1 className="font-display text-[38px] font-semibold tracking-[-0.02em] leading-tight mb-1.5">
            Workflows
          </h1>
          <p className="text-[14.5px] text-ink-soft">
            Each finished stage is written to the ledger with the method that produced it.
          </p>
        </div>
        <div className="flex flex-wrap gap-3">
          <Button as={Link} href="/organizations" variant="secondary">
            Organizations
          </Button>
          <Button onClick={() => setShowNewWorkflowDialog(true)}>New workflow</Button>
        </div>
      </div>

      {workflows.length > 0 ? (
        <div className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
          {workflows.map(renderWorkflowCard)}
        </div>
      ) : (
        <EmptyState
          title="No workflows yet"
          action={<Button onClick={() => setShowNewWorkflowDialog(true)}>Create your first workflow</Button>}
        >
          A workflow holds one target through the pipeline, from structure preparation to
          lead optimisation.
        </EmptyState>
      )}

      <Dialog
        open={showNewWorkflowDialog}
        onClose={() => setShowNewWorkflowDialog(false)}
        title="Create a workflow"
        description="Name it after the target you are studying."
        actions={
          <>
            <Button variant="ghost" onClick={() => setShowNewWorkflowDialog(false)}>
              Cancel
            </Button>
            <Button onClick={handleCreateWorkflow} disabled={!newWorkflowName.trim()}>
              Create
            </Button>
          </>
        }
      >
        <Field
          id="workflow-name"
          label="Workflow name"
          value={newWorkflowName}
          onChange={(e) => setNewWorkflowName(e.target.value)}
          placeholder="e.g. 1ABC Lysozyme Analysis"
          helper="Include a four-character PDB ID, such as 1ABC, and the structure is fetched for you."
        />
        <Field
          id="workflow-description"
          label="Description (optional)"
          multiline
          rows={3}
          value={newWorkflowDescription}
          onChange={(e) => setNewWorkflowDescription(e.target.value)}
          placeholder="What this workflow is for…"
        />
      </Dialog>

      <Dialog
        open={showDeleteDialog}
        onClose={closeDeleteDialog}
        maxWidth="max-w-md"
        title="Delete this workflow?"
        description={
          workflowToDelete
            ? `"${workflowToDelete.name}" and its local records will be removed. Stages already committed stay on the ledger, because the ledger cannot be rewritten.`
            : undefined
        }
        actions={
          <>
            <Button variant="ghost" onClick={closeDeleteDialog}>
              Cancel
            </Button>
            <Button variant="danger" onClick={handleDeleteWorkflow}>
              Delete
            </Button>
          </>
        }
      />

      <OnboardingManager userId={userId} />
    </div>
  );
}
