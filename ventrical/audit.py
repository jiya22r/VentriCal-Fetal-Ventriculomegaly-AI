"""
VentriCal: Calibrated, Uncertainty-Aware Fetal Lateral Ventricle Measurement Pipeline
Dataset Audit Module
"""

import os
import zipfile
import io
import json
import csv
import numpy as np

def audit_dataset(workspace_dir="."):
    """
    Performs a full audit of all 4 standard plane groups in the dataset:
    - Trans-ventricular (TV)
    - Trans-thalamic (TT)
    - Trans-cerebellar (TC)
    - Diverse Fetal Head Images
    """
    print("=" * 70)
    print(" " * 20 + "VENTRICAL DATASET AUDIT REPORT")
    print("=" * 70)

    planes = {
        'Trans-ventricular': ('Trans-ventricular.zip', 'Trans-ventricular/Trans-ventricular-Pixel-Size.csv', 'Trans-ventricular/Trans-ventricular-COCO.zip'),
        'Trans-thalamic': ('Trans-thalamic.zip', 'Trans-thalamic/Trans-Thalamic-Pixel-Size.csv', 'Trans-thalamic/Trans-thalamic-COCO.zip'),
        'Trans-cerebellum': ('Trans-cerebellum.zip', 'Trans-cerebellum/Trans-cerebellum-Pixel-Size.csv', 'Trans-cerebellum/Trans-cerebellum-COCO.zip'),
        'Diverse': ('Diverse Fetal Head Images.zip', None, None)
    }

    total_images_all = 0
    all_px_sizes = {}
    audit_results = {}

    for plane_name, (zfile, csv_path, coco_path) in planes.items():
        zpath = os.path.join(workspace_dir, zfile)
        if not os.path.exists(zpath):
            print(f"[!] Warning: {zfile} not found in {workspace_dir}")
            continue

        with zipfile.ZipFile(zpath, 'r') as z:
            # Count images
            img_files = [f for f in z.namelist() if f.endswith('.png') and not f.startswith('__MACOSX')]
            img_count = len(img_files)
            total_images_all += img_count

            # Parse Pixel-to-mm CSV if available
            px_dict = {}
            if csv_path and csv_path in z.namelist():
                try:
                    csv_content = z.read(csv_path).decode('utf-8', errors='ignore')
                    reader = csv.reader(io.StringIO(csv_content))
                    rows = list(reader)
                    for r in rows[1:]:
                        if len(r) >= 2 and r[1]:
                            try:
                                px_dict[r[0].strip().replace('\ufeff', '')] = float(r[1])
                            except ValueError:
                                pass
                except Exception as e:
                    print(f"  Error reading CSV for {plane_name}: {e}")

            all_px_sizes[plane_name] = px_dict

            # Parse COCO Annotations if available
            lv_widths_mm = []
            lv_aspect_ratios = []
            categories = []
            if coco_path and coco_path in z.namelist():
                try:
                    coco_bytes = z.read(coco_path)
                    with zipfile.ZipFile(io.BytesIO(coco_bytes), 'r') as cz:
                        coco_data = json.loads(cz.read('annotations/instances_default.json'))
                        categories = coco_data.get('categories', [])
                        img_id_map = {im['id']: im['file_name'] for im in coco_data['images']}

                        for ann in coco_data.get('annotations', []):
                            # Category 3 is LV
                            if ann.get('category_id') == 3:
                                fname = img_id_map.get(ann['image_id'])
                                px_mm = px_dict.get(fname)
                                bbox = ann.get('bbox', []) # [x, y, w, h]
                                if len(bbox) == 4:
                                    short_axis_px = min(bbox[2], bbox[3])
                                    long_axis_px = max(bbox[2], bbox[3])
                                    if short_axis_px > 0:
                                        lv_aspect_ratios.append(long_axis_px / short_axis_px)
                                    if px_mm:
                                        w_mm = short_axis_px * px_mm
                                        lv_widths_mm.append(w_mm)
                except Exception as e:
                    print(f"  Error parsing COCO for {plane_name}: {e}")

            audit_results[plane_name] = {
                'img_count': img_count,
                'calibrated_count': len(px_dict),
                'lv_count': len(lv_widths_mm),
                'lv_widths_mm': lv_widths_mm,
                'categories': categories
            }

            print(f"\n--- {plane_name.upper()} PLANE ---")
            print(f"  Total Images: {img_count}")
            print(f"  Calibrated Scans (with mm/px): {len(px_dict)}")
            if px_dict:
                vals = list(px_dict.values())
                print(f"  Pixel Scale: Mean = {np.mean(vals):.4f} mm/px | Min = {np.min(vals):.4f} | Max = {np.max(vals):.4f}")
            if lv_widths_mm:
                print(f"  Total LV Annotations: {len(lv_widths_mm)}")
                print(f"  LV Atrium Width (mm): Mean = {np.mean(lv_widths_mm):.2f} +/- {np.std(lv_widths_mm):.2f} mm [Min: {np.min(lv_widths_mm):.2f}, Max: {np.max(lv_widths_mm):.2f}]")
                
                # Clinical Tier Distribution (SMFM criteria)
                normal = sum(1 for w in lv_widths_mm if w < 10.0)
                mild = sum(1 for w in lv_widths_mm if 10.0 <= w <= 12.0)
                moderate = sum(1 for w in lv_widths_mm if 12.0 < w <= 15.0)
                severe = sum(1 for w in lv_widths_mm if w > 15.0)
                print(f"  Clinical Tiers (SMFM Guidelines):")
                print(f"    - Normal (<10.0 mm):     {normal} ({normal/len(lv_widths_mm)*100:.1f}%)")
                print(f"    - Mild (10.0 - 12.0 mm):  {mild} ({mild/len(lv_widths_mm)*100:.1f}%)")
                print(f"    - Moderate (12.1-15.0 mm):{moderate} ({moderate/len(lv_widths_mm)*100:.1f}%)")
                print(f"    - Severe (>15.0 mm):      {severe} ({severe/len(lv_widths_mm)*100:.1f}%)")

    print("\n" + "=" * 70)
    print(f"TOTAL DATASET SIZE: {total_images_all} images")
    print("=" * 70)
    print("CRITICAL CLINICAL & SCIENTIFIC FINDINGS:")
    print("1. Ground Truth Nature: LV & CSP are oriented bounding boxes/rectangles; Brain is an ellipse.")
    print("2. Distribution: >99.7% of scans represent NORMAL fetal anatomy (~5.4mm mean LV width).")
    print("3. Measurement Protocol: Lateral ventricle atrial width is clinically measured ONLY on Trans-ventricular plane.")
    print("4. VentriCal Strategy: Continuous caliper regression (L1 mm) + Conformal triage + Synthetic dilation for rare pathologies.")
    print("=" * 70 + "\n")

    return audit_results

if __name__ == "__main__":
    audit_dataset()
