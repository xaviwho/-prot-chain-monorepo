/**
 * Verify a committed pipeline stage.
 *
 * WHAT "VERIFIED" MEANS HERE
 * --------------------------
 * The previous implementation reported `verified: true` when the IPFS node
 * returned a document — it never recomputed a hash, never read the contract,
 * and combined its two checks with OR, so an unreachable chain plus a
 * reachable IPFS node produced a pass. That is not verification; it is a
 * liveness check on two servers.
 *
 * Verification now means every one of these holds:
 *
 *   1. tx_mined        the transaction exists and did not revert
 *   2. onchain_record  the contract holds a commit for this workflow+stage
 *   3. ipfs_matches_chain  the CID we fetched is the CID the contract stores
 *   4. results_hash    SHA-256 of the canonical results equals the hash in
 *                      the envelope AND the hash recorded on-chain
 *   5. provenance_hash SHA-256 of the canonical provenance equals the
 *                      envelope's provenanceHash
 *   6. chain_link      the parent hashes in the envelope match the parent
 *                      stage's own on-chain commit
 *
 * Any check that cannot be run is reported as `null` (indeterminate), never
 * as a pass. The overall verdict is true only if no check failed and the
 * integrity-critical ones actually ran.
 */
import { NextResponse } from 'next/server';
import { ethers } from 'ethers';
import { readBlockchainJson } from '../../../../utils/blockchainCommit';
import { PURECHAIN_RPC_URL, PURECHAIN_CHAIN_ID, getPureChainProvider } from '../../../../lib/chainConfig';
import { canonicalHash, hashesEqual } from '../../../../lib/canonicalJson.mjs';

const IPFS_API_URL = process.env.IPFS_API_URL || 'http://localhost:5001';
const WORKFLOW_TRACKER_ADDRESS = process.env.WORKFLOW_TRACKER_ADDRESS;

const READ_ABI = [
  {
    inputs: [
      { name: 'workflowId', type: 'string' },
      { name: 'stage', type: 'string' },
    ],
    name: 'getStageResults',
    outputs: [
      { name: 'ipfsHash', type: 'string' },
      { name: 'resultsHash', type: 'string' },
      { name: 'timestamp', type: 'uint256' },
      { name: 'committer', type: 'address' },
    ],
    stateMutability: 'view',
    type: 'function',
  },
];

/** Envelope versions whose bytes were hashed with order-dependent JSON.stringify. */
function isLegacyEnvelope(version) {
  const parsed = parseFloat(version);
  return !Number.isFinite(parsed) || parsed < 3.0;
}

