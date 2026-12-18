from pathlib import Path
import pandas as pd
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[1]
C2PA_CSV = ROOT / "results" / "c2pa_results.csv"
HASH_SUMMARY_CSV = ROOT / "results" / "hash" / "hash_summary.csv"
FIG_DIR = ROOT / "results" / "figures"

def plot_c2pa():
    if not C2PA_CSV.exists():
        print(f"[SKIP] Missing {C2PA_CSV}")
        return

    df = pd.read_csv(C2PA_CSV)
    df = df[df["transform_code"] != "original_signed"]
    summary = df.groupby("transform_code", as_index=False).agg(
        manifest_presence_rate=("manifest_present", "mean"),
        validation_success_rate=("validation_success", "mean"),
    )
    summary["manifest_presence_rate"] *= 100
    summary["validation_success_rate"] *= 100

    summary.to_csv(ROOT / "results" / "c2pa_summary.csv", index=False, encoding="utf-8-sig")

    x = range(len(summary))
    width = 0.4

    plt.figure(figsize=(12, 5))
    plt.bar([i - width/2 for i in x], summary["manifest_presence_rate"], width=width, label="Manifest presence")
    plt.bar([i + width/2 for i in x], summary["validation_success_rate"], width=width, label="Validation success")
    plt.xticks(list(x), summary["transform_code"], rotation=45, ha="right")
    plt.ylabel("Rate (%)")
    plt.title("C2PA Manifest Preservation by Transformation")
    plt.legend()
    plt.tight_layout()
    plt.savefig(FIG_DIR / "fig_c2pa_preservation.png", dpi=300)
    plt.close()

def plot_hash():
    if not HASH_SUMMARY_CSV.exists():
        print(f"[SKIP] Missing {HASH_SUMMARY_CSV}")
        return

    df = pd.read_csv(HASH_SUMMARY_CSV)

    pivot = df.pivot_table(index="transform_code", columns="method", values="top1_accuracy")
    pivot = pivot.sort_index()

    plt.figure(figsize=(12, 5))
    for method in pivot.columns:
        plt.plot(pivot.index, pivot[method], marker="o", label=method)
    plt.xticks(rotation=45, ha="right")
    plt.ylabel("Top-1 Accuracy (%)")
    plt.title("Re-identification Accuracy by Hash Method")
    plt.legend()
    plt.tight_layout()
    plt.savefig(FIG_DIR / "fig_hash_top1_accuracy.png", dpi=300)
    plt.close()

def main():
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    plot_c2pa()
    plot_hash()
    print(f"Figures saved to: {FIG_DIR}")

if __name__ == "__main__":
    main()
