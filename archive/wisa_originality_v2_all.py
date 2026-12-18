# -*- coding: utf-8 -*-
"""
WISA Originality Verification v2
게임 이미지 리소스 원본성 판별 실험 파이프라인

기능:
1) signed original에서 Control Group 생성
2) c2patool 상세 로그 수집 및 S0/S1/S2/S3 상태 분류
3) aHash/dHash/pHash/wHash 기반 Top-1, Top-3, Margin 계산
4) 논문용 CSV/그래프 생성

실행:
python wisa_originality_v2_all.py --root "C:\...\wisa_c2pa_starter" --c2patool "C:\c2patool\c2patool.exe"
"""

from pathlib import Path
import argparse
import shutil
import subprocess
import re
import sys

import pandas as pd
from PIL import Image
import imagehash
import matplotlib.pyplot as plt

IMG_EXTS = {'.png', '.jpg', '.jpeg', '.webp', '.bmp', '.tif', '.tiff'}

def iter_images(root: Path):
    if not root.exists():
        return
    for p in root.rglob('*'):
        if p.is_file() and p.suffix.lower() in IMG_EXTS:
            yield p

def safe_id(s: str) -> str:
    return re.sub(r'[^A-Za-z0-9가-힣_.-]+', '_', str(s)).strip('_')

def normalize_stem(stem: str) -> str:
    return stem.lower().replace('-', '_').replace(' ', '_')

def infer_true_asset(query_path: Path, reference_stems):
    q = normalize_stem(query_path.stem)
    candidates = []
    for ref in reference_stems:
        r = normalize_stem(ref)
        if q == r or q.startswith(r + '_') or q.startswith(r + '-') or q.startswith(r):
            candidates.append(ref)
    if not candidates:
        return None
    return sorted(candidates, key=len, reverse=True)[0]

def infer_transform(query_path: Path, true_asset, group: str):
    if not true_asset:
        return group
    stem = normalize_stem(query_path.stem)
    ref = normalize_stem(true_asset)
    t = stem[len(ref):].strip('_- ')
    return t if t else group

def open_rgb(path: Path):
    img = Image.open(path)
    if img.mode not in ('RGB', 'RGBA', 'L'):
        img = img.convert('RGB')
    return img

def create_controls(signed_dir: Path, controls_dir: Path, overwrite=False):
    """
    Control Group:
    - byte_copy: 파일 바이트 단순 복사
    - pillow_resave_png: Pillow로 열고 아무 변형 없이 PNG 재저장
    - metadata_strip_png: 메타데이터 없이 PNG 재저장
    - jpeg_q95: JPEG Q95 재저장
    - webp_q90: WebP Q90 재저장
    """
    rows = []
    controls_dir.mkdir(parents=True, exist_ok=True)
    for src in iter_images(signed_dir):
        asset_type = src.parent.name.lower()
        stem = src.stem

        def out(group, suffix):
            return controls_dir / asset_type / group / f"{stem}_{group}{suffix}"

        dst = out('byte_copy', src.suffix.lower())
        if overwrite or not dst.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
        rows.append({'control': 'byte_copy', 'src': str(src), 'dst': str(dst)})

        dst = out('pillow_resave_png', '.png')
        if overwrite or not dst.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            img = open_rgb(src)
            img.save(dst, format='PNG')
        rows.append({'control': 'pillow_resave_png', 'src': str(src), 'dst': str(dst)})

        dst = out('metadata_strip_png', '.png')
        if overwrite or not dst.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            img = open_rgb(src)
            data = list(img.getdata())
            clean = Image.new(img.mode, img.size)
            clean.putdata(data)
            clean.save(dst, format='PNG')
        rows.append({'control': 'metadata_strip_png', 'src': str(src), 'dst': str(dst)})

        dst = out('jpeg_q95', '.jpg')
        if overwrite or not dst.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            img = open_rgb(src).convert('RGB')
            img.save(dst, format='JPEG', quality=95)
        rows.append({'control': 'jpeg_q95', 'src': str(src), 'dst': str(dst)})

        dst = out('webp_q90', '.webp')
        if overwrite or not dst.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            img = open_rgb(src).convert('RGB')
            img.save(dst, format='WEBP', quality=90)
        rows.append({'control': 'webp_q90', 'src': str(src), 'dst': str(dst)})

    return pd.DataFrame(rows)

