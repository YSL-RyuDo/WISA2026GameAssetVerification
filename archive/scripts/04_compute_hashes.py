import csv
from pathlib import Path
from PIL import Image
import imagehash
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
ASSETS_CSV = ROOT / "metadata" / "assets.csv"
ORIGINAL_DIR = ROOT / "data" / "original"
TRANSFORM_RESULTS_CSV = ROOT / "results" / "transform_results.csv"
OUT_DETAIL = ROOT / "results" / "hash" / "hash_results.csv"
OUT_SUMMARY = ROOT / "results" / "hash" / "hash_summary.csv"

HASH_FUNCS = {
    "ahash": imagehash.average_hash,
    "dhash": imagehash.dhash,
    "phash": imagehash.phash,
    "whash": imagehash.whash,
}

def load_img(path: Path):
    return Image.open(path).convert("RGB")

def compute_all_hashes(path: Path):
    img = load_img(path)
    return {name: func(img) for name, func in HASH_FUNCS.items()}

def main():
    OUT_DETAIL.parent.mkdir(parents=True, exist_ok=True)

    with ASSETS_CSV.open("r", encoding="utf-8-sig", newline="") as f:
        assets = list(csv.DictReader(f))

    # Original hash DB
    db = {}
    for row in assets:
        path = ROOT / row["relative_path"]
        if not path.exists():
            print(f"[MISSING ORIGINAL] {path}")
            continue
        db[row["asset_id"]] = {
            "asset_type": row["asset_type"],
            "file_path": path,
            "hashes": compute_all_hashes(path)
        }
        print(f"[DB] {row['asset_id']}")

    if not TRANSFORM_RESULTS_CSV.exists():
        raise FileNotFoundError(f"Run 02_generate_transformations.py first: {TRANSFORM_RESULTS_CSV}")

    with TRANSFORM_RESULTS_CSV.open("r", encoding="utf-8-sig", newline="") as f:
        transforms = list(csv.DictReader(f))

    results = []

    for row in transforms:
        query_path = ROOT / row["output_file"]
        if not query_path.exists():
            print(f"[MISSING QUERY] {query_path}")
            continue

        q_hashes = compute_all_hashes(query_path)

        for method, qh in q_hashes.items():
            distances = []
            for asset_id, info in db.items():
                dist = qh - info["hashes"][method]
                distances.append((asset_id, dist))

            distances.sort(key=lambda x: x[1])
            top1 = distances[0]
            top2 = distances[1] if len(distances) > 1 else ("", "")
            top3_ids = [x[0] for x in distances[:3]]

            results.append({
                "variant_id": row["variant_id"],
                "true_asset_id": row["asset_id"],
                "asset_type": row["asset_type"],
                "transform_code": row["transform_code"],
                "transform_type": row["transform_type"],
                "method": method,
                "top1_asset_id": top1[0],
                "top1_distance": top1[1],
                "top2_distance": top2[1],
                "margin": top2[1] - top1[1] if top2[1] != "" else "",
                "top1_correct": int(top1[0] == row["asset_id"]),
                "top3_correct": int(row["asset_id"] in top3_ids),
            })

        print(f"[HASHED] {row['variant_id']}")

    detail_df = pd.DataFrame(results)
    detail_df.to_csv(OUT_DETAIL, index=False, encoding="utf-8-sig")

    summary_df = (
        detail_df
        .groupby(["method", "transform_code", "transform_type"], as_index=False)
        .agg(
            avg_top1_distance=("top1_distance", "mean"),
            avg_margin=("margin", "mean"),
            top1_accuracy=("top1_correct", "mean"),
            top3_accuracy=("top3_correct", "mean"),
            n=("variant_id", "count"),
        )
    )
    summary_df["top1_accuracy"] = summary_df["top1_accuracy"] * 100
    summary_df["top3_accuracy"] = summary_df["top3_accuracy"] * 100
    summary_df.to_csv(OUT_SUMMARY, index=False, encoding="utf-8-sig")

    print(f"Saved: {OUT_DETAIL}")
    print(f"Saved: {OUT_SUMMARY}")

if __name__ == "__main__":
    main()
