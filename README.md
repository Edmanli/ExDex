# ExDex - Cross-Chain Bridge Event Listener Simulation

This repository contains a Python-based simulation of an off-chain event listener component for a cross-chain asset bridge. It is designed to demonstrate the architecture and logic required to monitor events on a source blockchain and trigger corresponding actions on a destination blockchain.

This script does **not** represent a production-ready, secure bridge relayer but serves as an architectural blueprint.

## Concept

A cross-chain bridge allows users to transfer assets or data from one blockchain (e.g., Ethereum) to another (e.g., Polygon). A common implementation pattern involves a 'lock-and-mint' mechanism:

1.  **Lock:** A user deposits assets into a smart contract on the source chain. This action emits an event, like `TokensLocked`.
2.  **Verify:** Off-chain listeners (often called relayers, validators, or oracles) detect this event. They wait for a number of block confirmations to ensure the transaction is final and then perform validation checks.
3.  **Mint:** After validation, the relayer submits a transaction to a smart contract on the destination chain, authorizing it to mint an equivalent amount of a 'wrapped' or synthetic asset for the user.

This script simulates the 'Verify' and 'Mint' steps performed by the off-chain relayer.

## Code Architecture

The script is designed with a modular, object-oriented approach to promote separation of concerns and maintainability.

-   `ConfigManager`: Loads all necessary configuration from a `.env` file, such as RPC URLs, contract addresses, and private keys. It validates that all required settings are present on startup.
-   `BlockchainConnector`: A reusable class that encapsulates the `web3.py` connection logic to an EVM-compatible chain. It initializes the `Web3` instance and a contract object for interaction.
-   `EventScanner`: The core listening component. It polls the source chain's bridge contract for new `TokensLocked` events. It maintains a persistent state in a local JSON file (`bridge_listener_state.json`) to remember the last block it scanned, allowing it to resume without reprocessing old events upon restart.
-   `TransactionValidator`: A security-focused class responsible for validating the data from a detected event. In this simulation, it performs checks on the transfer amount and destination address. It also includes a placeholder for calling an external validation API using the `requests` library.
-   `DestinationChainMinter`: This class is responsible for acting on a validated event. It constructs, signs, and **simulates** sending a `mintBridgedTokens` transaction to the destination chain. For safety, it does not actually broadcast the transaction but logs the signed transaction details.
-   `BridgeOrchestrator`: The main class that instantiates and coordinates all the other components. It runs the primary application loop: **Scan -> Validate -> Process**.

### Data Flow

The process follows a clear, linear flow:

```
[Source Chain] -> Event Emitted (TokensLocked)
     |
     v
[EventScanner] -> Detects new event log
     |
     v
[TransactionValidator] -> Performs business logic & security checks
     |                         (e.g., amount, address, API call)
     | (If valid)
     v
[DestinationChainMinter] -> Prepares & signs minting transaction
     |
     v
(Simulation) -> Logs signed transaction for the [Destination Chain]
```

## How it Works

1.  **Initialization**: The `BridgeOrchestrator` is created. It initializes the `ConfigManager` to load settings from the `.env` file and then sets up connectors for both the source and destination chains.
2.  **State Loading**: The `EventScanner` checks for `bridge_listener_state.json`. If found, it loads the last scanned block number to prevent re-scanning the entire chain history. If not found, it starts scanning from a recent block.
3.  **Scanning Loop**: The orchestrator enters an infinite loop.
    a. It calls `EventScanner.scan_for_events()`, which queries the source chain for `TokensLocked` events between the `last_scanned_block` and the `latest_block - confirmations`.
    b. The scanner updates `last_scanned_block` in its state and saves it to the file.
4.  **Event Processing**: For each event found:
    a. The `TransactionValidator.validate()` method is called with the event's data.
    b. If validation passes, the `DestinationChainMinter.process_minting_request()` method is called.
    c. The minter builds a new transaction, signs it with the listener's private key, and logs the details of what *would* have been sent to the destination chain.
5.  **Delay**: The script pauses for a configurable interval (`SCAN_INTERVAL_SECONDS`) before starting the next scanning cycle.
6.  **Error Handling**: The application includes error handling for network connection issues, configuration errors, and unexpected exceptions during the main loop, logging them appropriately.

## Usage Example

### 1. Prerequisites

-   Python 3.8+
-   `pip` package manager

### 2. Installation

```bash
git clone https://github.com/your-username/ExDex.git
cd ExDex
pip install -r requirements.txt
```

