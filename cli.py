"""Wallets are generated and saved locally. Only signed transactions are sent."""
import argparse
import json
from pathlib import Path
from chain import sign_tx, wallet
from node import request

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--node", default="http://127.0.0.1:8001")
    sub = p.add_subparsers(dest="cmd", required=True)
    w = sub.add_parser("wallet"); w.add_argument("file")
    s = sub.add_parser("send"); s.add_argument("file"); s.add_argument("recipient")
    s.add_argument("amount", type=int); s.add_argument("fee", type=int); s.add_argument("nonce", type=int)
    m = sub.add_parser("mine"); m.add_argument("address")
    b = sub.add_parser("balance"); b.add_argument("address")
    peer = sub.add_parser("peer"); peer.add_argument("url"); peer.add_argument("--remove", action="store_true")
    proof = sub.add_parser("proof"); proof.add_argument("height", type=int); proof.add_argument("index", type=int)
    for name in ("status", "chain", "validate", "mempool", "sync"):
        sub.add_parser(name)
    a = p.parse_args()
    url = a.node.rstrip("/")
    if a.cmd == "wallet":
        w = wallet()
        path = Path(a.file)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8") as f:
            json.dump(w, f, indent=2)
        print(json.dumps({k: v for k, v in w.items() if k != "private_key"}, indent=2))
        return
    if a.cmd == "send":
        w = json.loads(Path(a.file).read_text())
        result = request(url + "/transactions", sign_tx(w["private_key"], a.recipient, a.amount, a.fee, a.nonce))
    elif a.cmd == "mine":
        result = request(url + "/mine", {"address": a.address})
    elif a.cmd == "balance":
        result = request(url + "/balance/" + a.address)
    elif a.cmd == "peer":
        result = request(url + "/peers", {"url": a.url, "remove": a.remove})
    elif a.cmd == "sync":
        result = request(url + "/sync", {})
    elif a.cmd == "proof":
        result = request(url + f"/proof/{a.height}/{a.index}")
    else:
        result = request(url + "/" + a.cmd)
    print(json.dumps(result, indent=2))
if __name__ == "__main__":
    main()
