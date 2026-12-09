import { NextResponse } from 'next/server';
import fs from 'fs';
import path from 'path';
import { getWorkflowPath, getWorkflowFilePath, normalizePath } from '../../../../../utils/pathUtils';

/**
 * GET handler for fetching binding site analysis results
 */
export async function GET(request, { params }) {
  // Fix for Next.js warning - await params before destructuring
  const resolvedParams = await Promise.resolve(params);
  const id = resolvedParams.id;
  
  try {
    // First try to get results from local file system
    const workflowDir = getWorkflowPath(id);
    const resultsPath = getWorkflowFilePath(id, 'results.json');
    
    // Check if results file exists and has binding site data
    if (fs.existsSync(resultsPath)) {
      try {
        const resultsContent = fs.readFileSync(resultsPath, 'utf8');
        const resultsData = JSON.parse(resultsContent);
        
        
        // Check for binding sites in binding_site_analysis
        if (resultsData.binding_site_analysis && 
            resultsData.binding_site_analysis.binding_sites && 
            resultsData.binding_site_analysis.binding_sites.length > 0) {
          
          return NextResponse.json({
            binding_sites: resultsData.binding_site_analysis.binding_sites,
            method: resultsData.binding_site_analysis.method || 'unknown',
            binding_site_analysis: resultsData.binding_site_analysis
          });
        }
        
        // Check for direct binding_sites array
        if (resultsData.binding_sites && 
            Array.isArray(resultsData.binding_sites) && 
            resultsData.binding_sites.length > 0) {
          
          return NextResponse.json({
            binding_sites: resultsData.binding_sites,
            method: resultsData.method || 'unknown',
            binding_site_analysis: {
              binding_sites: resultsData.binding_sites,
              method: resultsData.method || 'unknown',
              timestamp: new Date().toISOString()
            }
          });
        }
      } catch (parseError) {
      }
    }
    
    // If no local results, try the backend API
    const apiUrl = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8082';
    const authHeader = request.headers.get('authorization');
    const headers = { 'Content-Type': 'application/json' };
    if (authHeader) headers['Authorization'] = authHeader;

    const response = await fetch(`${apiUrl}/api/v1/workflows/${id}/binding-sites`, {
      method: 'GET',
      headers,
    });

    if (response.ok) {
      const data = await response.json();
      if (data.binding_sites && data.binding_sites.length > 0) {
        return NextResponse.json(data);
      }
    }
    
    // No real binding sites available. Fail loudly rather than fabricating
    // synthetic pockets — downstream screening/docking must run against real
    // cavities only. (Previously fell back to /guaranteed-binding-sites, which
    // generated random sites; that path has been removed.)
    const pdbPath = getWorkflowFilePath(id, 'processed.pdb');
    if (!fs.existsSync(pdbPath)) {
      return NextResponse.json(
        { error: 'No processed PDB file found. Please run structure preparation first.' },
        { status: 404 }
      );
    }

    return NextResponse.json(
      {
        error:
          'No binding sites were detected for this structure. Run binding-site analysis, or try a different protein structure.',
      },
      { status: 404 }
    );
  } catch (error) {
    console.error(`binding-sites GET failed for workflow ${id}:`, error);
    return NextResponse.json(
      { error: 'Failed to fetch binding sites' },
      { status: 500 }
    );
  }
}
