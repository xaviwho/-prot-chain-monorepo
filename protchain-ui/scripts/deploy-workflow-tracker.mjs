#!/usr/bin/env node
/**
 * Compile contracts/WorkflowTracker.sol and deploy it to PureChain (Besu).
 *
 *   node scripts/deploy-workflow-tracker.mjs --dry-run   # compile + estimate gas, send nothing
 *   node scripts/deploy-workflow-tracker.mjs             # deploy
 *
 * Env:
 *   DEPLOYER_PRIVATE_KEY  key that deploys and becomes owner + first writer
 *                         (falls back to PRIVATE_KEY, the key the UI commits with)
 *   BLOCKCHAIN_RPC        default http://54.151.126.112:28550
 *   BLOCKCHAIN_CHAIN_ID   default 20260831
 *
 * Gas is free on this network, so the deployer needs no balance. On success the
 * address, ABI and deployment metadata are written to
 * deployments/purechain-besu/WorkflowTracker.json (repo root). Set
 * WORKFLOW_TRACKER_ADDRESS to the printed address.
 */
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { createRequire } from 'node:module';
import { ethers } from 'ethers';

const require = createRequire(import.meta.url);
const solc = require('solc');

const here = path.dirname(fileURLToPath(import.meta.url));
const uiRoot = path.resolve(here, '..');
const repoRoot = path.resolve(uiRoot, '..');

const RPC_URL = process.env.BLOCKCHAIN_RPC || 'http://54.151.126.112:28550';
const CHAIN_ID = Number(process.env.BLOCKCHAIN_CHAIN_ID || 20260831);
const ZERO_FEES = { type: 2, maxFeePerGas: 0, maxPriorityFeePerGas: 0 };
const dryRun = process.argv.includes('--dry-run');

function compile() {
  const sourcePath = path.join(uiRoot, 'contracts', 'WorkflowTracker.sol');
  const input = {
    language: 'Solidity',
    sources: { 'WorkflowTracker.sol': { content: fs.readFileSync(sourcePath, 'utf8') } },
    settings: {
      // No evmVersion: solc >= 0.8.31 targets Osaka by default, which this network runs.
      optimizer: { enabled: true, runs: 200 },
      outputSelection: { '*': { '*': ['abi', 'evm.bytecode.object'] } },
    },
  };
  const output = JSON.parse(solc.compile(JSON.stringify(input)));
  const errors = (output.errors || []).filter((e) => e.severity === 'error');
  for (const e of output.errors || []) console.error(e.formattedMessage);
  if (errors.length) throw new Error('Compilation failed');

  const artifact = output.contracts['WorkflowTracker.sol'].WorkflowTracker;
  return { abi: artifact.abi, bytecode: '0x' + artifact.evm.bytecode.object };
}

async function main() {
  const { abi, bytecode } = compile();
  console.log(`Compiled WorkflowTracker with solc ${solc.version()} (${(bytecode.length - 2) / 2} bytes)`);

  const provider = new ethers.providers.StaticJsonRpcProvider(RPC_URL, { chainId: CHAIN_ID, name: 'purechain-besu' });
  const remoteChainId = Number(await provider.send('eth_chainId', []));
  if (remoteChainId !== CHAIN_ID) {
    throw new Error(`Endpoint ${RPC_URL} reports chain ${remoteChainId}, expected ${CHAIN_ID}`);
  }
  console.log(`Connected to ${RPC_URL} (chain ${CHAIN_ID}, block ${await provider.getBlockNumber()})`);

  const key = process.env.DEPLOYER_PRIVATE_KEY || process.env.PRIVATE_KEY;
  const factory = new ethers.ContractFactory(abi, bytecode);
  const deployTx = factory.getDeployTransaction();

  if (dryRun) {
    const from = key ? new ethers.Wallet(key).address : ethers.constants.AddressZero;
    const gas = await provider.estimateGas({ ...deployTx, from });
    console.log(`Dry run: deployment would use ~${gas.toString()} gas from ${from}. Nothing was sent.`);
    return;
  }

  if (!key) throw new Error('Set DEPLOYER_PRIVATE_KEY (or PRIVATE_KEY) to deploy');
  const wallet = new ethers.Wallet(key, provider);
  console.log(`Deploying from ${wallet.address} ...`);

  const contract = await factory.connect(wallet).deploy(ZERO_FEES);
  const receipt = await contract.deployTransaction.wait(1);
  if (receipt.status !== 1) throw new Error(`Deployment reverted: ${receipt.transactionHash}`);

  const record = {
    contract: 'WorkflowTracker',
    address: contract.address,
    chainId: CHAIN_ID,
    rpcUrl: RPC_URL,
    deployer: wallet.address,
    transactionHash: receipt.transactionHash,
    blockNumber: receipt.blockNumber,
    compiler: solc.version(),
    deployedAt: new Date().toISOString(),
    abi,
  };
  const outDir = path.join(repoRoot, 'deployments', 'purechain-besu');
  fs.mkdirSync(outDir, { recursive: true });
  fs.writeFileSync(path.join(outDir, 'WorkflowTracker.json'), JSON.stringify(record, null, 2) + '\n');

  console.log(`\nWorkflowTracker deployed at ${contract.address}`);
  console.log(`  tx ${receipt.transactionHash}, block ${receipt.blockNumber}`);
  console.log(`  owner and writer: ${wallet.address}`);
  console.log(`\nSet WORKFLOW_TRACKER_ADDRESS=${contract.address} in .env and protchain-ui/.env.local`);
}

main().catch((err) => {
  console.error(err.message || err);
  process.exit(1);
});
