import csv
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ASSETS_CSV = ROOT / "metadata" / "assets.csv"
TRANSFORM_RESULTS_CSV = ROOT / "results" / "transform_results.csv"
SIGNED_DIR = ROOT / "data" / "signed"
LOG_DIR = ROOT / "results" / "c2pa_logs"
OUT_CSV = ROOT / "results" / "c2pa_results.csv"

def run_info(path: Path):
    cmd = ["c2patool", str(path), "--info"]
    return subprocess.run(cmd, text=True, capture_output=True, shell=False)

def classify(stdout: str, stderr: str, returncode: int):
    text = (stdout + "\n" + stderr).lower()

    if "no c2pa" in text or "no manifest" in text or "could not find" in text:
        return 0, 0, "S2", "no_manifest"

    if "validated" in text and returncode == 0:
        return 1, 1, "S0", "validated"

    if "validation" in text or "assertion" in text or "hash" in text or "signature" in text:
        return 1, 0, "S1", "validation_failed_or_warning"

    if returncode != 0:
        return 0, 0, "S3", "tool_error_or_unsupported"

    return 0, 0, "S3", "unknown"

def validate_one(asset_id: str, asset_type: str, transform_code: str, path: Path):
    result = run_info(path)
    manifest_present, validation_success, status, error_type = classify(result.stdout, result.stderr, result.returncode)

    safe_name = f"{asset_id}_{transform_code}".replace("/", "_")
    (LOG_DIR / f"{safe_name}_info.txt").write_text(
        f"FILE: {path}\nRETURN_CODE: {result.returncode}\n\nSTDOUT:\n{result.stdout}\n\nSTDERR:\n{result.stderr}\n",
        encoding="utf-8"
    )

    return {
        "variant_id": f"{asset_id}_{transform_code.upper()}",
        "asset_id": asset_id,
        "asset_type": asset_type,
        "transform_code": transform_code,
        "file_path": str(path.relative_to(ROOT)).replace("\\", "/"),
        "manifest_present": manifest_present,
        "validation_success": validation_success,
        "c2pa_status": status,
        "error_type": error_type,
        "c2pa_tool_exit_code": result.returncode,
    }

def main():
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    rows_out = []

    with ASSETS_CSV.open("r", encoding="utf-8-sig", newline="") as f:
        assets = list(csv.DictReader(f))

    # Validate signed originals
    for row in assets:
        signed_path = SIGNED_DIR / row["asset_type"] / row["file_name"]
        if signed_path.exists():
            rows_out.append(validate_one(row["asset_id"], row["asset_type"], "original_signed", signed_path))
        else:
            rows_out.append({
                "variant_id": f"{row['asset_id']}_ORIGINAL_SIGNED",
                "asset_id": row["asset_id"],
                "asset_type": row["asset_type"],
                "transform_code": "original_signed",
                "file_path": str(signed_path.relative_to(ROOT)).replace("\\", "/"),
                "manifest_present": 0,
                "validation_success": 0,
                "c2pa_status": "S3",
                "error_type": "missing_signed_file",
                "c2pa_tool_exit_code": -1,
            })

    # Validate transformed files
    if TRANSFORM_RESULTS_CSV.exists():
        with TRANSFORM_RESULTS_CSV.open("r", encoding="utf-8-sig", newline="") as f:
            transforms = list(csv.DictReader(f))

        for row in transforms:
            path = ROOT / row["output_file"]
            if path.exists():
                rows_out.append(validate_one(row["asset_id"], row["asset_type"], row["transform_code"], path))
            else:
                rows_out.append({
                    "variant_id": row["variant_id"],
                    "asset_id": row["asset_id"],
                    "asset_type": row["asset_type"],
                    "transform_code": row["transform_code"],
                    "file_path": row["output_file"],
                    "manifest_present": 0,
                    "validation_success": 0,
                    "c2pa_status": "S3",
                    "error_type": "missing_transformed_file",
                    "c2pa_tool_exit_code": -1,
                })
    else:
        print(f"[WARNING] transform_results.csv not found: {TRANSFORM_RESULTS_CSV}")

    with OUT_CSV.open("w", encoding="utf-8-sig", newline="") as f:
        fieldnames = [
            "variant_id", "asset_id", "asset_type", "transform_code", "file_path",
            "manifest_present", "validation_success", "c2pa_status", "error_type", "c2pa_tool_exit_code"
        ]
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows_out)

    print(f"Done. validated={len(rows_out)}")
    print(f"Saved: {OUT_CSV}")

if __name__ == "__main__":
    main()
