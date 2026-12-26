"""Educational account-based blockchain: cryptography is library-assisted; consensus is not."""
from __future__ import annotations
import hashlib
import json
import os
import time
from copy import deepcopy
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives import serialization
from cryptography.exceptions import InvalidSignature

REWARD = 50
INITIAL_DIFFICULTY = 2
MIN_DIFFICULTY, MAX_DIFFICULTY = 1, 5
ADJUST_EVERY = 5
TARGET_MS = 10_000
BLOCK_LIMIT = 4  # payment transactions; coinbase is additional
ZERO = "0" * 64
TX_FIELDS = ("sender", "recipient", "amount", "fee", "nonce", "public_key", "signature")
HEADER_FIELDS = ("index", "timestamp", "previous_hash", "merkle_root", "difficulty", "nonce")


def canonical(value):
    """The same data always yields exactly the same bytes."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False).encode("utf-8")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def is_hex(s, n=64):
    return isinstance(s, str) and len(s) == n and all(c in "0123456789abcdef" for c in s)


def integer(x, minimum=0):
    return type(x) is int and x >= minimum


def address(public_key):
    return sha(bytes.fromhex(public_key))


def wallet():
    private = Ed25519PrivateKey.generate()
    secret = private.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw,
                                   serialization.NoEncryption()).hex()
    public = private.public_key().public_bytes(serialization.Encoding.Raw,
                                               serialization.PublicFormat.Raw).hex()
    return {"address": address(public), "public_key": public, "private_key": secret}


def sign_tx(secret, recipient, amount, fee, nonce):
    private = Ed25519PrivateKey.from_private_bytes(bytes.fromhex(secret))
    pub = private.public_key().public_bytes(serialization.Encoding.Raw,
                                          serialization.PublicFormat.Raw).hex()
    tx = {"sender": address(pub), "recipient": recipient, "amount": amount,
          "fee": fee, "nonce": nonce, "public_key": pub}
    tx["signature"] = private.sign(canonical(tx)).hex()
    return tx


def txid(tx):
    return sha(canonical(tx))


def valid_signature(tx):
    try:
        if set(tx) != set(TX_FIELDS) or not is_hex(tx["sender"]) or not is_hex(tx["recipient"]):
            return False
        if not is_hex(tx["public_key"]) or not is_hex(tx["signature"], 128):
            return False
        if address(tx["public_key"]) != tx["sender"]:
            return False
        msg = {k: v for k, v in tx.items() if k != "signature"}
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(tx["public_key"])).verify(
            bytes.fromhex(tx["signature"]), canonical(msg))
        return True
    except (ValueError, KeyError, TypeError, InvalidSignature):
        return False


def merkle_root(txs):
    level = [txid(tx) for tx in txs]
    if not level:
        return sha(b"")
    while len(level) > 1:
        if len(level) % 2:
            level.append(level[-1])
        level = [sha(bytes.fromhex(level[i] + level[i+1])) for i in range(0, len(level), 2)]
    return level[0]


def merkle_proof(txs, index):
    """Additional task: sibling hashes, with their position relative to current hash."""
    if not integer(index) or index >= len(txs):
        raise ValueError("Invalid transaction index")
    level = [txid(tx) for tx in txs]
    proof = []
    while len(level) > 1:
        if len(level) % 2:
            level.append(level[-1])
        sibling = index ^ 1
        proof.append({"side": "left" if sibling < index else "right", "hash": level[sibling]})
        level = [sha(bytes.fromhex(level[i] + level[i+1])) for i in range(0, len(level), 2)]
        index //= 2
    return proof


def verify_proof(tx, proof, root):
    try:
        current = txid(tx)
        for step in proof:
            sibling = step["hash"]
            if not is_hex(sibling) or step["side"] not in ("left", "right"):
                return False
            pair = sibling + current if step["side"] == "left" else current + sibling
            current = sha(bytes.fromhex(pair))
        return current == root
    except (KeyError, TypeError, ValueError):
        return False


def block_hash(header):
    return sha(canonical(header))


def mine_header(header):
    header = dict(header)
    prefix = "0" * header["difficulty"]
    header["nonce"] = 0
    while True:
        digest = block_hash(header)
        if digest.startswith(prefix):
            return header, digest
        header["nonce"] += 1


def coinbase(recipient, amount, height):
    return {"sender": None, "recipient": recipient, "amount": amount,
            "fee": 0, "nonce": height, "public_key": None, "signature": None}


def make_block(index, timestamp, prev, difficulty, txs):
    header = {"index": index, "timestamp": timestamp, "previous_hash": prev,
              "merkle_root": merkle_root(txs), "difficulty": difficulty, "nonce": 0}
    header, digest = mine_header(header)
    return {"header": header, "transactions": deepcopy(txs), "hash": digest}


def genesis():
    return make_block(0, 0, ZERO, INITIAL_DIFFICULTY, [])


def next_difficulty(chain):
    last = chain[-1]["header"]
    d = last["difficulty"]
    if last["index"] >= ADJUST_EVERY and last["index"] % ADJUST_EVERY == 0:
        first = chain[-ADJUST_EVERY]["header"]
        actual = last["timestamp"] - first["timestamp"]
        expected = (ADJUST_EVERY - 1) * TARGET_MS
        if actual < expected // 2:
            d += 1
        elif actual > expected * 2:
            d -= 1
    return min(MAX_DIFFICULTY, max(MIN_DIFFICULTY, d))


def work(chain):
    return sum(16 ** b["header"]["difficulty"] for b in chain[1:])


def payment_error(tx, balances, nonces, seen):
    """Return a precise reason or None; don't mutate state until validation succeeds."""
    if not isinstance(tx, dict) or set(tx) != set(TX_FIELDS):
        return "Invalid transaction fields"
    if not integer(tx["amount"], 1) or not integer(tx["fee"]) or not integer(tx["nonce"], 1):
        return "Invalid amount, fee or nonce"
    if not valid_signature(tx):
        return "Invalid signature"
    if tx["nonce"] != nonces.get(tx["sender"], 0) + 1:
        return "Invalid nonce (expected %d)" % (nonces.get(tx["sender"], 0) + 1)
    if txid(tx) in seen:
        return "Duplicate transaction"
    if balances.get(tx["sender"], 0) < tx["amount"] + tx["fee"]:
        return "Insufficient balance"
    return None


