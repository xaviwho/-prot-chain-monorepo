import { NextResponse } from 'next/server';
import fs from 'fs';
import path from 'path';
import { createHash } from 'crypto';
import { commitStageToBlockchain } from '../../../../../utils/blockchainCommit';
import { getWorkflowPath } from '../../../../../utils/pathUtils';

// The bioapi service URL, should be in an env var but hardcoded for now
const API_URL = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8082';

export async function POST(request, { params }) {
  const { id: workflowId } = await params;

  // 1) Validate params
  if (!workflowId) {
    return NextResponse.json({ error: 'Missing workflow id' }, { status: 400 });
  }

  // 2) Safely parse JSON body
  let body = {};
  try {
    body = await request.json();
  } catch (e) {
    try {
      const raw = await request.text();
      if (raw && raw.trim().length > 0) {
        return NextResponse.json(
          { error: 'Malformed JSON body', details: raw.slice(0, 500) },
          { status: 400 }
        );
      }
    } catch (_) {
      // ignore
    }
  }

  // 2b) Normalize known field variants for compatibility
  // - Accept 'pdbId' (frontend camelCase) and map to 'pdb_id' (bioapi expects snake_case)
  // - Accept 'filePath' and map to 'file_path'
  if (body && typeof body === 'object') {
    if (body.pdbId && !body.pdb_id) {
      body.pdb_id = body.pdbId;
    }
    if (body.filePath && !body.file_path) {
      body.file_path = body.filePath;
    }
  }

  if (!body || Object.keys(body).length === 0) {
    return NextResponse.json(
      { error: 'Request body required', hint: 'Include fields like pdbId or file_path depending on bioapi expectations.' },
      { status: 400 }
    );
  }

  // 3) Forward Authorization header if present
  const incomingAuth = request.headers.get('authorization');

  // 4) Timeout
  const controller = new AbortController();
  const timeoutMs = 30000;
  const timeout = setTimeout(() => controller.abort(), timeoutMs);

  try {
    const url = `${API_URL}/api/v1/workflows/${encodeURIComponent(workflowId)}/structure`;
    const backendResponse = await fetch(url, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        ...(incomingAuth ? { Authorization: incomingAuth } : {}),
      },
      body: JSON.stringify(body),
      signal: controller.signal,
    });

    clearTimeout(timeout);

    const contentType = backendResponse.headers.get('content-type') || '';
    const isJson = contentType.includes('application/json');

    if (!backendResponse.ok) {
      const errorPayload = isJson ? await backendResponse.json().catch(() => null) : null;
      const errorText = !errorPayload ? await backendResponse.text().catch(() => '') : '';

      if (errorPayload) {
        return NextResponse.json(errorPayload, { status: backendResponse.status });
      }
      return new NextResponse(errorText || 'Upstream error', { status: backendResponse.status });
    }

    const data = isJson ? await backendResponse.json() : await backendResponse.text();

    /*
      Store the structure every later stage reads.

      This used to swallow its own failures. If the download fell over, the
      stage still reported success and still committed to the ledger, while
      `input.pdb` was absent or — worse, on a recycled workflow directory —
      left over from a different entry. Binding sites and docking would then
      run against a structure nobody chose.

      The file is now part of the stage succeeding. The hash of what was
      stored goes into the response, so the record names the exact bytes the
      later stages will read.
    */
    if (isJson && body.pdb_id) {
      if (!/^[0-9][A-Za-z0-9]{3}$/.test(body.pdb_id)) {
        return NextResponse.json(
          {
            error: `Invalid PDB ID "${body.pdb_id}". A PDB entry ID is four characters: a digit followed by three letters or digits.`,
          },
          { status: 400 }
        );
      }

      const uploadsDir = getWorkflowPath(workflowId);
      if (!fs.existsSync(uploadsDir)) {
        fs.mkdirSync(uploadsDir, { recursive: true });
      }

      const pdbId = body.pdb_id.toUpperCase();
      let pdbContent;
      try {
        const pdbResponse = await fetch(`https://files.rcsb.org/download/${pdbId}.pdb`);
        if (!pdbResponse.ok) {
          throw new Error(`RCSB returned ${pdbResponse.status}`);
        }
        pdbContent = await pdbResponse.text();
      } catch (fetchError) {
        return NextResponse.json(
          {
            error:
              `The structure was analysed, but ${pdbId} could not be stored for the ` +
              `later stages (${fetchError.message}). The stage has not been recorded, ` +
              'because binding site analysis and docking would have had no structure to read.',
          },
          { status: 502 }
        );
      }

      if (!/^(ATOM|HETATM)/m.test(pdbContent)) {
        return NextResponse.json(
          { error: `The file RCSB returned for ${pdbId} contains no atom records.` },
          { status: 502 }
        );
      }

      fs.writeFileSync(path.join(uploadsDir, 'input.pdb'), pdbContent);

      const structureSha256 = createHash('sha256').update(pdbContent, 'utf8').digest('hex');

      fs.writeFileSync(
        path.join(uploadsDir, 'pdb-info.json'),
        JSON.stringify({
          pdb_id: pdbId,
          structure_sha256: structureSha256,
          retrieved_at: new Date().toISOString(),
          source: `https://files.rcsb.org/download/${pdbId}.pdb`,
        })
      );

      if (typeof data === 'object' && data !== null) {
        data.stored_structure = {
          pdb_id: pdbId,
          sha256: structureSha256,
          bytes: Buffer.byteLength(pdbContent, 'utf8'),
          source: `https://files.rcsb.org/download/${pdbId}.pdb`,
        };
      }
    }

    // Automatic blockchain commit for structure preparation (non-fatal)
    if (isJson) {
      const stageResults = typeof data === 'object' ? data : {};
      const blockchainResult = await commitStageToBlockchain(
        workflowId, 'structure_preparation', stageResults, request
      );
      if (typeof data === 'object') {
        data.blockchain = blockchainResult;
      }
    }

    return isJson ? NextResponse.json(data) : new NextResponse(data);
  } catch (err) {
    clearTimeout(timeout);

    if (err?.name === 'AbortError') {
      return NextResponse.json(
        { error: 'Upstream timeout', timeout_ms: timeoutMs },
        { status: 504 }
      );
    }

    return NextResponse.json(
      { error: 'Internal Server Error', details: err?.message || String(err) },
      { status: 500 }
    );
  }
}