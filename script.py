import os
import json
import time
import logging
from typing import Dict, Any, Optional

import requests
from web3 import Web3
from web3.contract import Contract
from web3.middleware import geth_poa_middleware
from dotenv import load_dotenv

# --- Basic Configuration ---
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - [%(levelname)s] - %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)
logger = logging.getLogger('ExDexBridgeListener')

class ConfigManager:
    """Manages loading and accessing configuration from environment variables."""
    def __init__(self):
        """Loads environment variables from a .env file."""
        load_dotenv()
        self.source_rpc_url: Optional[str] = os.getenv('SOURCE_RPC_URL')
        self.destination_rpc_url: Optional[str] = os.getenv('DESTINATION_RPC_URL')
        self.source_bridge_address: Optional[str] = os.getenv('SOURCE_BRIDGE_CONTRACT_ADDRESS')
        self.destination_bridge_address: Optional[str] = os.getenv('DESTINATION_BRIDGE_CONTRACT_ADDRESS')
        self.listener_private_key: Optional[str] = os.getenv('LISTENER_PRIVATE_KEY')
        self.confirmation_blocks: int = int(os.getenv('CONFIRMATION_BLOCKS', '12'))
        self.scan_interval_seconds: int = int(os.getenv('SCAN_INTERVAL_SECONDS', '15'))
        self.state_file_path: str = os.getenv('STATE_FILE_PATH', 'bridge_listener_state.json')
        self.validator_api_url: Optional[str] = os.getenv('VALIDATOR_API_URL')

        self._validate_config()

    def _validate_config(self):
        """Ensures all critical configuration variables are present."""
        required_vars = [
            'source_rpc_url', 'destination_rpc_url',
            'source_bridge_address', 'destination_bridge_address',
            'listener_private_key'
        ]
        for var in required_vars:
            if not getattr(self, var):
                raise ValueError(f"Missing required environment variable: {var.upper()}")
        logger.info("Configuration loaded and validated successfully.")

class BlockchainConnector:
    """Handles connection to an EVM-compatible blockchain and contract interactions."""
    def __init__(self, rpc_url: str, contract_address: str, contract_abi: Dict[str, Any]):
        """
        Initializes a Web3 instance and a contract object.

        Args:
            rpc_url (str): The RPC endpoint URL for the blockchain node.
            contract_address (str): The address of the smart contract.
            contract_abi (Dict[str, Any]): The ABI of the smart contract.
        """
        self.w3 = Web3(Web3.HTTPProvider(rpc_url))
        # Inject middleware for PoA chains like Goerli, Sepolia, BSC, Polygon
        self.w3.middleware_onion.inject(geth_poa_middleware, layer=0)
        
        if not self.w3.is_connected():
            raise ConnectionError(f"Failed to connect to blockchain via RPC: {rpc_url}")
        
        self.chain_id = self.w3.eth.chain_id
        logger.info(f"Successfully connected to chain ID {self.chain_id} at {rpc_url}")
        
        self.contract_address = self.w3.to_checksum_address(contract_address)
        self.contract: Contract = self.w3.eth.contract(
            address=self.contract_address, 
            abi=contract_abi
        )

class EventScanner:
    """
    Scans the source blockchain for specific events, managing state to prevent reprocessing.
    """
    def __init__(self, connector: BlockchainConnector, config: ConfigManager):
        """
        Args:
            connector (BlockchainConnector): The connector for the source blockchain.
            config (ConfigManager): The application configuration manager.
        """
        self.connector = connector
        self.config = config
        self.last_scanned_block = self._load_last_scanned_block()

    def _load_last_scanned_block(self) -> int:
        """Loads the last scanned block number from the state file."""
        try:
            with open(self.config.state_file_path, 'r') as f:
                state = json.load(f)
                block = state.get('last_scanned_block', 0)
                logger.info(f"Resuming scan from block {block} (loaded from state file).")
                return block
        except (FileNotFoundError, json.JSONDecodeError):
            logger.warning("State file not found or invalid. Starting scan from scratch.")
            return 0

    def _save_last_scanned_block(self, block_number: int):
        """Saves the last scanned block number to the state file."""
        with open(self.config.state_file_path, 'w') as f:
            json.dump({'last_scanned_block': block_number}, f)

    def scan_for_events(self, event_name: str) -> list:
        """
        Scans a range of blocks for new events.

        Args:
            event_name (str): The name of the event to scan for (e.g., 'TokensLocked').

        Returns:
            list: A list of processed event log entries.
        """
        try:
            latest_block = self.connector.w3.eth.block_number
            # Set the starting block for the scan
            from_block = self.last_scanned_block + 1
            if from_block == 1:
                # On first run, start from a recent block to avoid scanning the entire chain
                from_block = latest_block - 100 
                logger.info(f"First run detected. Starting scan from block {from_block}.")

            # Ensure we don't scan past the confirmed block height
            to_block = latest_block - self.config.confirmation_blocks
            if from_block > to_block:
                logger.info(f"Waiting for more blocks to be confirmed. Current latest: {latest_block}, required confirmations: {self.config.confirmation_blocks}")
                return []

            logger.info(f"Scanning for '{event_name}' events from block {from_block} to {to_block}.")
            
            event_filter = self.connector.contract.events[event_name].create_filter(
                fromBlock=from_block,
                toBlock=to_block
            )
            events = event_filter.get_all_entries()
            
            if events:
                logger.info(f"Found {len(events)} new '{event_name}' event(s).")

            # Update state only after a successful scan
            self.last_scanned_block = to_block
            self._save_last_scanned_block(to_block)
            
            return events

        except Exception as e:
            logger.error(f"An error occurred during event scanning: {e}")
            return []

