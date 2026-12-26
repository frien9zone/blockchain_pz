"""One-command local network or reproducible three-process fork demonstration."""
import argparse
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from chain import wallet, sign_tx, txid
from node import request
from light_client import LightClient

PORTS = (8001, 8002, 8003)
URLS = [f"http://127.0.0.1:{port}" for port in PORTS]
ROOT = Path(__file__).resolve().parent

def wait_for(predicate, seconds=12):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        try:
            if predicate():
                return
        except (OSError, KeyError, ValueError):
            pass
        time.sleep(0.1)
    raise RuntimeError("Timed out waiting for network")

def launch(data, logs=None):
    processes = []
    data = Path(data)
    data.mkdir(parents=True, exist_ok=True)
    if logs:
        logs = Path(logs); logs.mkdir(parents=True, exist_ok=True)
    try:
        for i, port in enumerate(PORTS):
            cmd = [sys.executable, "-u", str(ROOT/"node.py"), "--port", str(port),
                   "--data", str(data/f"node{port}.json")]
            logfile = (logs/f"node{port}.log").open("w") if logs else None
            try:
                processes.append(subprocess.Popen(cmd, stdout=logfile, stderr=subprocess.STDOUT))
            finally:
                if logfile:
                    logfile.close()
        for url in URLS:
            wait_for(lambda url=url: request(url+"/status").get("height") is not None)
        for i, a in enumerate(URLS):
            for j, b in enumerate(URLS):
                if i != j:
                    request(a+"/peers", {"url": b})
        return processes
    except BaseException:
        stop(processes)
        raise

def stop(processes):
    for proc in processes:
        proc.terminate()
    for proc in processes:
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()

def status():
    return [request(url+"/status") for url in URLS]

def display(title):
    print(title)
    for port, s in zip(PORTS, status()):
        print(f"  {port}: height={s['height']} work={s['work']} tip={s['tip'][:14]}... mempool={s['mempool']}")

def demo():
    results = ROOT/"results"
    with tempfile.TemporaryDirectory() as t:
        processes = launch(t, results/"node_logs")
        try:
            a,b,c = URLS
            alice, bob, miner = wallet(), wallet(), wallet()
            print("$ python network.py demo")
            print("Three independent node PIDs:", ", ".join(str(p.pid) for p in processes))
            display("Connected local network:")
            request(a+"/mine", {"address": alice["address"]})
            wait_for(lambda: all(s["height"] == 1 for s in status()))
            payment = sign_tx(alice["private_key"], bob["address"], 5, 1, 1)
            assert request(a+"/transactions", payment)["ok"]
            wait_for(lambda: all(s["mempool"] == 1 for s in status()))
            display("Signed transaction propagated to all mempools:")
            assert request(b+"/mine", {"address": miner["address"]})["ok"]
            wait_for(lambda: all(s["height"] == 2 and s["mempool"] == 0 for s in status()))
            assert len({s["tip"] for s in status()}) == 1
            display("Common block and synchronized chains:")
            print("All nodes validate:", [request(url+"/validate")["ok"] for url in URLS])
            light = LightClient()
            light.sync(a)
            proof = request(a+"/proof/2/1")
            included = light.includes(2, proof["tx"], proof["proof"])
            assert included
            print(f"Light client: headers={len(light.headers)} full_blocks=0 proof_valid={included}")
            print("--- FORK ---")
            for x,y in [(a,c),(b,c),(c,a),(c,b)]:
                request(x+"/peers", {"url":y,"remove":True})
            print("Node 8003 isolated from nodes 8001 and 8002.")
            orphan = sign_tx(alice["private_key"], bob["address"], 7, 2, 2)
            assert request(c+"/transactions", orphan)["ok"]
            assert request(c+"/mine", {"address": miner["address"]})["ok"]
            assert request(a+"/mine", {"address": miner["address"]})["ok"]
            wait_for(lambda: request(b+"/status")["height"] == 3)
            assert request(b+"/mine", {"address": miner["address"]})["ok"]
            wait_for(lambda: request(a+"/status")["height"] == 4)
            display("Divergent branches after mining:")
            for x,y in [(a,c),(b,c),(c,a),(c,b)]:
                request(x+"/peers", {"url":y})
            result = request(c+"/sync", {})
            print("Node 8003 sync:", result)
            wait_for(lambda: len({s["tip"] for s in status()}) == 1)
            display("After reconnection and greater-work selection:")
            pool = request(c+"/mempool")["transactions"]
            assert result["adopted"] and txid(orphan) in [txid(tx) for tx in pool]
            print("Orphaned transaction returned to mempool:", txid(orphan)[:20]+"...")
            print("All nodes validate:", [request(url+"/validate")["ok"] for url in URLS])
            print("PASS: synchronized, fork resolved, orphan restored.")
        finally:
            stop(processes)

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=["start","demo"])
    p.add_argument("--data", default="data")
    args = p.parse_args()
    if args.mode == "demo":
        demo()
    else:
        procs = launch(args.data)
        print("Three nodes ready:", ", ".join(URLS), flush=True)
        try:
            while all(p.poll() is None for p in procs):
                time.sleep(1)
        except KeyboardInterrupt:
            pass
        finally:
            stop(procs)