def apply_payment(tx, balances, nonces, seen):
    sender, recipient = tx["sender"], tx["recipient"]
    balances[sender] = balances.get(sender, 0) - tx["amount"] - tx["fee"]
    balances[recipient] = balances.get(recipient, 0) + tx["amount"]
    nonces[sender] = tx["nonce"]
    seen.add(txid(tx))


def validate_chain(chain):
    """Replay the entire chain without trusting any cached balance or nonce."""
    balances, nonces, seen = {}, {}, set()
    try:
        if not isinstance(chain, list) or not chain or chain[0] != genesis():
            return False, "Invalid genesis", balances, nonces, seen
        # First verify the structural commitments and links (before ledger execution).
        for i, block in enumerate(chain):
            if set(block) != {"header", "transactions", "hash"}:
                return False, "Invalid block fields", balances, nonces, seen
            h, txs = block["header"], block["transactions"]
            if set(h) != set(HEADER_FIELDS) or not isinstance(txs, list):
                return False, "Invalid header or transactions", balances, nonces, seen
            if (not integer(h["index"]) or h["index"] != i or
                    not integer(h["timestamp"]) or not integer(h["nonce"]) or
                    not integer(h["difficulty"], MIN_DIFFICULTY) or h["difficulty"] > MAX_DIFFICULTY):
                return False, f"Block {i}: invalid numeric fields", balances, nonces, seen
            if block["hash"] != block_hash(h) or not block["hash"].startswith("0" * h["difficulty"]):
                return False, f"Block {i}: invalid hash or Proof of Work", balances, nonces, seen
            if h["merkle_root"] != merkle_root(txs):
                return False, f"Block {i}: Merkle root mismatch", balances, nonces, seen
            if i:
                prev = chain[i-1]
                if h["previous_hash"] != prev["hash"]:
                    return False, f"Block {i}: broken previous hash", balances, nonces, seen
                if h["timestamp"] <= prev["header"]["timestamp"]:
                    return False, f"Block {i}: timestamp out of order", balances, nonces, seen
                if h["timestamp"] > int(time.time()*1000) + 120_000:
                    return False, f"Block {i}: future timestamp", balances, nonces, seen
                if h["difficulty"] != next_difficulty(chain[:i]):
                    return False, f"Block {i}: wrong difficulty", balances, nonces, seen
        for i, block in enumerate(chain[1:], 1):
            txs = block["transactions"]
            if not 1 <= len(txs) <= BLOCK_LIMIT + 1:
                return False, f"Block {i}: invalid block size", balances, nonces, seen
            fees = 0
            for tx in txs[1:]:
                reason = payment_error(tx, balances, nonces, seen)
                if reason:
                    return False, f"Block {i}: {reason}", balances, nonces, seen
                apply_payment(tx, balances, nonces, seen)
                fees += tx["fee"]
            reward = txs[0]
            if (not isinstance(reward, dict) or not is_hex(reward.get("recipient")) or
                    reward != coinbase(reward["recipient"], REWARD + fees, i) or
                    not integer(reward["amount"], 1) or not integer(reward["fee"]) or
                    not integer(reward["nonce"], 1)):
                return False, f"Block {i}: invalid miner reward", balances, nonces, seen
            recipient = reward["recipient"]
            balances[recipient] = balances.get(recipient, 0) + reward["amount"]
        return True, "Chain valid", balances, nonces, seen
    except (TypeError, KeyError, ValueError, AttributeError, OverflowError):
        return False, "Malformed chain", balances, nonces, seen


