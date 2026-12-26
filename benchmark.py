"""40 independent PoW trials, raw CSV and mean ± sample standard deviation."""
import csv
import json
import secrets
import statistics
import time
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from chain import mine_header, ZERO

def run():
    output = Path(__file__).resolve().parent/"results"
    output.mkdir(exist_ok=True)
    rows = []
    stats = []
    for difficulty in (1,2,3,4):
        times = []
        attempts = []
        for trial in range(1,11):
            # Random header commitment gives independent hash search per trial.
            header = {"index": 1, "timestamp": 1, "previous_hash": ZERO,
                      "merkle_root": secrets.token_hex(32), "difficulty": difficulty, "nonce": 0}
            start = time.perf_counter()
            found, digest = mine_header(header)
            elapsed = time.perf_counter()-start
            assert digest.startswith("0"*difficulty)
            times.append(elapsed); attempts.append(found["nonce"]+1)
            rows.append([difficulty, trial, elapsed, found["nonce"]+1])
        summary = {"difficulty": difficulty, "runs": len(times), "mean_seconds": statistics.mean(times),
                   "stdev_seconds": statistics.stdev(times), "min_seconds": min(times),
                   "max_seconds": max(times), "mean_attempts": statistics.mean(attempts)}
        stats.append(summary)
        print(f"d={difficulty}: n=10; mean={summary['mean_seconds']:.6f}s; SD={summary['stdev_seconds']:.6f}s; mean attempts={summary['mean_attempts']:.1f}")
    with (output/"mining.csv").open("w", newline="") as f:
        writer=csv.writer(f); writer.writerow(["difficulty","trial","seconds","attempts"]); writer.writerows(rows)
    (output/"benchmark.json").write_text(json.dumps(stats, indent=2))
    ds=[s["difficulty"] for s in stats]
    means=[s["mean_seconds"] for s in stats]
    sd=[s["stdev_seconds"] for s in stats]
    fig,ax=plt.subplots(figsize=(8,4.7))
    ax.errorbar(ds,means,yerr=[[m-s["min_seconds"] for s,m in zip(stats,means)],[s["max_seconds"]-m for s,m in zip(stats,means)]],fmt="o-",
                color="#185B8A",capsize=6,linewidth=2,label="Середнє; мінімум–максимум")
    # Dotted theoretical scaling from observed first level.
    ax.plot(ds,[means[0]*16**(d-1) for d in ds],"--",color="#C66A2B",label="Орієнтир: ×16 за рівень")
    ax.set_yscale("log"); ax.set_xticks(ds)
    ax.set_xlabel("Складність (кількість початкових нулів)")
    ax.set_ylabel("Час майнінгу, с (логарифмічна шкала)")
    ax.set_title("Залежність часу пошуку блока від складності")
    ax.grid(True,which="both",alpha=.22); ax.legend()
    fig.tight_layout(); fig.savefig(output/"mining.png",dpi=180); plt.close(fig)
if __name__ == "__main__":
    run()
