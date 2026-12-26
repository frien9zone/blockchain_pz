"""Five reproducible educational integrity and transaction-validation scenarios."""
from chain import *

def demo():
    a,b,c = wallet(), wallet(), wallet()
    def fresh():
        bc = Blockchain()
        bc.mine(a["address"])
        return bc
    def tx(amount=10, fee=1, nonce=1):
        return sign_tx(a["private_key"], b["address"], amount, fee, nonce)
    print("$ python attacks.py")
    print("[1] MODIFY OLD TRANSACTION")
    bc = fresh()
    bc.submit(tx()); bc.mine(c["address"]); bc.mine(c["address"])
    print("Before:", bc.verify())
    bc.chain[2]["transactions"][1]["amount"] = 20
    print("Changed block 2 payment amount: 10 -> 20")
    result = bc.verify()
    print("After:", result)
    assert not result[0] and "Merkle" in result[1]
    print("PASS\n")
    print("[2] MODIFY AND RE-MINE OLD BLOCK")
    bc = fresh()
    bc.submit(tx()); bc.mine(c["address"]); bc.mine(c["address"])
    block = bc.chain[2]
    old = block["hash"]
    block["transactions"][1]["amount"] = 20
    block["header"]["merkle_root"] = merkle_root(block["transactions"])
    block["header"], block["hash"] = mine_header(block["header"])
    print("Changed amount and recomputed Merkle root + valid PoW.")
    print("Old hash:", old[:18]+"...")
    print("New hash:", block["hash"][:18]+"...")
    print("Next block still refers to:", bc.chain[3]["header"]["previous_hash"][:18]+"...")
    result = bc.verify()
    print("Validation:", result)
    assert not result[0] and "broken previous hash" in result[1]
    print("PASS\n")
    print("[3] FORGED SIGNATURE")
    bc = fresh()
    forged = tx(); forged["signature"] = "0"*128
    result = bc.submit(forged)
    print("Replaced valid Ed25519 signature with 64 zero bytes.")
    print("Submission:", result); assert not result[0] and "signature" in result[1]
    print("PASS\n")
    print("[4] DOUBLE SPEND")
    bc = fresh()
    print("Confirmed balance:", bc.balance(a["address"])["balance"])
    first, second = bc.submit(tx(50,0,1)), bc.submit(tx(50,0,2))
    print("First payment of 50 (nonce 1):", first)
    print("Second payment of 50 (nonce 2):", second)
    print("Pending transactions:", len(bc.mempool))
    assert first[0] and not second[0] and "Insufficient" in second[1]
    print("PASS\n")
    print("[5] REPLAY CONFIRMED TRANSACTION")
    bc = fresh()
    original = tx()
    bc.submit(original); bc.mine(c["address"])
    print("Confirmed payment nonce:", bc.balance(a["address"])["nonce"])
    result = bc.submit(original)
    print("Resubmitted the exact same signed transaction:", result)
    assert not result[0] and "nonce" in result[1]
    print("PASS")
if __name__ == "__main__":
    demo()
