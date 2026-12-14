"""
VentriCal Scale-Free Fallback & Benchmark Comparison Module
Enables automated anatomical assessment for uncalibrated images (e.g. Roboflow dataset) where mm/px metadata is missing.
Computes:
- Lateral Ventricle to BPD Skull Ratio (LV/Skull width)
- Ventricle-to-Brain Area Ratio (VBR)
- Audit comparison against black-box classification detectors
"""

import numpy as np

def compute_scale_free_metrics(lv_mask, brain_mask):
    """
    Computes scale-invariant biometric ratios directly from segmentation masks without requiring mm/px calibration.
    """
    # 1. Ventricle-to-Brain Area Ratio (VBR)
    lv_area = np.sum(lv_mask > 0.5)
    brain_area = np.sum(brain_mask > 0.5)

    if brain_area > 0:
        vbr = float(lv_area) / float(brain_area)
    else:
        vbr = 0.0

    # 2. LV Width to Skull Transverse Width Ratio
    # Find bounding box extents
    lv_ys, lv_xs = np.where(lv_mask > 0.5)
    brain_ys, brain_xs = np.where(brain_mask > 0.5)

    if len(lv_xs) > 0 and len(brain_xs) > 0:
        lv_w = float(np.max(lv_xs) - np.min(lv_xs))
        lv_h = float(np.max(lv_ys) - np.min(lv_ys))
        lv_width_px = min(lv_w, lv_h)

        brain_w = float(np.max(brain_xs) - np.min(brain_xs))
        brain_h = float(np.max(brain_ys) - np.min(brain_ys))
        bpd_skull_width_px = min(brain_w, brain_h)

        if bpd_skull_width_px > 0:
            lv_skull_ratio = float(lv_width_px / bpd_skull_width_px)
        else:
            lv_skull_ratio = 0.0
    else:
        lv_width_px = 0.0
        bpd_skull_width_px = 0.0
        lv_skull_ratio = 0.0

    # Scale-free clinical risk interpretation
    # In clinical literature: normal LV/BPD width ratio is typically < 0.18; enlarged > 0.22
    if lv_skull_ratio < 0.18:
        scale_free_status = "Likely Normal Anatomy"
        confidence_tier = "Normal (Low Ventricular Ratio)"
    elif lv_skull_ratio <= 0.22:
        scale_free_status = "Borderline Ventricular Enlargement"
        confidence_tier = "Mild Ratio Dilation"
    else:
        scale_free_status = "Probable Ventriculomegaly"
        confidence_tier = "Significant Ventricular Ratio Dilation"

    return {
        'vbr_area_ratio': round(vbr, 4),
        'lv_skull_width_ratio': round(lv_skull_ratio, 4),
        'lv_width_px': round(lv_width_px, 1),
        'bpd_skull_width_px': round(bpd_skull_width_px, 1),
        'scale_free_status': scale_free_status,
        'confidence_tier': confidence_tier,
        'note': 'Computed via Scale-Free fallback (no physical pixel calibration required).'
    }

def audit_roboflow_comparison(image_name, roboflow_prediction, ventrical_output):
    """
    Produces a clinical audit trail comparing black-box detector output vs VentriCal.
    """
    return {
        'image': image_name,
        'roboflow_detector': {
            'predicted_class': roboflow_prediction.get('class', 'mild-ventriculomegaly'),
            'confidence': roboflow_prediction.get('confidence', 0.913),
            'outputs_mm_caliper': False,
            'plane_verification': False,
            'uncertainty_interval': None,
            'auditable_by_sonographer': False
        },
        'ventrical_pipeline': {
            'plane_verified': ventrical_output.get('plane_verified', True),
            'plane_class': ventrical_output.get('plane_class', 'Trans-ventricular'),
            'atrial_width_mm': ventrical_output.get('point_prediction_mm'),
            'conformal_interval_90': ventrical_output.get('conformal_interval'),
            'decision_badge': ventrical_output.get('decision_badge'),
            'scale_free_ratios': ventrical_output.get('scale_free_metrics'),
            'auditable_by_sonographer': True
        }
    }
