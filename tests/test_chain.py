import copy
import tempfile
import unittest
from pathlib import Path
from chain import *

class ChainTests(unittest.TestCase):
    def setUp(self):
        self.a, self.b, self.c = wallet(), wallet(), wallet()
        self.bc = Blockchain()
        self.bc.mine(self.a["address"])

    def tx(self, amount=5, fee=1, nonce=1, recipient=None):
        return sign_tx(self.a["private_key"], recipient or self.b["address"], amount, fee, nonce)

    def test_01_signature(self):
        tx = self.tx()
        self.assertTrue(valid_signature(tx))
        tx["amount"] += 1
        self.assertFalse(valid_signature(tx))

    def test_02_canonical(self):
        tx = self.tx()
        self.assertEqual(canonical(tx), canonical(dict(reversed(list(tx.items())))))

    def test_03_balance(self):
        self.assertEqual(self.bc.balance(self.a["address"])["balance"], REWARD)

    def test_04_double_spend(self):
        self.assertTrue(self.bc.submit(self.tx(50, 0, 1))[0])
        self.assertIn("Insufficient", self.bc.submit(self.tx(50, 0, 2))[1])

    def test_05_nonce(self):
        self.assertIn("nonce", self.bc.submit(self.tx(nonce=2))[1])

    def test_06_duplicate(self):
        tx = self.tx()
        self.assertTrue(self.bc.submit(tx)[0])
        self.assertFalse(self.bc.submit(tx)[0])

    def test_07_merkle_even(self):
        a,b = self.tx(nonce=1), self.tx(nonce=2)
        self.assertEqual(merkle_root([a,b]), sha(bytes.fromhex(txid(a)+txid(b))))

    def test_08_merkle_odd(self):
        a,b,c = [self.tx(nonce=i) for i in range(1,4)]
        left = sha(bytes.fromhex(txid(a)+txid(b)))
        right = sha(bytes.fromhex(txid(c)+txid(c)))
        self.assertEqual(merkle_root([a,b,c]), sha(bytes.fromhex(left+right)))

    def test_09_pow_reward_fees(self):
        self.bc.submit(self.tx(10, 2))
        block = self.bc.mine(self.c["address"])
        self.assertTrue(block["hash"].startswith("0"*block["header"]["difficulty"]))
        self.assertEqual(self.bc.balance(self.c["address"])["balance"], 52)
        self.assertEqual(self.bc.balance(self.a["address"])["balance"], 38)
        self.assertEqual(self.bc.balance(self.b["address"])["balance"], 10)

    def test_10_genesis_identical(self):
        self.assertEqual(Blockchain().chain[0], self.bc.chain[0])

    def test_11_persistence(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/"chain.json"
            a = Blockchain(path)
            a.mine(self.a["address"])
            self.assertEqual(Blockchain(path).chain, a.chain)

    def test_12_tamper_amount(self):
        self.bc.submit(self.tx())
        self.bc.mine(self.c["address"])
        self.bc.chain[2]["transactions"][1]["amount"] += 1
        self.assertIn("Merkle", self.bc.verify()[1])

    def test_13_rehashed_old_block(self):
        self.bc.submit(self.tx())
        self.bc.mine(self.c["address"])
        self.bc.mine(self.c["address"])
        b = self.bc.chain[2]
        b["transactions"][1]["amount"] += 1
        b["header"]["merkle_root"] = merkle_root(b["transactions"])
        b["header"], b["hash"] = mine_header(b["header"])
        self.assertIn("broken previous hash", self.bc.verify()[1])

    def test_14_forged_signature(self):
        tx = self.tx()
        tx["signature"] = "0"*128
        self.assertIn("signature", self.bc.submit(tx)[1])

    def test_15_confirmed_replay(self):
        tx = self.tx()
        self.bc.submit(tx)
        self.bc.mine(self.c["address"])
        self.assertIn("nonce", self.bc.submit(tx)[1])

    def test_16_difficulty_adjustment(self):
        fast = Blockchain()
        for i in range(1,6):
            fast.mine(self.a["address"], timestamp=1000*i)
        self.assertEqual(next_difficulty(fast.chain), 3)
        block = fast.mine(self.a["address"], timestamp=6000)
        self.assertEqual(block["header"]["difficulty"], 3)
        self.assertTrue(fast.verify()[0])

    def test_17_reorg_orphan(self):
        other = Blockchain()
        other.adopt(self.bc.chain)
        tx = self.tx()
        self.bc.submit(tx)
        self.bc.mine(self.c["address"])
        other.mine(self.b["address"])
        other.mine(self.b["address"])
        self.assertTrue(self.bc.adopt(other.chain)[0])
        self.assertEqual(self.bc.mempool, [tx])

    def test_18_cumulative_work_not_length(self):
        fast, slow = Blockchain(), Blockchain()
        for i in range(1,6):
            fast.mine(self.a["address"], timestamp=1000*i)
            slow.mine(self.b["address"], timestamp=100_000*i)
        fast.mine(self.a["address"], timestamp=6000)
        for i in range(6,8):
            slow.mine(self.b["address"], timestamp=100_000*i)
        self.assertLess(len(fast.chain), len(slow.chain))
        self.assertGreater(work(fast.chain), work(slow.chain))
        self.assertTrue(slow.adopt(fast.chain)[0])

    def test_19_merkle_proof(self):
        txs = [self.tx(nonce=i) for i in range(1,4)]
        proof = merkle_proof(txs, 2)
        self.assertTrue(verify_proof(txs[2], proof, merkle_root(txs)))
        txs[2]["amount"] += 1
        self.assertFalse(verify_proof(txs[2], proof, merkle_root([self.tx(nonce=i) for i in range(1,4)])))

    def test_20_fee_priority_and_limit(self):
        for miner in (self.a, self.b, self.c):
            self.bc.mine(miner["address"])
        txs = [self.tx(1, 1, 1), self.tx(1, 1, 2), self.tx(1, 1, 3),
               sign_tx(self.b["private_key"], self.a["address"], 1, 8, 1),
               sign_tx(self.c["private_key"], self.a["address"], 1, 5, 1)]
        for tx in txs:
            self.assertTrue(self.bc.submit(tx)[0])
        block = self.bc.mine(self.a["address"])
        self.assertEqual(len(block["transactions"]), BLOCK_LIMIT+1)
        self.assertEqual([x["fee"] for x in block["transactions"][1:3]], [8,5])
        self.assertEqual(len(self.bc.mempool), 1)

    def test_21_excess_reward(self):
        block = make_block(2, self.bc.chain[-1]["header"]["timestamp"]+1,
                           self.bc.chain[-1]["hash"], next_difficulty(self.bc.chain),
                           [coinbase(self.b["address"], 51, 2)])
        self.assertIn("reward", self.bc.add_block(block)[1])

    def test_22_wrong_difficulty(self):
        block = make_block(2, self.bc.chain[-1]["header"]["timestamp"]+1,
                           self.bc.chain[-1]["hash"], 1, [coinbase(self.b["address"], 50, 2)])
        self.assertIn("difficulty", self.bc.add_block(block)[1])

    def test_23_pending_incoming_not_spendable(self):
        self.bc.submit(self.tx(10, 1))
        tx = sign_tx(self.b["private_key"], self.c["address"], 5, 1, 1)
        self.assertIn("Insufficient", self.bc.submit(tx)[1])

    def test_24_invalid_file(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/"chain.json"
            path.write_text("[]")
            with self.assertRaises(ValueError):
                Blockchain(path)

    def test_25_light_client(self):
        from light_client import LightClient
        tx = self.tx()
        self.bc.submit(tx); block = self.bc.mine(self.c["address"])
        headers = [{"header": b["header"], "hash": b["hash"]} for b in self.bc.chain]
        client = LightClient()
        self.assertTrue(client.accept(headers))
        proof = merkle_proof(block["transactions"], 1)
        self.assertTrue(client.includes(2, tx, proof))
        self.assertTrue(all("transactions" not in h for h in client.headers))
        forged = dict(tx, amount=tx["amount"]+1)
        self.assertFalse(client.includes(2, forged, proof))