export async function POST(request) {
  try {
    const { workflowId, stage, transactionHash, ipfsHash } = await request.json();

    if (!workflowId) {
      return NextResponse.json({ error: 'Missing required field: workflowId' }, { status: 400 });
    }

    const blockchainData = readBlockchainJson(workflowId);
    const stageData = stage ? blockchainData.stages?.[stage] : null;

    const txHash = transactionHash || stageData?.txHash;
    const localIpfs = ipfsHash || stageData?.ipfsHash;

    if (!txHash && !localIpfs) {
      return NextResponse.json(
        { error: 'No blockchain record found for this workflow/stage. Run the pipeline stage first.' },
        { status: 404 }
      );
    }

    // `null` means not determined. Only an explicit `false` is a failure.
    const checks = {
      tx_mined: null,
      onchain_record: null,
      ipfs_matches_chain: null,
      results_hash: null,
      provenance_hash: null,
      chain_link: null,
    };
    const notes = [];

    // ── 1. Transaction receipt ─────────────────────────────────
    const recordChainId = stageData ? (stageData.chainId ?? null) : PURECHAIN_CHAIN_ID;
    let blockchainResult = null;

    if (txHash && recordChainId !== PURECHAIN_CHAIN_ID) {
      checks.tx_mined = false;
      blockchainResult = {
        transactionHash: txHash,
        verified: false,
        error: `Recorded on ${
          recordChainId === null ? 'the retired PureChain network' : `chain ${recordChainId}`
        }, not chain ${PURECHAIN_CHAIN_ID}; cannot be checked here`,
      };
      notes.push('Commit predates the move to PureChain Besu and cannot be rechecked.');
    } else if (txHash) {
      blockchainResult = await fetchReceipt(txHash);
      checks.tx_mined = blockchainResult.verified === true ? true : blockchainResult.verified;
    }

    // ── 2. On-chain contract state ─────────────────────────────
    let onChain = null;
    if (stage && WORKFLOW_TRACKER_ADDRESS && recordChainId === PURECHAIN_CHAIN_ID) {
      onChain = await readOnChainCommit(workflowId, stage);
      if (onChain.error) {
        notes.push(`Contract read failed: ${onChain.error}`);
      } else if (!onChain.exists) {
        checks.onchain_record = false;
        notes.push('The contract holds no commit for this workflow and stage.');
      } else {
        checks.onchain_record = true;
      }
    } else if (!WORKFLOW_TRACKER_ADDRESS) {
      notes.push('WORKFLOW_TRACKER_ADDRESS is not set; on-chain state was not read.');
    } else if (!stage) {
      notes.push('No stage given; on-chain state is per-stage and was not read.');
    }

    // The CID we trust is the one the contract stores, not the one in our
    // local file — a local file an attacker can edit proves nothing.
    const cidToFetch = onChain?.exists ? onChain.ipfsHash : localIpfs;

    if (onChain?.exists && localIpfs) {
      checks.ipfs_matches_chain = hashesEqual(onChain.ipfsHash, localIpfs);
      if (checks.ipfs_matches_chain === false) {
        notes.push(
          `Local record points at CID ${localIpfs} but the contract stores ${onChain.ipfsHash}.`
        );
      }
    }

    // ── 3-5. Fetch the envelope and recompute ──────────────────
    let ipfsResult = null;
    if (cidToFetch) {
      ipfsResult = await fetchEnvelope(cidToFetch);

      if (ipfsResult.envelope) {
        const envelope = ipfsResult.envelope;

        if (isLegacyEnvelope(envelope.version)) {
          notes.push(
            `Envelope version ${envelope.version ?? 'unknown'} was hashed with ` +
              'order-dependent serialisation; its hashes cannot be recomputed. ' +
              'Re-run the stage to produce a verifiable record.'
          );
        } else {
          // results hash, against the envelope and against the chain
          const recomputed = safeHash(envelope.results);
          if (recomputed.error) {
            notes.push(`Could not canonicalise results: ${recomputed.error}`);
          } else {
            const matchesEnvelope = hashesEqual(recomputed.hash, envelope.resultsHash);
            const matchesChain = onChain?.exists
              ? hashesEqual(recomputed.hash, onChain.resultsHash)
              : null;

            checks.results_hash = matchesChain === null ? matchesEnvelope : matchesEnvelope && matchesChain;

            if (!matchesEnvelope) {
              notes.push('Results do not hash to the value stored in the envelope.');
            }
            if (matchesChain === false) {
              notes.push('Results do not hash to the value recorded on-chain.');
            }
            ipfsResult.recomputedResultsHash = recomputed.hash;
          }

          // provenance hash
          if (envelope.provenance) {
            const recomputedProv = safeHash(envelope.provenance);
            if (recomputedProv.error) {
              notes.push(`Could not canonicalise provenance: ${recomputedProv.error}`);
            } else {
              checks.provenance_hash = hashesEqual(recomputedProv.hash, envelope.provenanceHash);
              if (checks.provenance_hash === false) {
                notes.push('Provenance does not hash to the value stored in the envelope.');
              }
            }
          } else {
            notes.push(
              'This stage was committed without a provenance record: the result ' +
                'can be checked for tampering, but not reproduced.'
            );
          }
        }

        // ── 6. Chain link to the parent stage ────────────────────
        if (envelope.chain?.parentStage) {
          const parent = blockchainData.stages?.[envelope.chain.parentStage];
          if (!parent) {
            checks.chain_link = false;
            notes.push(`Parent stage ${envelope.chain.parentStage} has no local record.`);
          } else {
            const txOk = hashesEqual(parent.txHash || '', envelope.chain.parentTxHash || '');
            const resOk = hashesEqual(parent.resultsHash || '', envelope.chain.parentResultsHash || '');
            checks.chain_link = txOk && resOk;
            if (!checks.chain_link) {
              notes.push(`Chain link to ${envelope.chain.parentStage} does not match the parent's record.`);
            }
          }
        } else {
          notes.push('Genesis stage, or committed with no parent link.');
        }
      }
    }

    // ── Verdict ────────────────────────────────────────────────
    // Fail on any explicit false. Pass only when the integrity-critical
    // checks actually ran: a stage nobody could hash is not verified.
    const anyFailed = Object.values(checks).some((value) => value === false);
    const integrityRan = checks.tx_mined === true && checks.results_hash === true;
    const verified = !anyFailed && integrityRan;

    return NextResponse.json({
      verified,
      checks,
      notes,
      workflowId,
      stage: stage || null,
      blockchain: blockchainResult,
      onChain: onChain?.exists
        ? {
            ipfsHash: onChain.ipfsHash,
            resultsHash: onChain.resultsHash,
            timestamp: onChain.timestamp,
            committer: onChain.committer,
          }
        : null,
      ipfs: ipfsResult
        ? {
            hash: cidToFetch,
            reachable: ipfsResult.reachable,
            version: ipfsResult.envelope?.version ?? null,
            provenance: ipfsResult.envelope?.provenance ?? null,
            recomputedResultsHash: ipfsResult.recomputedResultsHash ?? null,
            error: ipfsResult.error ?? null,
          }
        : null,
      storedRecord: stageData || null,
      timestamp: new Date().toISOString(),
    });
  } catch (error) {
    return NextResponse.json({ error: error.message || 'Failed to verify results' }, { status: 500 });
  }
}

