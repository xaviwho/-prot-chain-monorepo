// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

/**
 * @title WorkflowTracker
 * @notice Records ProtChain pipeline-stage results on PureChain: for each
 *         stage, the IPFS CID of the full results envelope and the SHA-256 of
 *         the results JSON. Every commit is kept; nothing is overwritten.
 *
 * Compatible with the ABI used by protchain-ui/src/utils/blockchainCommit.js:
 *   commitResults(string,string,string,string)
 *   getWorkflowResults(string) -> (string,string,string,uint256)
 *
 * Only authorised writers may commit. The network has zero gas fees and a
 * public RPC endpoint, so an open commitResults would let anyone record
 * forged results under any workflow ID at no cost.
 */
contract WorkflowTracker {
    struct Commit {
        string stage;
        string ipfsHash;
        string resultsHash;
        uint256 timestamp;
        address committer;
    }

    address public owner;
    mapping(address => bool) public isWriter;

    /// keccak256(workflowId) => every commit for that workflow, oldest first
    mapping(bytes32 => Commit[]) private _commits;
    /// keccak256(workflowId) => keccak256(stage) => index + 1 of the latest commit for that stage
    mapping(bytes32 => mapping(bytes32 => uint256)) private _latestStageIndex;

    event ResultsCommitted(
        bytes32 indexed workflowKey,
        string workflowId,
        string stage,
        string ipfsHash,
        string resultsHash,
        address indexed committer,
        uint256 timestamp
    );
    event WriterSet(address indexed writer, bool allowed);
    event OwnershipTransferred(address indexed previousOwner, address indexed newOwner);

    error NotOwner();
    error NotWriter();
    error EmptyField();
    error ZeroAddress();
    error IndexOutOfRange();

    modifier onlyOwner() {
        if (msg.sender != owner) revert NotOwner();
        _;
    }

    modifier onlyWriter() {
        if (!isWriter[msg.sender]) revert NotWriter();
        _;
    }

    constructor() {
        owner = msg.sender;
        isWriter[msg.sender] = true;
        emit OwnershipTransferred(address(0), msg.sender);
        emit WriterSet(msg.sender, true);
    }

    // ── Writes ────────────────────────────────────────────────

    function commitResults(
        string calldata workflowId,
        string calldata stage,
        string calldata ipfsHash,
        string calldata resultsHash
    ) external onlyWriter {
        if (
            bytes(workflowId).length == 0 ||
            bytes(stage).length == 0 ||
            bytes(ipfsHash).length == 0 ||
            bytes(resultsHash).length == 0
        ) revert EmptyField();

        bytes32 key = keccak256(bytes(workflowId));
        _commits[key].push(Commit(stage, ipfsHash, resultsHash, block.timestamp, msg.sender));
        _latestStageIndex[key][keccak256(bytes(stage))] = _commits[key].length;

        emit ResultsCommitted(key, workflowId, stage, ipfsHash, resultsHash, msg.sender, block.timestamp);
    }

    // ── Reads ─────────────────────────────────────────────────

    /// @notice The most recent commit for a workflow, any stage. Empty values and timestamp 0 if none.
    function getWorkflowResults(string calldata workflowId)
        external
        view
        returns (string memory stage, string memory ipfsHash, string memory resultsHash, uint256 timestamp)
    {
        Commit[] storage list = _commits[keccak256(bytes(workflowId))];
        if (list.length == 0) return ("", "", "", 0);
        Commit storage c = list[list.length - 1];
        return (c.stage, c.ipfsHash, c.resultsHash, c.timestamp);
    }

    /// @notice The most recent commit for one stage of a workflow. Empty values and timestamp 0 if none.
    function getStageResults(string calldata workflowId, string calldata stage)
        external
        view
        returns (string memory ipfsHash, string memory resultsHash, uint256 timestamp, address committer)
    {
        bytes32 key = keccak256(bytes(workflowId));
        uint256 idx = _latestStageIndex[key][keccak256(bytes(stage))];
        if (idx == 0) return ("", "", 0, address(0));
        Commit storage c = _commits[key][idx - 1];
        return (c.ipfsHash, c.resultsHash, c.timestamp, c.committer);
    }

    function getCommitCount(string calldata workflowId) external view returns (uint256) {
        return _commits[keccak256(bytes(workflowId))].length;
    }

    function getCommit(string calldata workflowId, uint256 index) external view returns (Commit memory) {
        Commit[] storage list = _commits[keccak256(bytes(workflowId))];
        if (index >= list.length) revert IndexOutOfRange();
        return list[index];
    }

    // ── Administration ────────────────────────────────────────

    function setWriter(address writer, bool allowed) external onlyOwner {
        if (writer == address(0)) revert ZeroAddress();
        isWriter[writer] = allowed;
        emit WriterSet(writer, allowed);
    }

    function transferOwnership(address newOwner) external onlyOwner {
        if (newOwner == address(0)) revert ZeroAddress();
        emit OwnershipTransferred(owner, newOwner);
        owner = newOwner;
    }
}