class TransactionValidator:
    """Performs validation checks on event data before processing."""
    MIN_BRIDGE_AMOUNT = 1000  # Example: Minimum amount to bridge (in wei)
    MAX_BRIDGE_AMOUNT = 1000000000000000000  # Example: 1 token (in wei)

    def __init__(self, api_url: Optional[str]):
        """
        Args:
            api_url (Optional[str]): The URL of an external API for extra validation.
        """
        self.api_url = api_url

    def validate(self, event_data: Dict[str, Any]) -> bool:
        """
        Runs a series of checks on the event data.

        Args:
            event_data (Dict[str, Any]): The 'args' dictionary from an event log.

        Returns:
            bool: True if the event is valid, False otherwise.
        """
        logger.info(f"Validating event for transaction: {event_data.get('transactionHash', b'').hex()}")
        # 1. Amount Check
        amount = event_data.get('amount')
        if amount is None or not (self.MIN_BRIDGE_AMOUNT <= amount <= self.MAX_BRIDGE_AMOUNT):
            logger.warning(f"Validation failed: Amount {amount} is outside the valid range.")
            return False

        # 2. Destination Address Check
        destination_address = event_data.get('recipient')
        if not Web3.is_address(destination_address):
            logger.warning(f"Validation failed: Invalid destination address '{destination_address}'.")
            return False
        
        # 3. External API Check (Simulated)
        if self.api_url:
            try:
                payload = {'address': destination_address, 'chainId': event_data.get('destinationChainId')}
                response = requests.post(self.api_url, json=payload, timeout=5)
                if response.status_code != 200 or not response.json().get('isValid'):
                    logger.warning(f"Validation failed: External API check failed for address {destination_address}.")
                    return False
                logger.info("External API validation successful.")
            except requests.RequestException as e:
                logger.error(f"Could not reach validator API: {e}")
                # Fail-safe: Decide whether to proceed or halt on API failure.
                # For this simulation, we will halt.
                return False
        
        logger.info(f"Event validation successful for tx: {event_data.get('transactionHash', b'').hex()}")
        return True


class DestinationChainMinter:
    """
    Constructs, signs, and (simulates) sending a transaction to the destination chain.
    """
    def __init__(self, connector: BlockchainConnector, config: ConfigManager):
        """
        Args:
            connector (BlockchainConnector): The connector for the destination blockchain.
            config (ConfigManager): The application configuration manager.
        """
        self.connector = connector
        self.config = config
        self.account = self.connector.w3.eth.account.from_key(self.config.listener_private_key)
        logger.info(f"Minter service initialized for address: {self.account.address}")

    def process_minting_request(self, event_data: Dict[str, Any]):
        """
        Prepares and simulates sending a minting transaction.

        Args:
            event_data (Dict[str, Any]): The validated event data.
        """
        try:
            recipient = self.connector.w3.to_checksum_address(event_data['recipient'])
            amount = event_data['amount']
            source_tx_hash = event_data['transactionHash']

            logger.info(f"Preparing to mint {amount} tokens for {recipient} on chain {self.connector.chain_id}.")

            # Build the transaction to call the 'mintBridgedTokens' function
            nonce = self.connector.w3.eth.get_transaction_count(self.account.address)
            tx_params = {
                'from': self.account.address,
                'nonce': nonce,
                'gas': 200000, # A reasonable gas limit
                'gasPrice': self.connector.w3.eth.gas_price,
                'chainId': self.connector.chain_id
            }

            mint_tx = self.connector.contract.functions.mintBridgedTokens(
                recipient,
                amount,
                source_tx_hash
            ).build_transaction(tx_params)

            # Sign the transaction
            signed_tx = self.connector.w3.eth.account.sign_transaction(mint_tx, self.config.listener_private_key)
            
            # --- SIMULATION --- #
            # In a real system, you would send the raw transaction:
            # tx_hash = self.connector.w3.eth.send_raw_transaction(signed_tx.rawTransaction)
            # logger.info(f"Sent minting transaction. Hash: {tx_hash.hex()}")
            # receipt = self.connector.w3.eth.wait_for_transaction_receipt(tx_hash)
            # logger.info(f"Minting transaction confirmed. Status: {receipt.status}")
            # --- END SIMULATION --- #
            
            logger.info("--- TRANSACTION SIMULATION ---")
            logger.info(f"Successfully built and signed minting transaction.")
            logger.info(f"Simulated Tx Hash: {signed_tx.hash.hex()}")
            logger.info(f"Recipient: {recipient}")
            logger.info(f"Amount (wei): {amount}")
            logger.info(f"Originating Tx Hash: {source_tx_hash.hex()}")
            logger.info("--- END SIMULATION ---")

        except Exception as e:
            logger.error(f"Failed to process minting request for tx {event_data.get('transactionHash', b'').hex()}: {e}", exc_info=True)