NO_MANIFEST_PATTERNS = [
    r'no\s+claim\s+found', r'no\s+manifest', r'no\s+c2pa', r'not\s+c2pa',
    r'could\s+not\s+find\s+(a\s+)?manifest', r'manifest\s+not\s+found',
    r'claim\s+not\s+found'
]
MANIFEST_HINTS = [r'\bmanifest\b', r'\bclaim\b', r'\bassertion\b', r'\bsignature\b', r'c2pa', r'content\s+credentials']
SUCCESS_PATTERNS = [
    r'validation\s+succeeded', r'validation\s+success',
    r'validation_status["\']?\s*[:=]\s*["\']?valid',
    r'\bstatus["\']?\s*[:=]\s*["\']?valid',
    r'signature\s+valid', r'claim\s+valid'
]
VALIDATION_ERROR_PATTERNS = [
    r'validation\s+failed', r'\binvalid\b', r'hash\s+mismatch',
    r'signature\s+invalid', r'claim\s+invalid', r'assertion\s+invalid',
    r'content\s+binding\s+.*(fail|invalid|mismatch)',
    r'ingredient\s+.*(fail|invalid|mismatch)'
]
TRUST_WARNING_PATTERNS = [r'trust\s+warning', r'untrusted', r'certificate', r'cert\s', r'could\s+not\s+verify\s+trust']

def has_any(patterns, text):
    return any(re.search(p, text, flags=re.I | re.S) for p in patterns)

def classify_c2pa(stdout, stderr, returncode):
    text = f"{stdout}\n{stderr}".lower()
    no_manifest = has_any(NO_MANIFEST_PATTERNS, text)
    manifest_hint = has_any(MANIFEST_HINTS, text)
    manifest_present = bool(manifest_hint and not no_manifest)
    validation_error = has_any(VALIDATION_ERROR_PATTERNS, text)
    trust_warning = has_any(TRUST_WARNING_PATTERNS, text)
    success_hint = has_any(SUCCESS_PATTERNS, text)

    if no_manifest:
        return dict(manifest_present=0, validation_success=0, c2pa_status='S2',
                    error_type='no_manifest', trust_warning_detected=int(trust_warning),
                    validation_error_detected=int(validation_error), success_hint_detected=int(success_hint))
    if returncode != 0 and not manifest_present:
        return dict(manifest_present=0, validation_success=0, c2pa_status='S3',
                    error_type='tool_error', trust_warning_detected=int(trust_warning),
                    validation_error_detected=int(validation_error), success_hint_detected=int(success_hint))
    if manifest_present and success_hint and not validation_error:
        return dict(manifest_present=1, validation_success=1, c2pa_status='S0',
                    error_type='', trust_warning_detected=int(trust_warning),
                    validation_error_detected=0, success_hint_detected=1)
    if manifest_present:
        if trust_warning and not validation_error:
            et = 'trust_warning_or_unverified'
        elif validation_error:
            et = 'validation_failed_or_warning'
        else:
            et = 'manifest_present_validation_unknown'
        return dict(manifest_present=1, validation_success=0, c2pa_status='S1',
                    error_type=et, trust_warning_detected=int(trust_warning),
                    validation_error_detected=int(validation_error), success_hint_detected=int(success_hint))

    return dict(manifest_present=0, validation_success=0,
                c2pa_status='S2' if returncode == 0 else 'S3',
                error_type='no_manifest_or_parser_unknown' if returncode == 0 else 'tool_error',
                trust_warning_detected=int(trust_warning),
                validation_error_detected=int(validation_error),
                success_hint_detected=int(success_hint))

def run_c2patool(c2patool, image_path: Path, timeout=60):
    cmd = [str(c2patool), str(image_path)]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                           encoding='utf-8', errors='replace')
        return p.returncode, p.stdout or '', p.stderr or '', ' '.join(cmd)
    except FileNotFoundError as e:
        return 127, '', str(e), ' '.join(cmd)
    except subprocess.TimeoutExpired as e:
        return 124, e.stdout or '', e.stderr or 'timeout', ' '.join(cmd)

def find_c2patool(user_value):
    if user_value:
        return user_value
    found = shutil.which('c2patool')
    if found:
        return found
    default = Path(r'C:\c2patool\c2patool.exe')
    if default.exists():
        return str(default)
    return 'c2patool'

