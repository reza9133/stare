"""Studionet access through genlayer-py 0.19.0 (Studio v0.123, Consensus v0.6).

Every deploy and write carries an explicit fee budget, paid from the sender's native balance.
One transaction can hold a confirmation and a hearing (up to three model calls and two page
loads per validator), so model calls get a larger time-unit allocation than the SDK default.

The scenario never trusts a receipt alone: after every write it reads contract state back.
"""

from __future__ import annotations

import datetime as dt
import json
import time
import urllib.request
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from typing import Any

GEN = 10**18
DEFAULT_RPC = "https://studio.genlayer.com/api"
EXPLORER_TX = "https://explorer-studio.genlayer.com/tx/"
EXPLORER_ADDRESS = "https://explorer-studio.genlayer.com/address/"
MIN_RPC_GAP = 1.5          # seconds; Studionet limits requests per minute per IP
RECEIPT_INTERVAL_MS = 4000
ATTEMPTS = 4

# Outcomes of a write
OK = "ok"                      # decided by consensus, contract returned
REVERTED = "reverted"          # decided by consensus, contract raised
NO_CONSENSUS = "no_consensus"  # validators did not agree: nothing changed
UNKNOWN = "unknown"            # receipt unreadable or the request failed: check state

# Statuses and vote results under which nothing executed, whatever a leader receipt says.
NOT_DECIDED = frozenset((
    "UNDETERMINED", "LEADER_TIMEOUT", "VALIDATORS_TIMEOUT", "CANCELED", "CANCELLED",
    "MAJORITY_DISAGREE", "MAJORITY_TIMEOUT", "NO_MAJORITY", "DETERMINISTIC_VIOLATION",
    "NONDET_DISAGREE", "TIMEOUT",
))


class ChainError(RuntimeError):
    pass


def log(message: str) -> None:
    print(f"[{dt.datetime.now().strftime('%H:%M:%S')}] {message}", flush=True)


@dataclass
class Tx:
    actor: str
    function: str
    tx_hash: str = ""
    outcome: str = UNKNOWN
    detail: str = ""
    seconds: float = 0.0
    sent: bool = False  # the transaction is, or may be, on the network

    @property
    def link(self) -> str:
        return EXPLORER_TX + self.tx_hash if self.tx_hash else ""


def _field(node: Any, key: str) -> Any:
    return node.get(key) if isinstance(node, dict) else getattr(node, key, None)


def _name(value: Any) -> str:
    return str(getattr(value, "value", value) or "")


def classify(receipt: Any) -> tuple[str, str]:
    """Turn a genlayer-py receipt into (outcome, short explanation)."""
    lifecycle = _field(receipt, "lifecycle") or {}
    state = _name(_field(lifecycle, "state"))
    for signal in (_field(lifecycle, "outcome"), state, _field(receipt, "status_name"),
                   _field(receipt, "result_name")):
        if _name(signal).upper() in NOT_DECIDED:
            return NO_CONSENSUS, _name(signal).upper()
    leaders = _field(_field(receipt, "consensus_data") or {}, "leader_receipt")
    if isinstance(leaders, dict):
        leaders = [leaders]
    leader = _name(_field(leaders[0], "execution_result")).upper() if leaders else ""
    top = _name(_field(receipt, "tx_execution_result_name")).upper()
    detail = f"state={state or '?'} leader={leader or '-'} execution={top or '-'}"
    if leader == "SUCCESS" or (not leader and top == "FINISHED_WITH_RETURN"):
        return OK, detail
    if leader == "ERROR" or (not leader and top == "FINISHED_WITH_ERROR"):
        return REVERTED, detail
    return UNKNOWN, detail


def find_contract_address(node: Any, keys=("contract_address", "contractAddress", "recipient",
                                           "to_address"), depth: int = 0) -> str:
    """The deployed address inside a deployment receipt (field names differ between nodes)."""
    for key in keys:
        stack = [(node, depth)]
        while stack:
            item, level = stack.pop()
            if level > 6:
                continue
            if isinstance(item, dict):
                value = item.get(key)
                if isinstance(value, str) and value.startswith("0x") and len(value) == 42 \
                        and int(value, 16) != 0:
                    return value
                stack.extend((child, level + 1) for child in item.values())
            elif isinstance(item, list):
                stack.extend((child, level + 1) for child in item)
    return ""


