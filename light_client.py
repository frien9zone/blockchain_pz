"""SPV-like client: retains block headers, not the transaction lists."""
import argparse
import json
from chain import genesis, next_difficulty, block_hash, verify_proof, integer, HEADER_FIELDS
from node import request

class LightClient:
    def __init__(self):
        self.headers = []

    def sync(self, peer):
        candidate = request(peer.rstrip("/")+"/headers")["headers"]
        if not self.accept(candidate):
            raise ValueError("Invalid header chain")
        return len(self.headers)

    def accept(self, candidate):
        try:
            g = genesis()
            if not candidate or candidate[0] != {"header": g["header"], "hash": g["hash"]}:
                return False
            for i, block in enumerate(candidate):
                h = block["header"]
                if set(h) != set(HEADER_FIELDS) or block["hash"] != block_hash(h):
                    return False
                if not integer(h["difficulty"],1) or h["difficulty"] > 5:
                    return False
                if not block["hash"].startswith("0"*h["difficulty"]):
                    return False
                if not integer(h["index"]) or h["index"] != i or not integer(h["nonce"]) or not integer(h["timestamp"]):
                    return False
                if i and (h["previous_hash"] != candidate[i-1]["hash"] or
                          h["timestamp"] <= candidate[i-1]["header"]["timestamp"] or
                          h["difficulty"] != next_difficulty(candidate[:i])):
                    return False
            # Retain greatest known work, with ties retaining the existing history.
            score = lambda chain: sum(16**x["header"]["difficulty"] for x in chain[1:])
            if self.headers and score(candidate) < score(self.headers):
                return False
            if not self.headers or score(candidate) > score(self.headers):
                self.headers = candidate
            return True
        except (KeyError, ValueError, TypeError, AttributeError):
            return False

    def includes(self, height, tx, proof):
        return 0 <= height < len(self.headers) and verify_proof(
            tx, proof, self.headers[height]["header"]["merkle_root"])

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--node", default="http://127.0.0.1:8001")
    p.add_argument("height", type=int); p.add_argument("index", type=int)
    a = p.parse_args()
    client = LightClient()
    n = client.sync(a.node)
    result = request(a.node.rstrip("/") + f"/proof/{a.height}/{a.index}")
    print(json.dumps({"stored_headers": n, "stored_full_blocks": 0,
                      "included": client.includes(a.height,result["tx"],result["proof"])}, indent=2))