### 3. Configuration

Create a file named `.env` in the root of the project directory. You can copy the structure from the example below. You will need RPC endpoint URLs from a service like [Infura](https://infura.io) or [Alchemy](https://www.alchemy.com).

**`.env` file example:**

```env
# -- Source Chain (e.g., Ethereum Sepolia) --
# RPC endpoint for the chain where tokens are locked
SOURCE_RPC_URL="https://sepolia.infura.io/v3/YOUR_INFURA_PROJECT_ID"
# Address of the bridge contract on the source chain
SOURCE_BRIDGE_CONTRACT_ADDRESS="0xSomeSourceBridgeContractAddress..."

# -- Destination Chain (e.g., Polygon Mumbai) --
# RPC endpoint for the chain where tokens will be minted
DESTINATION_RPC_URL="https://polygon-mumbai.infura.io/v3/YOUR_INFURA_PROJECT_ID"
# Address of the bridge contract on the destination chain
DESTINATION_BRIDGE_CONTRACT_ADDRESS="0xSomeDestinationBridgeContractAddress..."

# -- Relayer/Listener Configuration --
# The private key of the account that will sign minting transactions on the destination chain.
# IMPORTANT: Use a key for a test account with NO real funds.
LISTENER_PRIVATE_KEY="0xyour_private_key_for_signing_transactions"

# -- Operational Settings --
# Number of blocks to wait for confirmation before processing an event. Prevents issues from chain reorgs.
CONFIRMATION_BLOCKS=12
# Time in seconds to wait between scanning for new blocks.
SCAN_INTERVAL_SECONDS=15
# (Optional) An external API for additional validation checks.
# VALIDATOR_API_URL="https://api.example.com/validate"
```

### 4. Running the Script

Once your `.env` file is configured, you can start the listener from your terminal:

```bash
python script.py
```

### Expected Output

You will see log messages indicating the script's status. When it finds and processes a new event, the output will look similar to this:

```
2023-10-27 14:30:00 - ExDexBridgeListener - [INFO] - Configuration loaded and validated successfully.
2023-10-27 14:30:02 - ExDexBridgeListener - [INFO] - Successfully connected to chain ID 11155111 at https://sepolia.infura.io/v3/...
2023-10-27 14:30:04 - ExDexBridgeListener - [INFO] - Successfully connected to chain ID 80001 at https://polygon-mumbai.infura.io/v3/...
2023-10-27 14:30:04 - ExDexBridgeListener - [INFO] - Minter service initialized for address: 0xRelayerAddress...
2023-10-27 14:30:04 - ExDexBridgeListener - [INFO] - Bridge Orchestrator initialized. Starting main loop...
2023-10-27 14:30:04 - ExDexBridgeListener - [INFO] - Scanning for 'TokensLocked' events from block 4850101 to 4850150.
2023-10-27 14:30:06 - ExDexBridgeListener - [INFO] - Found 1 new 'TokensLocked' event(s).
2023-10-27 14:30:06 - ExDexBridgeListener - [INFO] - Validating event for transaction: 0xabc123...
2023-10-27 14:30:06 - ExDexBridgeListener - [INFO] - Event validation successful for tx: 0xabc123...
2023-10-27 14:30:06 - ExDexBridgeListener - [INFO] - Preparing to mint 500000000000000000 tokens for 0xRecipientAddress... on chain 80001.
2023-10-27 14:30:07 - ExDexBridgeListener - [INFO] - --- TRANSACTION SIMULATION ---
2023-10-27 14:30:07 - ExDexBridgeListener - [INFO] - Successfully built and signed minting transaction.
2023-10-27 14:30:07 - ExDexBridgeListener - [INFO] - Simulated Tx Hash: 0xdef456...
2023-10-27 14:30:07 - ExDexBridgeListener - [INFO] - Recipient: 0xRecipientAddress...
2023-10-27 14:30:07 - ExDexBridgeListener - [INFO] - Amount (wei): 500000000000000000
2023-10-27 14:30:07 - ExDexBridgeListener - [INFO] - Originating Tx Hash: 0xabc123...
2023-10-27 14:30:07 - ExDexBridgeListener - [INFO] - --- END SIMULATION ---
2023-10-27 14:30:22 - ExDexBridgeListener - [INFO] - Scanning for 'TokensLocked' events from block 4850151 to 4850165.
2023-10-27 14:30:23 - ExDexBridgeListener - [INFO] - No new events found. Waiting for next interval...
```