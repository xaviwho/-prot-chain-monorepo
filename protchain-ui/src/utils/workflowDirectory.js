/**
 * Server-only helpers for the on-disk directory that backs a workflow.
 *
 * Workflow IDs come from a Postgres sequence, so they are small integers that
 * restart at 1 whenever the database is reset or a second deployment is stood
 * up against the same uploads volume. The directory that holds a workflow's
 * structure, results and blockchain.json is keyed on nothing but that integer.
 *
 * The consequence is that a brand-new workflow could open onto another run's
 * directory and present its results — and its on-chain transaction hashes — as
 * its own. For a system whose claim is that a result is tied to the method and
 * the ledger entry that produced it, silently adopting someone else's record is
 * the worst failure available: the provenance would look intact and be wrong.
 *
 * So a new workflow claims its directory. Anything already there is moved
 * aside, never deleted and never adopted.
 */

import fs from 'fs';
import { getWorkflowPath, assertValidWorkflowId } from './pathUtils';

/**
 * Claim the directory for a newly created workflow.
 *
 * If a directory for this ID already exists and holds anything, it belongs to
 * an earlier workflow that happened to receive the same ID. It is renamed to
 * `<id>.orphaned-<timestamp>` so the files survive for inspection, and the new
 * workflow starts on empty ground.
 *
 * @param {string|number} workflowId
 * @returns {{claimed: boolean, archivedTo?: string, error?: string}}
 */
export function claimWorkflowDirectory(workflowId) {
  let id;
  try {
    id = assertValidWorkflowId(String(workflowId));
  } catch (e) {
    return { claimed: false, error: 'Invalid workflow ID' };
  }

  const dir = getWorkflowPath(id);

  try {
    if (!fs.existsSync(dir)) {
      return { claimed: true };
    }

    const entries = fs.readdirSync(dir);
    if (entries.length === 0) {
      return { claimed: true };
    }

    const stamp = new Date().toISOString().replace(/[:.]/g, '-');
    const archive = `${dir}.orphaned-${stamp}`;
    fs.renameSync(dir, archive);

    console.warn(
      `[workflow] Workflow ${id} was created onto an existing directory holding ` +
        `${entries.length} file(s) from an earlier run. Moved to ${archive}. ` +
        `The new workflow starts with no stages completed.`
    );

    return { claimed: true, archivedTo: archive };
  } catch (error) {
    // A failure here must not block workflow creation, but it does mean the
    // new workflow may show another run's stages. Say so in the log.
    console.error(
      `[workflow] Could not claim the directory for workflow ${id}: ${error.message}. ` +
        `This workflow may display results belonging to an earlier run.`
    );
    return { claimed: false, error: error.message };
  }
}

export default claimWorkflowDirectory;