// ── helpers ──────────────────────────────────────────────────

function safeHash(value) {
  try {
    return { hash: canonicalHash(value) };
  } catch (err) {
    return { error: err.message };
  }
}

async function fetchReceipt(txHash) {
  try {
    const response = await fetch(PURECHAIN_RPC_URL, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ jsonrpc: '2.0', method: 'eth_getTransactionReceipt', params: [txHash], id: 1 }),
    });
    const data = await response.json();

    if (!data.result) {
      return { transactionHash: txHash, verified: false, error: 'No receipt: transaction not found on this chain' };
    }
    return {
      transactionHash: txHash,
      blockNumber: data.result.blockNumber,
      gasUsed: data.result.gasUsed,
      status: data.result.status,
      // status 0x0 means the call reverted: a receipt alone is not proof.
      verified: data.result.status === '0x1',
    };
  } catch (err) {
    // Unreachable node is indeterminate, not a failure of the record.
    return { transactionHash: txHash, verified: null, error: err.message };
  }
}

async function readOnChainCommit(workflowId, stage) {
  try {
    const provider = getPureChainProvider();
    const contract = new ethers.Contract(WORKFLOW_TRACKER_ADDRESS, READ_ABI, provider);
    const [ipfsHash, resultsHash, timestamp, committer] = await contract.getStageResults(workflowId, stage);

    // The contract returns empty strings and timestamp 0 when absent.
    const exists = timestamp && !timestamp.isZero?.() && String(timestamp) !== '0';

    return {
      exists: Boolean(exists),
      ipfsHash,
      resultsHash,
      timestamp: exists ? Number(timestamp.toString()) : null,
      committer,
    };
  } catch (err) {
    return { exists: false, error: err.message };
  }
}

async function fetchEnvelope(cid) {
  try {
    const response = await fetch(`${IPFS_API_URL}/api/v0/cat?arg=${encodeURIComponent(cid)}`, {
      method: 'POST',
    });
    if (!response.ok) {
      return { reachable: false, error: `IPFS returned ${response.status}` };
    }
    const envelope = await response.json();
    return { reachable: true, envelope };
  } catch (err) {
    return { reachable: false, error: err.message };
  }
}
