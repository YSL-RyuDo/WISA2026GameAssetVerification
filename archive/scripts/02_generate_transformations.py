import csv
from pathlib import Path
from PIL import Image, ImageEnhance, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
ASSETS_CSV = ROOT / "metadata" / "assets.csv"
SIGNED_DIR = ROOT / "data" / "signed"
TRANSFORMED_DIR = ROOT / "data" / "transformed"
RESULTS_CSV = ROOT / "results" / "transform_results.csv"

def ensure_rgb(img):
    if img.mode in ("RGBA", "LA"):
        bg = Image.new("RGB", img.size, (255, 255, 255))
        bg.paste(img, mask=img.split()[-1])
        return bg
    return img.convert("RGB")

def center_crop(img, crop_ratio):
    w, h = img.size
    dx = int(w * crop_ratio / 2)
    dy = int(h * crop_ratio / 2)
    return img.crop((dx, dy, w - dx, h - dy))

def add_geometric_watermark(img):
    base = img.convert("RGBA")
    overlay = Image.new("RGBA", base.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    w, h = base.size
    # No text watermark. Use transparent diagonal lines to simulate watermarking.
    for x in range(-w, w * 2, max(40, w // 8)):
        draw.line((x, 0, x + h, h), fill=(255, 255, 255, 75), width=max(2, w // 150))
    return Image.alpha_composite(base, overlay).convert("RGBA")

def screenshot_sim(img):
    canvas = Image.new("RGB", (1920, 1080), (24, 24, 24))
    rgb = ensure_rgb(img)
    max_w, max_h = 1400, 850
    scale = min(max_w / rgb.width, max_h / rgb.height)
    new_size = (int(rgb.width * scale), int(rgb.height * scale))
    resized = rgb.resize(new_size, Image.Resampling.LANCZOS)
    x = (1920 - new_size[0]) // 2
    y = (1080 - new_size[1]) // 2
    canvas.paste(resized, (x, y))
    return canvas

def save_png(img, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, "PNG")

def save_jpeg(img, path, quality):
    path.parent.mkdir(parents=True, exist_ok=True)
    ensure_rgb(img).save(path, "JPEG", quality=quality, optimize=True)

def save_webp(img, path, quality=85):
    path.parent.mkdir(parents=True, exist_ok=True)
    ensure_rgb(img).save(path, "WEBP", quality=quality)

def main():
    TRANSFORMED_DIR.mkdir(parents=True, exist_ok=True)

    with ASSETS_CSV.open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))

    result_rows = []

    transforms = [
        ("jpeg_q95", "JPEG compression", "Q95"),
        ("jpeg_q75", "JPEG compression", "Q75"),
        ("jpeg_q50", "JPEG compression", "Q50"),
        ("resize_50", "Resize", "50%"),
        ("resize_25", "Resize", "25%"),
        ("crop_10", "Center crop", "10%"),
        ("crop_20", "Center crop", "20%"),
        ("brightness_120", "Brightness", "+20%"),
        ("saturation_120", "Saturation", "+20%"),
        ("png_to_jpeg", "Format conversion", "PNG to JPEG"),
        ("png_to_webp", "Format conversion", "PNG to WebP"),
        ("metadata_strip", "Metadata stripping", "Pillow re-save"),
        ("watermark", "Watermark overlay", "transparent diagonal lines"),
        ("screenshot", "Screenshot simulation", "1920x1080 canvas"),
    ]

    for row in rows:
        src = SIGNED_DIR / row["asset_type"] / row["file_name"]
        if not src.exists():
            print(f"[MISSING SIGNED] {src}")
            continue

        img = Image.open(src)
        stem = Path(row["file_name"]).stem

        for code, ttype, param in transforms:
            out_dir = TRANSFORMED_DIR / row["asset_type"] / row["asset_id"]
            out_dir.mkdir(parents=True, exist_ok=True)

            if code.startswith("jpeg_q"):
                quality = int(code.split("q")[1])
                out = out_dir / f"{stem}_{code}.jpg"
                save_jpeg(img, out, quality=quality)

            elif code == "resize_50":
                resized = img.resize((max(1, img.width // 2), max(1, img.height // 2)), Image.Resampling.LANCZOS)
                out = out_dir / f"{stem}_{code}.png"
                save_png(resized, out)

            elif code == "resize_25":
                resized = img.resize((max(1, img.width // 4), max(1, img.height // 4)), Image.Resampling.LANCZOS)
                out = out_dir / f"{stem}_{code}.png"
                save_png(resized, out)

            elif code == "crop_10":
                cropped = center_crop(img, 0.10)
                out = out_dir / f"{stem}_{code}.png"
                save_png(cropped, out)

            elif code == "crop_20":
                cropped = center_crop(img, 0.20)
                out = out_dir / f"{stem}_{code}.png"
                save_png(cropped, out)

            elif code == "brightness_120":
                changed = ImageEnhance.Brightness(img.convert("RGB")).enhance(1.2)
                out = out_dir / f"{stem}_{code}.png"
                save_png(changed, out)

            elif code == "saturation_120":
                changed = ImageEnhance.Color(img.convert("RGB")).enhance(1.2)
                out = out_dir / f"{stem}_{code}.png"
                save_png(changed, out)

            elif code == "png_to_jpeg":
                out = out_dir / f"{stem}_{code}.jpg"
                save_jpeg(img, out, quality=90)

            elif code == "png_to_webp":
                out = out_dir / f"{stem}_{code}.webp"
                save_webp(img, out, quality=85)

            elif code == "metadata_strip":
                out = out_dir / f"{stem}_{code}.png"
                save_png(img.copy(), out)

            elif code == "watermark":
                changed = add_geometric_watermark(img)
                out = out_dir / f"{stem}_{code}.png"
                save_png(changed, out)

            elif code == "screenshot":
                changed = screenshot_sim(img)
                out = out_dir / f"{stem}_{code}.png"
                save_png(changed, out)

            with Image.open(out) as out_img:
                width, height = out_img.size
                fmt = out_img.format or out.suffix.replace(".", "").upper()

            variant_id = f"{row['asset_id']}_{code.upper()}"
            result_rows.append({
                "variant_id": variant_id,
                "asset_id": row["asset_id"],
                "asset_type": row["asset_type"],
                "transform_code": code,
                "transform_type": ttype,
                "transform_param": param,
                "output_file": str(out.relative_to(ROOT)).replace("\\", "/"),
                "format": fmt,
                "width": width,
                "height": height,
            })
            print(f"[TRANSFORMED] {variant_id}")

    with RESULTS_CSV.open("w", encoding="utf-8-sig", newline="") as f:
        fieldnames = [
            "variant_id", "asset_id", "asset_type", "transform_code",
            "transform_type", "transform_param", "output_file", "format", "width", "height"
        ]
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(result_rows)

    print(f"\nDone. transformed={len(result_rows)}")
    print(f"Saved: {RESULTS_CSV}")

if __name__ == "__main__":
    main()