def collect_c2pa_targets(root: Path):
    groups = [
        ('signed_original', root / 'data' / 'signed'),
        ('control', root / 'data' / 'controls'),
        ('transformed', root / 'data' / 'transformed'),
        ('platform', root / 'data' / 'platform_downloaded')
    ]
    for group, d in groups:
        if d.exists():
            for p in iter_images(d):
                yield group, p

def validate_all(root: Path, c2patool, out_dir: Path):
    logs_dir = out_dir / 'c2pa_logs'
    logs_dir.mkdir(parents=True, exist_ok=True)
    signed_dir = root / 'data' / 'signed'
    ref_stems = [p.stem for p in iter_images(signed_dir)] if signed_dir.exists() else []
    rows = []

    for group, p in collect_c2pa_targets(root):
        true_asset = infer_true_asset(p, ref_stems)
        transform = 'signed_original' if group == 'signed_original' else infer_transform(p, true_asset, group)
        asset_type = p.parent.name.lower()

        try:
            if group == 'control':
                rel = p.relative_to(root / 'data' / 'controls')
                asset_type = rel.parts[0].lower()
                transform = rel.parts[1].lower()
            elif group == 'transformed':
                rel = p.relative_to(root / 'data' / 'transformed')
                asset_type = rel.parts[0].lower()
            elif group == 'platform':
                rel = p.relative_to(root / 'data' / 'platform_downloaded')
                transform = rel.parts[0].lower()
        except Exception:
            pass

        variant_id = safe_id(p.stem)
        code, stdout, stderr, command = run_c2patool(c2patool, p)
        cls = classify_c2pa(stdout, stderr, code)

        log_name = safe_id(f"{group}_{asset_type}_{variant_id}") + '.txt'
        log_path = logs_dir / log_name
        log_path.write_text(f"COMMAND: {command}\n\nRETURN_CODE: {code}\n\nSTDOUT:\n{stdout}\n\nSTDERR:\n{stderr}\n",
                            encoding='utf-8', errors='replace')

        rows.append({
            'group': group, 'variant_id': variant_id, 'true_asset': true_asset or '',
            'asset_type': asset_type, 'transform': transform, 'file_path': str(p),
            'exit_code': code, 'log_file': str(log_path), **cls
        })

    df = pd.DataFrame(rows)
    df.to_csv(out_dir / 'c2pa_results_v2.csv', index=False, encoding='utf-8-sig')
    if not df.empty:
        df.groupby(['group', 'c2pa_status'], dropna=False).size().reset_index(name='count') \
          .to_csv(out_dir / 'c2pa_summary_by_group.csv', index=False, encoding='utf-8-sig')

        summary = df.groupby(['group', 'transform']).agg(
            n=('variant_id','count'),
            manifest_presence_rate=('manifest_present','mean'),
            validation_success_rate=('validation_success','mean'),
            trust_warning_rate=('trust_warning_detected','mean'),
            validation_error_rate=('validation_error_detected','mean')
        ).reset_index()
        for col in ['manifest_presence_rate', 'validation_success_rate', 'trust_warning_rate', 'validation_error_rate']:
            summary[col] *= 100
        summary.to_csv(out_dir / 'c2pa_summary_by_transform.csv', index=False, encoding='utf-8-sig')
    return df

HASH_METHODS = {
    'ahash': imagehash.average_hash,
    'dhash': imagehash.dhash,
    'phash': imagehash.phash,
    'whash': imagehash.whash,
}

def compute_hashes(path: Path):
    img = open_rgb(path)
    return {name: func(img) for name, func in HASH_METHODS.items()}

def build_reference_db(signed_dir: Path):
    refs = []
    for p in iter_images(signed_dir):
        refs.append({'asset_id': p.stem, 'asset_type': p.parent.name.lower(), 'file_path': str(p), 'hashes': compute_hashes(p)})
    return refs

def collect_hash_queries(root: Path):
    for group, d in [('control', root/'data'/'controls'), ('transformed', root/'data'/'transformed'), ('platform', root/'data'/'platform_downloaded')]:
        if d.exists():
            for p in iter_images(d):
                yield group, p