class Blockchain:
    def __init__(self, path=None):
        self.path = Path(path) if path else None
        self.chain = [genesis()]
        self.mempool = []
        if self.path and self.path.exists():
            candidate = json.loads(self.path.read_text(encoding="utf-8"))
            ok, reason, *_ = validate_chain(candidate)
            if not ok:
                raise ValueError("Stored chain rejected: " + reason)
            self.chain = candidate
        else:
            self.save()

    def save(self):
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temp = self.path.with_suffix(".tmp")
            temp.write_text(json.dumps(self.chain, indent=2), encoding="utf-8")
            os.replace(temp, self.path)

    def verify(self):
        ok, reason, *_ = validate_chain(self.chain)
        return ok, reason

    def state(self):
        ok, reason, balances, nonces, seen = validate_chain(self.chain)
        if not ok:
            raise ValueError(reason)
        return balances, nonces, seen

    def balance(self, addr):
        b, n, _ = self.state()
        return {"address": addr, "balance": b.get(addr, 0), "nonce": n.get(addr, 0)}

    def submit(self, tx):
        balances, nonces, seen = self.state()
        # Pending incoming funds are not spendable. Reserve outgoing amounts and fees.
        for pending in self.mempool:
            balances[pending["sender"]] -= pending["amount"] + pending["fee"]
            nonces[pending["sender"]] = pending["nonce"]
            seen.add(txid(pending))
        if isinstance(tx, dict) and txid(tx) in seen:
            return False, "Invalid nonce (confirmed/pending duplicate)"
        reason = payment_error(tx, balances, nonces, seen)
        if reason:
            return False, reason
        self.mempool.append(deepcopy(tx))
        return True, "Accepted"

    def restore_pending(self, pending):
        self.mempool = []
        remaining = list(pending)
        # Repeated passes handle out-of-order nonces on a reorganized chain.
        while remaining:
            next_round = []
            for tx in remaining:
                ok, _ = self.submit(tx)
                if not ok:
                    next_round.append(tx)
            if len(next_round) == len(remaining):
                break
            remaining = next_round

    def mine(self, miner, timestamp=None):
        if not is_hex(miner):
            raise ValueError("Invalid miner address")
        b, n, seen = self.state()
        # Highest fee among currently executable transactions, preserving sender nonces.
        waiting = sorted(self.mempool, key=lambda x: (-x["fee"], txid(x)))
        chosen = []
        while waiting and len(chosen) < BLOCK_LIMIT:
            candidate = next((tx for tx in waiting if not payment_error(tx, b, n, seen)), None)
            if candidate is None:
                break
            waiting.remove(candidate)
            chosen.append(candidate)
            apply_payment(candidate, b, n, seen)
        height = len(self.chain)
        timestamp = max(timestamp if timestamp is not None else int(time.time()*1000),
                        self.chain[-1]["header"]["timestamp"] + 1)
        txs = [coinbase(miner, REWARD + sum(tx["fee"] for tx in chosen), height)] + chosen
        block = make_block(height, timestamp, self.chain[-1]["hash"], next_difficulty(self.chain), txs)
        ok, reason = self.add_block(block)
        if not ok:
            raise ValueError(reason)
        return block

    def add_block(self, block):
        return self.adopt(self.chain + [block])

    def adopt(self, candidate):
        ok, reason, *_ = validate_chain(candidate)
        if not ok:
            return False, reason
        if work(candidate) <= work(self.chain):
            return False, "Candidate has no greater cumulative work"
        previous = self.chain
        confirmed = {txid(tx) for block in candidate[1:] for tx in block["transactions"][1:]}
        orphaned = [tx for block in previous[1:] for tx in block["transactions"][1:]
                    if txid(tx) not in confirmed]
        pending = [tx for tx in self.mempool if txid(tx) not in confirmed]
        self.chain = deepcopy(candidate)
        self.save()
        self.restore_pending(orphaned + pending)
        return True, "Accepted greater-work chain"