class BridgeOrchestrator:
    """
    The main orchestrator that coordinates all components of the bridge listener.
    """
    def __init__(self, source_abi: str, dest_abi: str):
        """
        Initializes all necessary components for the bridge operation.
        
        Args:
            source_abi (str): JSON string of the source contract ABI.
            dest_abi (str): JSON string of the destination contract ABI.
        """
        self.config = ConfigManager()
        
        self.source_connector = BlockchainConnector(
            self.config.source_rpc_url,
            self.config.source_bridge_address,
            json.loads(source_abi)
        )
        self.destination_connector = BlockchainConnector(
            self.config.destination_rpc_url,
            self.config.destination_bridge_address,
            json.loads(dest_abi)
        )
        self.scanner = EventScanner(self.source_connector, self.config)
        self.validator = TransactionValidator(self.config.validator_api_url)
        self.minter = DestinationChainMinter(self.destination_connector, self.config)
        self.is_running = True
        logger.info("Bridge Orchestrator initialized. Starting main loop...")

    def run(self):
        """Runs the main event listening and processing loop."""
        while self.is_running:
            try:
                # 1. Scan for new events
                events = self.scanner.scan_for_events('TokensLocked')

                for event in events:
                    # Add tx hash to event args for easier logging/processing
                    event['args']['transactionHash'] = event['transactionHash']

                    # 2. Validate each event
                    if self.validator.validate(event['args']):
                        # 3. Process the minting on the destination chain
                        self.minter.process_minting_request(event['args'])
                    else:
                        logger.warning(f"Skipping invalid event from transaction: {event['transactionHash'].hex()}")
                
                # Wait before the next scan
                if not events:
                    logger.info("No new events found. Waiting for next interval...")
                time.sleep(self.config.scan_interval_seconds)
            
            except KeyboardInterrupt:
                self.is_running = False
                logger.info("Shutdown signal received. Exiting...")
            except Exception as e:
                logger.critical(f"An unhandled error occurred in the main loop: {e}", exc_info=True)
                time.sleep(self.config.scan_interval_seconds * 2) # Longer delay on critical failure

if __name__ == "__main__":
    # --- Contract ABIs (simplified for demonstration) ---
    # In a real project, these would be loaded from JSON files.
    SOURCE_BRIDGE_ABI = '''
    [
        {
            "anonymous": false,
            "inputs": [
                {"indexed": true, "name": "sender", "type": "address"},
                {"indexed": true, "name": "recipient", "type": "address"},
                {"indexed": false, "name": "amount", "type": "uint256"},
                {"indexed": false, "name": "destinationChainId", "type": "uint256"}
            ],
            "name": "TokensLocked",
            "type": "event"
        }
    ]
    '''

    DESTINATION_BRIDGE_ABI = '''
    [
        {
            "constant": false,
            "inputs": [
                {"name": "recipient", "type": "address"},
                {"name": "amount", "type": "uint256"},
                {"name": "sourceTransactionHash", "type": "bytes32"}
            ],
            "name": "mintBridgedTokens",
            "outputs": [],
            "payable": false,
            "stateMutability": "nonpayable",
            "type": "function"
        }
    ]
    '''

    try:
        orchestrator = BridgeOrchestrator(SOURCE_BRIDGE_ABI, DESTINATION_BRIDGE_ABI)
        orchestrator.run()
    except (ValueError, ConnectionError) as e:
        logger.critical(f"Failed to initialize the Bridge Orchestrator: {e}")
