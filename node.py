"""Local HTTP node. Uses the standard library only for transport."""
import argparse
import json
import threading
import urllib.request
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse
from chain import Blockchain, work, wallet, txid, merkle_proof, verify_proof

def request(url, data=None, method=None, timeout=15):
    body = json.dumps(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=body, method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        return json.load(error)

class Node:
    def __init__(self, path):
        self.blockchain = Blockchain(path)
        self.peers = set()
        self.lock = threading.RLock()

    def broadcast(self, route, payload):
        with self.lock:
            peers = list(self.peers)
        for peer in peers:
            try:
                request(peer + route, payload, timeout=4)
            except (OSError, ValueError):
                continue

    def sync(self):
        with self.lock:
            peers = list(self.peers)
        candidates = []
        for peer in peers:
            try:
                candidates.append(request(peer + "/chain", timeout=4)["chain"])
            except (OSError, ValueError, KeyError, TypeError):
                continue
        adopted = False
        with self.lock:
            for candidate in candidates:
                ok, _ = self.blockchain.adopt(candidate)
                adopted |= ok
            return {"ok": True, "adopted": adopted, "height": len(self.blockchain.chain)-1,
                    "work": work(self.blockchain.chain), "mempool": len(self.blockchain.mempool)}

def serve(port, path, peers=()):
    node = Node(path)
    node.peers.update(peers)
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            print(f"[{port}] {fmt % args}", flush=True)

        def reply(self, body, code=200):
            raw = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            try:
                path = urlparse(self.path).path
                with node.lock:
                    bc = node.blockchain
                    if path == "/chain":
                        result = {"chain": bc.chain, "work": work(bc.chain)}
                    elif path == "/headers":
                        result = {"headers": [{"header": block["header"], "hash": block["hash"]} for block in bc.chain]}
                    elif path == "/status":
                        result = {"height": len(bc.chain)-1, "tip": bc.chain[-1]["hash"],
                                  "work": work(bc.chain), "mempool": len(bc.mempool),
                                  "peers": sorted(node.peers)}
                    elif path == "/mempool":
                        result = {"transactions": bc.mempool}
                    elif path == "/validate":
                        ok, reason = bc.verify()
                        result = {"ok": ok, "reason": reason}
                    elif path.startswith("/balance/"):
                        result = bc.balance(path.split("/")[-1])
                    elif path.startswith("/proof/"):
                        _, _, height, index = path.split("/")
                        block = bc.chain[int(height)]
                        idx = int(index)
                        tx = block["transactions"][idx]
                        proof = merkle_proof(block["transactions"], idx)
                        result = {"tx": tx, "proof": proof, "header": block["header"],
                                  "verified": verify_proof(tx, proof, block["header"]["merkle_root"])}
                    else:
                        self.reply({"error": "Not found"}, 404); return
                self.reply(result)
            except (ValueError, KeyError, IndexError, TypeError) as e:
                self.reply({"error": str(e)}, 400)

        def do_POST(self):
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 <= length <= 2_000_000:
                    self.reply({"error": "Invalid body size"}, 400); return
                body = json.loads(self.rfile.read(length) or b"{}")
                path = urlparse(self.path).path
                relay = None
                if path == "/sync":
                    self.reply(node.sync()); return
                with node.lock:
                    bc = node.blockchain
                    if path == "/wallet":
                        result = wallet()
                    elif path == "/transactions":
                        ok, reason = bc.submit(body)
                        result = {"ok": ok, "reason": reason}
                        if ok:
                            result["txid"] = txid(body)
                            relay = ("/transactions", body)
                    elif path == "/mine":
                        block = bc.mine(body["address"])
                        result = {"ok": True, "block": block}
                        relay = ("/block", block)
                    elif path == "/block":
                        ok, reason = bc.add_block(body)
                        result = {"ok": ok, "reason": reason}
                        if ok:
                            relay = ("/block", body)
                    elif path == "/peers":
                        peer = body["url"].rstrip("/")
                        u = urlparse(peer)
                        if u.scheme != "http" or u.hostname not in ("127.0.0.1", "localhost") or not u.port:
                            raise ValueError("Only local HTTP peers are supported")
                        if body.get("remove"):
                            node.peers.discard(peer)
                        else:
                            node.peers.add(peer)
                        result = {"ok": True, "peers": sorted(node.peers)}
                    else:
                        self.reply({"error": "Not found"}, 404); return
                # Relay outside the state lock, and in a new thread, preventing cyclic deadlocks.
                if relay:
                    threading.Thread(target=node.broadcast, args=relay, daemon=True).start()
                elif path == "/block" and not result["ok"]:
                    # A competing or ahead block triggers synchronization with known peers.
                    if body.get("header", {}).get("index", 0) >= len(node.blockchain.chain)-1:
                        threading.Thread(target=node.sync, daemon=True).start()
                self.reply(result, 200 if result.get("ok", True) else 400)
            except (ValueError, KeyError, IndexError, TypeError, AttributeError) as e:
                self.reply({"ok": False, "reason": str(e)}, 400)
    print(f"Node listening on http://127.0.0.1:{port}", flush=True)
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, required=True)
    p.add_argument("--data", required=True)
    p.add_argument("--peer", action="append", default=[])
    a = p.parse_args()
    serve(a.port, a.data, a.peer)
