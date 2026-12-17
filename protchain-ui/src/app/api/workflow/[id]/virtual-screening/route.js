import { NextResponse } from 'next/server';
import fs from 'fs';
import path from 'path';
import http from 'http';
import { commitStageToBlockchain } from '../../../../../utils/blockchainCommit';

// Allow up to 30 minutes for large compound libraries (10k+)
export const maxDuration = 1800;

/**
 * Long-running POST using Node http module to avoid undici headers timeout.
 */
function longPost(url, headers, body, timeoutMs = 1800000) {
  return new Promise((resolve, reject) => {
    const parsed = new URL(url);
    const options = {
      hostname: parsed.hostname,
      port: parsed.port || 80,
      path: parsed.pathname + parsed.search,
      method: 'POST',
      headers: { ...headers, 'Content-Length': Buffer.byteLength(body) },
      timeout: timeoutMs,
    };
    const req = http.request(options, (res) => {
      let data = '';
      res.on('data', (chunk) => { data += chunk; });
      res.on('end', () => resolve({ ok: res.statusCode >= 200 && res.statusCode < 300, status: res.statusCode, statusText: res.statusMessage, text: () => Promise.resolve(data), json: () => Promise.resolve(JSON.parse(data)) }));
    });
    req.on('error', reject);
    req.on('timeout', () => { req.destroy(); reject(new Error('Request timed out')); });
    req.write(body);
    req.end();
  });
}