class StudioChain:
    """What the scenario needs from a network. The rehearsal provides a simulated twin."""

    def __init__(self, keys: dict, *, contract: str = "", rpc_url: str | None = None,
                 wait_seconds: int = 900, leader_units: int = 300, validator_units: int = 600):
        try:
            from genlayer_py import create_account, create_client
            from genlayer_py.chains import studionet
        except ImportError as error:  # pragma: no cover - depends on the environment
            raise ChainError("genlayer-py is missing: pip install -r requirements.txt") from error
        self.rpc_url = rpc_url or DEFAULT_RPC
        self.contract = contract
        self.wait_seconds = wait_seconds
        self.leader_units = leader_units
        self.validator_units = validator_units
        self._last_rpc = 0.0
        self._skew: float | None = None  # node clock minus local clock, in seconds
        self.accounts = {name: create_account(key) for name, key in keys.items()}
        self.client = create_client(chain=studionet, endpoint=self.rpc_url,
                                    account=next(iter(self.accounts.values())))

    # ---------------------------------------------------------------- plumbing
    def _pace(self) -> None:
        gap = time.monotonic() - self._last_rpc
        if gap < MIN_RPC_GAP:
            time.sleep(MIN_RPC_GAP - gap)
        self._last_rpc = time.monotonic()

    @staticmethod
    def _refused(error: Exception) -> bool:
        """The node turned the request away before doing anything with it."""
        text = str(error).lower()
        return "429" in text or "rate limit" in text or "too many requests" in text

    @staticmethod
    def _transient(error: Exception) -> bool:
        """Temporary transport, rate-limit, or gateway errors that warrant retrying."""
        if isinstance(error, (OSError, TimeoutError, ConnectionError)):
            return True
        text = str(error).lower()
        markers = (
            "429", "rate limit", "too many requests",
            "502", "503", "504", "bad gateway", "service unavailable",
            "gateway timeout", "temporarily unavailable", "timeout", "timed out",
            "connection reset", "connection aborted", "connection refused",
        )
        return any(marker in text for marker in markers)

    def _retrying(self, what: str, call):
        """For reads and quotes only: repeating them is harmless."""
        for attempt in range(1, ATTEMPTS + 1):
            self._pace()
            try:
                return call()
            except Exception as error:  # noqa: BLE001
                if attempt == ATTEMPTS:
                    raise
                log(f"  {what}: {str(error)[:160]} (retry {attempt})")
                time.sleep(5 * attempt)

    def _rpc(self, method: str, params: list) -> Any:
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
        request = urllib.request.Request(
            self.rpc_url, data=body.encode(),
            headers={"content-type": "application/json", "user-agent": "stare-live-e2e"})

        def send():
            with urllib.request.urlopen(request, timeout=60) as response:
                self._note_clock(response.headers.get("Date"))
                payload = json.loads(response.read().decode())
            if payload.get("error"):
                raise ChainError(f"{method}: {payload['error']}")
            return payload.get("result")

        return self._retrying(method, send)

    # ------------------------------------------------------- clock and accounts
    def _note_clock(self, header: str | None) -> None:
        try:
            self._skew = parsedate_to_datetime(header).timestamp() - time.time()
        except (TypeError, ValueError):
            pass  # no usable Date header: keep what we had

    def now(self) -> int:
        """The node's time, which is what contract deadlines are measured in."""
        if self._skew is None:
            try:
                self._rpc("eth_chainId", [])
            except Exception:  # noqa: BLE001 - fall back to the local clock for now
                pass
        return int(time.time() + (self._skew or 0))

    def sleep_until(self, timestamp: int, reason: str) -> None:
        if timestamp > self.now():
            log(f"waiting {timestamp - self.now()}s for {reason}")
        while timestamp > self.now():
            time.sleep(min(30, max(1, timestamp - self.now())))

    def pause(self, seconds: int) -> None:
        time.sleep(seconds)

    def _nonce(self, actor: str) -> int:
        return int(self._rpc("eth_getTransactionCount", [self.address(actor), "pending"]), 16)

    def _sent_since(self, actor: str, nonce: int | None) -> bool:
        """Whether a transaction left this account; unsure counts as yes."""
        if nonce is None:
            return False  # nothing was attempted yet
        try:
            return self._nonce(actor) != nonce
        except Exception:  # noqa: BLE001
            return True

    def _submit_once(self, actor: str, what: str, nonce: int, send):
        """``write_contract`` waits for the chain after sending, so even a rate-limit error
        can arrive once the transaction is already out. Repeat only if the nonce is unused."""
        for attempt in range(1, ATTEMPTS + 1):
            self._pace()
            try:
                return send()
            except Exception as error:  # noqa: BLE001
                if attempt == ATTEMPTS or not self._refused(error) \
                        or self._sent_since(actor, nonce):
                    raise
                log(f"  {what}: {str(error)[:160]} (retry {attempt})")
                time.sleep(5 * attempt)

    def address(self, actor: str) -> str:
        return self.accounts[actor].address

    def balance(self, actor: str) -> int:
        return int(self._rpc("eth_getBalance", [self.address(actor), "latest"]), 16)

    def fund(self, actor: str, amount: int) -> None:
        self._rpc("sim_fundAccount", [self.address(actor), amount])

    # ----------------------------------------------------------------- contract
    def read(self, function: str, args: list) -> Any:
        return self._retrying(function, lambda: self.client.read_contract(
            address=self.contract, function_name=function, args=args))

    def _fee_options(self, ai: bool) -> dict | None:
        if not ai:
            return None
        options = {}
        if self.leader_units:
            options["leaderTimeunitsAllocation"] = self.leader_units
        if self.validator_units:
            options["validatorTimeunitsAllocation"] = self.validator_units
        return options or None

    def _fees(self, actor: str, function: str, args: list, value: int, ai: bool):
        """Simulate the write so emitted transfers are budgeted; retry transient failures and
        fall back to the generic quote only when simulation fails with a non-transient error."""
        options = self._fee_options(ai)
        for attempt in range(1, ATTEMPTS + 1):
            self._pace()
            try:
                return self.client.estimate_transaction_fees_for_write(
                    address=self.contract, function_name=function, account=self.accounts[actor],
                    args=args, value=value, options=options)
            except Exception as error:  # noqa: BLE001
                if self._transient(error):
                    if attempt == ATTEMPTS:
                        # Do not drop messageAllocations (e.g. withdraw_credit) on transient outage.
                        raise
                    log(f"  fee simulation ({function}): {str(error)[:160]} (retry {attempt})")
                    time.sleep(5 * attempt)
                    continue
                # Expected for calls that revert during simulation.
                return self._retrying("fee quote",
                                      lambda: self.client.estimate_transaction_fees(options))

    def _receipt(self, tx_hash: str, wait_until: str, full: bool = False):
        return self.client.wait_for_transaction_receipt(
            transaction_hash=tx_hash, wait_until=wait_until, interval=RECEIPT_INTERVAL_MS,
            retries=max(10, self.wait_seconds * 1000 // RECEIPT_INTERVAL_MS),
            full_transaction=full)

    def write(self, actor: str, function: str, args: list, *, value: int = 0, ai: bool = False,
              finalize: bool = False) -> Tx:
        tx = Tx(actor, function)
        started = time.monotonic()
        nonce = None
        try:
            fees = self._fees(actor, function, args, value, ai)
            nonce = self._nonce(actor)
            tx.tx_hash = str(self._submit_once(actor, function, nonce, lambda:
                self.client.write_contract(
                    address=self.contract, function_name=function, account=self.accounts[actor],
                    args=args, value=value, fees=fees)))
            tx.sent = True
            receipt = self._receipt(tx.tx_hash, "finalized" if finalize else "decided")
            tx.outcome, tx.detail = classify(receipt)
        except Exception as error:  # noqa: BLE001
            tx.detail = f"{type(error).__name__}: {str(error)[:300]}"
            tx.sent = tx.sent or self._sent_since(actor, nonce)
        tx.seconds = round(time.monotonic() - started, 1)
        return tx

    def deploy(self, actor: str, code: str) -> str:
        fees = self._retrying("fee quote", self.client.estimate_transaction_fees)
        nonce = self._nonce(actor)
        tx_hash = str(self._submit_once(actor, "deploy", nonce, lambda: self.client.deploy_contract(
            code=code, args=[], account=self.accounts[actor], fees=fees)))
        log(f"deployment submitted: {EXPLORER_TX}{tx_hash}")
        receipt = self._receipt(tx_hash, "decided", full=True)
        outcome, detail = classify(receipt)
        if outcome in (REVERTED, NO_CONSENSUS):
            raise ChainError(f"Deployment {tx_hash} failed: {outcome} ({detail})")
        address = find_contract_address(receipt)
        if not address:
            raise ChainError(f"Deployed, but no address in the receipt. Copy it from "
                             f"{EXPLORER_TX}{tx_hash} and pass --address.")
        self.contract = address
        return address
