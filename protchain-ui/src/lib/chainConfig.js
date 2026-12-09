/**
 * PureChain network settings, shared by every server-side module that talks
 * to the chain. Server-only: these read non-public env vars.
 *
 * Network: PureChain on Hyperledger Besu (QBFT + PoA²-Q), chain ID 20260831.
 * Gas price and base fee are 0, so a new account needs no funds.
 * Public endpoint limits: 20 requests/s per IP, 10 calls per batch,
 * 50M gas per eth_call / eth_estimateGas.
 */
import { ethers } from 'ethers';

export const PURECHAIN_RPC_URL =
  process.env.BLOCKCHAIN_RPC || 'http://54.151.126.112:28550';

export const PURECHAIN_CHAIN_ID = Number(process.env.BLOCKCHAIN_CHAIN_ID || 20260831);

export const PURECHAIN_NETWORK = { chainId: PURECHAIN_CHAIN_ID, name: 'purechain-besu' };

/**
 * Zero-fee overrides for every transaction. ethers v5 otherwise adds a
 * hard-coded 1.5 gwei priority fee, which an unfunded account cannot pay.
 */
export const ZERO_FEE_OVERRIDES = Object.freeze({
  type: 2,
  maxFeePerGas: 0,
  maxPriorityFeePerGas: 0,
});

/**
 * A provider pinned to the PureChain network. StaticJsonRpcProvider skips the
 * eth_chainId call ethers would otherwise make before every request, which
 * keeps us well inside the endpoint's per-IP rate limit.
 */
export function getPureChainProvider() {
  return new ethers.providers.StaticJsonRpcProvider(PURECHAIN_RPC_URL, PURECHAIN_NETWORK);
}