def evaluate_hashes(root: Path, out_dir: Path):
    signed_dir = root / 'data' / 'signed'
    refs = build_reference_db(signed_dir)
    ref_stems = [r['asset_id'] for r in refs]
    rows = []
    if not refs:
        df = pd.DataFrame()
        df.to_csv(out_dir / 'hash_results_v2.csv', index=False, encoding='utf-8-sig')
        return df

    for group, qpath in collect_hash_queries(root):
        true_asset = infer_true_asset(qpath, ref_stems)
        if not true_asset:
            continue

        transform = infer_transform(qpath, true_asset, group)
        asset_type = ''
        try:
            if group == 'control':
                rel = qpath.relative_to(root / 'data' / 'controls')
                asset_type = rel.parts[0].lower()
                transform = rel.parts[1].lower()
            elif group == 'transformed':
                rel = qpath.relative_to(root / 'data' / 'transformed')
                asset_type = rel.parts[0].lower()
            elif group == 'platform':
                rel = qpath.relative_to(root / 'data' / 'platform_downloaded')
                transform = rel.parts[0].lower()
        except Exception:
            pass
        if not asset_type:
            match = next((r for r in refs if r['asset_id'] == true_asset), None)
            asset_type = match['asset_type'] if match else ''

        try:
            qhashes = compute_hashes(qpath)
        except Exception as e:
            rows.append({'group': group, 'variant_id': safe_id(qpath.stem), 'true_asset': true_asset,
                         'asset_type': asset_type, 'transform': transform, 'hash_method': 'ERROR', 'error': str(e)})
            continue

        for method, qh in qhashes.items():
            dists = [(ref['asset_id'], int(qh - ref['hashes'][method])) for ref in refs]
            dists_sorted = sorted(dists, key=lambda x: x[1])
            top1_asset, top1_distance = dists_sorted[0]
            top2_asset, top2_distance = dists_sorted[1] if len(dists_sorted) > 1 else ('', None)
            top3_assets = [a for a, _ in dists_sorted[:3]]
            margin = '' if top2_distance is None else int(top2_distance - top1_distance)
            rows.append({
                'group': group, 'variant_id': safe_id(qpath.stem), 'true_asset': true_asset,
                'asset_type': asset_type, 'transform': transform, 'hash_method': method,
                'top1_asset': top1_asset, 'top1_distance': int(top1_distance),
                'top2_asset': top2_asset, 'top2_distance': '' if top2_distance is None else int(top2_distance),
                'top3_assets': '|'.join(top3_assets), 'margin': margin,
                'top1_correct': int(top1_asset == true_asset),
                'top3_correct': int(true_asset in top3_assets),
                'query_file': str(qpath)
            })

    df = pd.DataFrame(rows)
    df.to_csv(out_dir / 'hash_results_v2.csv', index=False, encoding='utf-8-sig')
    if not df.empty and 'top1_correct' in df.columns:
        work = df[df['hash_method'] != 'ERROR'].copy()
        work['margin_num'] = pd.to_numeric(work['margin'], errors='coerce')
        summary_tm = work.groupby(['group','transform','hash_method']).agg(
            n=('variant_id','count'),
            top1_accuracy=('top1_correct','mean'),
            top3_accuracy=('top3_correct','mean'),
            avg_top1_distance=('top1_distance','mean'),
            avg_margin=('margin_num','mean')
        ).reset_index()
        summary_tm['top1_accuracy'] *= 100
        summary_tm['top3_accuracy'] *= 100
        summary_tm.to_csv(out_dir / 'hash_summary_by_transform_method.csv', index=False, encoding='utf-8-sig')

        summary_at = work.groupby(['asset_type','hash_method']).agg(
            n=('variant_id','count'),
            top1_accuracy=('top1_correct','mean'),
            top3_accuracy=('top3_correct','mean'),
            avg_top1_distance=('top1_distance','mean'),
            avg_margin=('margin_num','mean')
        ).reset_index()
        summary_at['top1_accuracy'] *= 100
        summary_at['top3_accuracy'] *= 100
        summary_at.to_csv(out_dir / 'hash_summary_by_asset_type_method.csv', index=False, encoding='utf-8-sig')

        work[work['top1_correct'] == 0].sort_values(['transform','hash_method','top1_distance']) \
            .to_csv(out_dir / 'hash_failures_top1.csv', index=False, encoding='utf-8-sig')
    return df

