import { NextResponse } from 'next/server';

// Cavity detection lives on bioapi (:8000), not the Go API (:8082).
const BIOAPI_URL = process.env.BIOAPI_URL || 'http://127.0.0.1:8000';

export async function GET(request, { params }) {
    const { id } = params;

    if (!id || id.length !== 4) {
        return NextResponse.json({ error: 'Invalid PDB ID format. Must be 4 characters.' }, { status: 400 });
    }

    const pdbId = id.toUpperCase();

    /*
      Which hetero groups count as receptor. This is a GET, so they arrive as
      comma-separated query parameters: ?keep_hetero=HEM&drop_hetero=NAD.

      Detection has to see the same receptor docking will. A cofactor counted
      as empty space makes the pocket swallow its volume: on 2CPP the top
      pocket is 1561 cubic angstrom with the heme ignored and 839 with it
      treated as receptor, and the smaller one is the real pocket. Send the
      same values to the screening route.
    */
    const asList = (value) =>
      value ? value.split(',').map((s) => s.trim()).filter(Boolean) : null;
    const keepHetero = asList(request.nextUrl.searchParams.get('keep_hetero'));
    const dropHetero = asList(request.nextUrl.searchParams.get('drop_hetero'));

    try {

        // Step 1: Fetch PDB file from RCSB
        let pdbFile;
        const pdbResponse = await fetch(`https://files.rcsb.org/download/${pdbId}.pdb`);
        if (pdbResponse.ok) {
            pdbFile = await pdbResponse.text();
        } else {
            const fallbackResponse = await fetch(`https://files.rcsb.org/view/${pdbId}.pdb`);
            if (!fallbackResponse.ok) {
                return NextResponse.json({ error: `Failed to retrieve PDB file for ${pdbId} from RCSB.` }, { status: 404 });
            }
            pdbFile = await fallbackResponse.text();
        }

        // Step 2: Call BioAPI for real geometric cavity detection
        const bioApiResponse = await fetch(`${BIOAPI_URL}/api/v1/structure/binding-sites/detect`, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
            },
            body: JSON.stringify({
                pdb_id: pdbId,
                structure_data: pdbFile,
                keep_hetero: keepHetero,
                drop_hetero: dropHetero
            }),
        });

        if (!bioApiResponse.ok) {
            return NextResponse.json({ error: 'Failed to detect binding sites' }, { status: 500 });
        }

        const bioApiData = await bioApiResponse.json();
        const bindingSites = bioApiData.binding_sites || [];


        // Step 3: Format binding sites for Molstar viewer
        const formattedBindingSites = bindingSites.map((site, index) => ({
            id: site.site_id || (index + 1),
            center: {
                x: site.center.x,
                y: site.center.y,
                z: site.center.z
            },
            volume: site.volume,
            druggability_score: site.druggability_score,
            hydrophobicity: site.hydrophobicity,
            cavity_points: site.cavity_points,
            shape_complementarity: site.shape_complementarity,
            residues: site.nearby_residues?.map(res => ({
                chain: res.chain,
                number: res.residue_number,
                name: res.residue_name,
                distance: res.distance
            })) || []
        }));

        return NextResponse.json({
            pdb_id: pdbId,
            binding_sites: formattedBindingSites,
            detection_method: "geometric_cavity_detection",
            total_pockets: formattedBindingSites.length
        });

    } catch (error) {
        return NextResponse.json({ error: 'An internal server error occurred.' }, { status: 500 });
    }
}