export async function POST(request, { params }) {
  try {
    const { id } = await params;

    if (!id) {
      return NextResponse.json({ error: 'Workflow ID is required' }, { status: 400 });
    }

    // Get the uploads directory path (in root directory, not protchain-ui)
    const rootDir = path.resolve(process.cwd(), '..');
    const uploadsDir = path.join(rootDir, 'uploads', id);

    // Check if PDB file exists
    const pdbPath = path.join(uploadsDir, 'input.pdb');
    if (!fs.existsSync(pdbPath)) {
      return NextResponse.json({
        error: 'PDB file not found. Please run structure preparation first.'
      }, { status: 400 });
    }

    // Check if binding site analysis results exist
    const resultsPath = path.join(uploadsDir, 'results.json');
    if (!fs.existsSync(resultsPath)) {
      return NextResponse.json({
        error: 'Binding site analysis results not found. Please run binding site analysis first.'
      }, { status: 400 });
    }

    // Read binding site analysis results
    let bindingSiteData = null;
    try {
      const resultsData = JSON.parse(fs.readFileSync(resultsPath, 'utf8'));
      bindingSiteData = resultsData.binding_site_analysis;

      if (!bindingSiteData || !bindingSiteData.binding_sites || bindingSiteData.binding_sites.length === 0) {
        return NextResponse.json({
          error: 'No binding sites found. Please run binding site analysis first.'
        }, { status: 400 });
      }
    } catch (error) {
      return NextResponse.json({
        error: 'Failed to read binding site analysis results.'
      }, { status: 400 });
    }

    // Read PDB content
    const pdbContent = fs.readFileSync(pdbPath, 'utf8');

    // Get request parameters
    const requestBody = await request.json();
    const compoundLibrary = requestBody.compound_library || 'fda_approved';
    // Above every built-in library (combined is 56), so a default run docks
    // the whole library instead of its first 50 entries by file order.
    const maxCompounds = requestBody.max_compounds || 100;
    const dockingMethod = requestBody.docking_method || 'vina'; // "vina" docks; "physics" is the descriptor prefilter, kept for triage
    const compoundRangeStart = requestBody.compound_range_start; // 1-based
    const compoundRangeEnd = requestBody.compound_range_end;     // 1-based, inclusive

    /*
      Which hetero groups belong in the receptor.

      Receptor preparation keeps catalytic cofactors by default and drops
      everything else. It used to drop all of them, which docked cytochrome
      P450cam without its heme — camphor binds on the heme iron, so the
      receptor had a hole where the chemistry belongs. No automatic rule gets
      this right for every target, so the caller can correct it both ways:
      keep_hetero adds a group, drop_hetero removes one the defaults keep
      (for screening against the cofactor site itself, or an apo form).
    */
    const keepHetero = Array.isArray(requestBody.keep_hetero) ? requestBody.keep_hetero : null;
    const dropHetero = Array.isArray(requestBody.drop_hetero) ? requestBody.drop_hetero : null;

    /*
      Which pocket to dock into.

      This used to take binding_sites[0] with the comment that they are sorted
      by score, as though rank one were the answer. Measured against twelve
      structures solved with a ligand, the top-ranked pocket is the real site
      nine times out of twelve, and the real site is somewhere in the list in
      eleven. So roughly one run in four was docking into the wrong pocket and
      reporting the scores without qualification.

      The caller may name a pocket. The default is still rank one, because it
      is the best single guess available, but the choice is now recorded with
      the results instead of being invisible.
    */
    const siteIndex = Number.isInteger(requestBody.binding_site_index)
      ? requestBody.binding_site_index
      : 0;

    if (siteIndex < 0 || siteIndex >= bindingSiteData.binding_sites.length) {
      return NextResponse.json(
        {
          error:
            `No pocket ${siteIndex + 1}: binding site analysis found ` +
            `${bindingSiteData.binding_sites.length}.`,
        },
        { status: 400 }
      );
    }

    const bestBindingSite = bindingSiteData.binding_sites[siteIndex];
    const siteSelection = {
      selected_rank: siteIndex + 1,
      selected_by: Number.isInteger(requestBody.binding_site_index) ? 'user' : 'default_top_ranked',
      sites_available: bindingSiteData.binding_sites.length,
      volume: bestBindingSite.volume,
      enclosure_score: bestBindingSite.enclosure_score,
      lining_residues: Array.isArray(bestBindingSite.nearby_residues)
        ? bestBindingSite.nearby_residues.length
        : null,
      caveat:
        'The pocket was chosen by rank, not confirmed experimentally. Docking ' +
        'scores describe the pocket docked into, whether or not it is the site ' +
        'the ligand uses.',
    };

    // Load custom compounds if user selected 'custom' library
    let customCompounds = null;
    if (compoundLibrary === 'custom') {
      const parsedPath = path.join(uploadsDir, 'parsed_compounds.json');
      if (!fs.existsSync(parsedPath)) {
        return NextResponse.json({
          error: 'Custom compounds not found. Please upload a compound file first.'
        }, { status: 400 });
      }
      try {
        const parsedData = JSON.parse(fs.readFileSync(parsedPath, 'utf8'));
        customCompounds = parsedData.compounds;
        if (!customCompounds || customCompounds.length === 0) {
          return NextResponse.json({
            error: 'Custom compound file is empty. Please upload a valid compound file.'
          }, { status: 400 });
        }

        // Apply molecule range selection (1-based, inclusive)
        if (compoundRangeStart && compoundRangeEnd) {
          const start = Math.max(0, compoundRangeStart - 1); // convert to 0-based
          const end = Math.min(customCompounds.length, compoundRangeEnd); // slice end is exclusive
          customCompounds = customCompounds.slice(start, end);
          if (customCompounds.length === 0) {
            return NextResponse.json({
              error: `No compounds in range ${compoundRangeStart}-${compoundRangeEnd}. File has ${parsedData.compounds.length} compounds.`
            }, { status: 400 });
          }
        }
      } catch (e) {
        return NextResponse.json({
          error: 'Failed to read parsed compounds file.'
        }, { status: 400 });
      }
    }

    // Call BioAPI via Go backend — route to Vina or physics-based screening
    const apiUrl = process.env.NEXT_PUBLIC_API_URL || 'http://127.0.0.1:8082';
    const authHeader = request.headers.get('authorization');
    const fetchHeaders = { 'Content-Type': 'application/json' };
    if (authHeader) fetchHeaders['Authorization'] = authHeader;

    const screeningEndpoint = dockingMethod === 'vina'
      ? `${apiUrl}/api/v1/screening/vina-docking`
      : `${apiUrl}/api/v1/screening/virtual-screening`;

    const postBody = JSON.stringify({
      workflow_id: id,
      binding_site: bestBindingSite,
      pdb_content: pdbContent,
      compound_library: compoundLibrary,
      max_compounds: maxCompounds,
      custom_compounds: customCompounds,
      keep_hetero: keepHetero,
      drop_hetero: dropHetero,
    });

    // Use Node http module to avoid undici headers timeout on long-running docking
    const bioApiResponse = await longPost(screeningEndpoint, fetchHeaders, postBody);

    if (!bioApiResponse.ok) {
      const errorText = await bioApiResponse.text();
      console.error('Virtual screening API error:', bioApiResponse.status, errorText);
      return NextResponse.json({
        error: `Virtual screening failed: ${bioApiResponse.status} ${bioApiResponse.statusText}`,
        details: errorText
      }, { status: bioApiResponse.status });
    }

    const bioApiResult = await bioApiResponse.json();

    // Extract screening data from the response
    // BioAPI returns { success: true, data: { status, top_compounds, ... } }
    const screeningData = bioApiResult.data || bioApiResult;

    if (!screeningData || !screeningData.top_compounds) {
      return NextResponse.json({
        error: 'Virtual screening returned no results',
        debug_info: bioApiResult
      }, { status: 500 });
    }

    // Save virtual screening results to results.json for future reference
    try {
      let existingResults = {};
      if (fs.existsSync(resultsPath)) {
        try { existingResults = JSON.parse(fs.readFileSync(resultsPath, 'utf8')); } catch (_) {}
      }
      existingResults.virtual_screening = {
        ...screeningData,
        // Which pocket these scores belong to is part of the result. Without
        // it, a committed score says a compound binds well without saying
        // where, and rank one is right about three times in four.
        site_selection: siteSelection,
        timestamp: new Date().toISOString(),
      };
      fs.writeFileSync(resultsPath, JSON.stringify(existingResults, null, 2));
    } catch (saveError) {
      console.error('Failed to save virtual screening results:', saveError);
      // Non-fatal — we still return the results
    }

    // Automatic blockchain commit (non-fatal). The committed record carries
    // the pocket choice, so the hash covers where the docking was done.
    const blockchainResult = await commitStageToBlockchain(
      id, 'virtual_screening', { ...screeningData, site_selection: siteSelection }, request
    );

    // Return virtual screening results
    return NextResponse.json({
      status: 'success',
      message: dockingMethod === 'vina'
        ? 'Vina molecular docking completed successfully'
        : 'Virtual screening completed successfully',
      method: screeningData.method || 'physics_based_scoring',
      binding_site_used: screeningData.binding_site_used,
      site_selection: siteSelection,
      compounds_screened: screeningData.compounds_screened,
      compounds_docked: screeningData.compounds_docked,
      hits_found: screeningData.hits_found,
      top_compounds: screeningData.top_compounds,
      scoring_components: screeningData.scoring_components,
      compound_library: compoundLibrary,
      max_compounds: maxCompounds,
      docking_method: dockingMethod,
      total_docking_time_seconds: screeningData.total_docking_time_seconds,
      docking_failures: screeningData.docking_failures,
      exhaustiveness: screeningData.exhaustiveness,
      ligand_preparation: screeningData.ligand_preparation,
      // What stayed in the receptor. Reported so a reader can see that the
      // heme was kept rather than having to trust that it was.
      receptor_preparation: screeningData.receptor_preparation,
      blockchain: blockchainResult,
    });

  } catch (error) {
    console.error('Virtual screening error:', error);
    return NextResponse.json({
      error: 'Internal server error during virtual screening',
      details: error.message
    }, { status: 500 });
  }
}