def plot_results(out_dir: Path):
    fig_dir = out_dir / 'figures'
    fig_dir.mkdir(parents=True, exist_ok=True)

    c2pa_summary = out_dir / 'c2pa_summary_by_transform.csv'
    if c2pa_summary.exists():
        df = pd.read_csv(c2pa_summary)
        if not df.empty:
            agg = df.groupby('transform').agg(
                manifest_presence_rate=('manifest_presence_rate','mean'),
                validation_success_rate=('validation_success_rate','mean')
            ).reset_index()
            plt.figure(figsize=(14, 5))
            x = range(len(agg))
            width = 0.35
            plt.bar([i - width/2 for i in x], agg['manifest_presence_rate'], width, label='Manifest presence')
            plt.bar([i + width/2 for i in x], agg['validation_success_rate'], width, label='Validation success')
            plt.xticks(list(x), agg['transform'], rotation=45, ha='right')
            plt.ylabel('Rate (%)')
            plt.title('C2PA Manifest Preservation and Validation by Transform')
            plt.legend()
            plt.tight_layout()
            plt.savefig(fig_dir / 'c2pa_by_transform.png', dpi=200)
            plt.close()

    hash_summary = out_dir / 'hash_summary_by_transform_method.csv'
    if hash_summary.exists():
        df = pd.read_csv(hash_summary)
        if not df.empty:
            pivot = df.pivot_table(index='transform', columns='hash_method', values='top1_accuracy', aggfunc='mean')
            if not pivot.empty:
                pivot = pivot.sort_index()
                plt.figure(figsize=(14, 5))
                for col in pivot.columns:
                    plt.plot(pivot.index, pivot[col], marker='o', label=col)
                plt.xticks(rotation=45, ha='right')
                plt.ylabel('Top-1 Accuracy (%)')
                plt.title('Top-1 Accuracy by Hash Method')
                plt.legend()
                plt.tight_layout()
                plt.savefig(fig_dir / 'hash_top1_all_methods.png', dpi=200)
                plt.close()

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--root', required=True, help='WISA 프로젝트 루트 폴더')
    parser.add_argument('--c2patool', default=None, help='c2patool.exe 경로')
    parser.add_argument('--out', default='results_v2', help='결과 폴더명')
    parser.add_argument('--overwrite-controls', action='store_true')
    parser.add_argument('--skip-c2pa', action='store_true')
    parser.add_argument('--skip-hash', action='store_true')
    parser.add_argument('--skip-plots', action='store_true')
    args = parser.parse_args()

    root = Path(args.root)
    out_dir = root / args.out
    out_dir.mkdir(parents=True, exist_ok=True)

    signed_dir = root / 'data' / 'signed'
    controls_dir = root / 'data' / 'controls'
    if not signed_dir.exists():
        print('[ERROR] data/signed 폴더가 없습니다:', signed_dir)
        sys.exit(1)

    print('[1/4] Control Group 생성')
    controls_df = create_controls(signed_dir, controls_dir, args.overwrite_controls)
    controls_df.to_csv(out_dir / 'control_group_files.csv', index=False, encoding='utf-8-sig')
    print('  created/prepared:', len(controls_df), 'files')

    if not args.skip_c2pa:
        print('[2/4] C2PA 검증')
        c2pa = find_c2patool(args.c2patool)
        print('  c2patool:', c2pa)
        c2pa_df = validate_all(root, c2pa, out_dir)
        print('  c2pa rows:', len(c2pa_df))
    else:
        print('[2/4] C2PA 검증 생략')

    if not args.skip_hash:
        print('[3/4] 해시 재식별 평가')
        hash_df = evaluate_hashes(root, out_dir)
        print('  hash rows:', len(hash_df))
    else:
        print('[3/4] 해시 평가 생략')

    if not args.skip_plots:
        print('[4/4] 그래프 생성')
        plot_results(out_dir)
    else:
        print('[4/4] 그래프 생성 생략')

    print('\nDONE')
    print('결과 폴더:', out_dir)
    print('- c2pa_results_v2.csv')
    print('- c2pa_summary_by_transform.csv')
    print('- hash_results_v2.csv')
    print('- hash_summary_by_transform_method.csv')
    print('- hash_failures_top1.csv')
    print('- figures/')

if __name__ == '__main__':
    main()
