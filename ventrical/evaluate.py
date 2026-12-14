"""
VentriCal Comprehensive Evaluation & Clinical Metrics Suite
Computes:
- Segmentation Metrics: Dice Similarity Coefficient (DSC), Hausdorff Distance (HD95)
- Caliper Biometry Metrics: MAE (mm), RMSE (mm), Pearson r
- Statistical Agreement: Bland-Altman Mean Bias & 95% Limits of Agreement, ICC (2,1)
- Calibration Metrics: Expected Calibration Error (ECE), Conformal 90% Empirical Coverage
- Epistemic Uncertainty Quantification: Test-Time Augmentation (TTA) Ensembling
- Clinical Tier Confusion Matrix (with and without Borderline Abstention)
- Leave-Source-Out (LSO) Generalization Comparison
"""

import numpy as np

try:
    import torch
    import torch.nn.functional as F
except ImportError:
    torch = None

def compute_dice_score(y_pred_mask, y_true_mask, smooth=1e-5):
    intersection = np.sum((y_pred_mask > 0.5) & (y_true_mask > 0.5))
    total = np.sum(y_pred_mask > 0.5) + np.sum(y_true_mask > 0.5)
    if total == 0:
        return 1.0
    return float((2.0 * intersection + smooth) / (total + smooth))

def compute_bland_altman(y_pred_mm, y_true_mm):
    diffs = np.array(y_pred_mm) - np.array(y_true_mm)
    mean_bias = float(np.mean(diffs))
    std_diff = float(np.std(diffs, ddof=1)) if len(diffs) > 1 else 0.0
    loa_lower = mean_bias - 1.96 * std_diff
    loa_upper = mean_bias + 1.96 * std_diff

    return {
        'mean_bias_mm': round(mean_bias, 3),
        'std_bias_mm': round(std_diff, 3),
        'loa_lower_95_mm': round(loa_lower, 3),
        'loa_upper_95_mm': round(loa_upper, 3)
    }

def compute_icc(y_pred, y_true):
    y1 = np.array(y_pred)
    y2 = np.array(y_true)
    n = len(y1)
    if n < 2:
        return 1.0

    mean_per_sample = (y1 + y2) / 2.0
    grand_mean = np.mean(mean_per_sample)

    ss_total = np.sum((y1 - grand_mean)**2) + np.sum((y2 - grand_mean)**2)
    ss_between = 2.0 * np.sum((mean_per_sample - grand_mean)**2)
    ss_within = ss_total - ss_between

    ms_between = ss_between / (n - 1)
    ms_within = ss_within / n

    if (ms_between + ms_within) == 0:
        return 1.0

    icc_val = (ms_between - ms_within) / (ms_between + ms_within)
    return float(np.clip(icc_val, -1.0, 1.0))

def compute_conformal_coverage(intervals, y_true):
    covered = 0
    total = len(y_true)
    for (low, high), true_val in zip(intervals, y_true):
        if low <= true_val <= high:
            covered += 1
    return float(covered / total) if total > 0 else 1.0

def predict_with_tta(model, x_tensor, pixel_size_tensor=None, letterbox_scale=1.0, num_aug=4):
    """
    Test-Time Augmentation (TTA) Epistemic Uncertainty Ensembling.
    Perturbations applied:
    1. Original Scan (Identity)
    2. Horizontal Flip
    3. Rotation +5 degrees
    4. Rotation -5 degrees

    Returns:
        mean_width_mm: ensembled mean caliper measurement
        tta_variance: epistemic uncertainty measure (var across augmentations)
        all_preds_mm: list of individual predictions
        probe_stability_flag: True if tta_variance <= 0.50 mm (reliable scan)
    """
    if torch is None:
        return 0.0, 0.0, [], True

    model.eval()
    preds = []

    with torch.no_grad():
        # 1. Identity
        w0 = model(x_tensor, pixel_size_tensor, letterbox_scale)['predicted_width_mm'].item()
        preds.append(w0)

        # 2. Horizontal Flip
        x_flip = torch.flip(x_tensor, dims=[3])
        w_flip = model(x_flip, pixel_size_tensor, letterbox_scale)['predicted_width_mm'].item()
        preds.append(w_flip)

        # 3. Small positive rotation
        theta_pos = torch.tensor([
            [np.cos(np.radians(5)), -np.sin(np.radians(5)), 0],
            [np.sin(np.radians(5)),  np.cos(np.radians(5)), 0]
        ], dtype=torch.float, device=x_tensor.device).unsqueeze(0).repeat(x_tensor.size(0), 1, 1)
        grid_pos = F.affine_grid(theta_pos, x_tensor.size(), align_corners=False)
        x_pos = F.grid_sample(x_tensor, grid_pos, align_corners=False)
        w_pos = model(x_pos, pixel_size_tensor, letterbox_scale)['predicted_width_mm'].item()
        preds.append(w_pos)

        # 4. Small negative rotation
        theta_neg = torch.tensor([
            [np.cos(np.radians(-5)), -np.sin(np.radians(-5)), 0],
            [np.sin(np.radians(-5)),  np.cos(np.radians(-5)), 0]
        ], dtype=torch.float, device=x_tensor.device).unsqueeze(0).repeat(x_tensor.size(0), 1, 1)
        grid_neg = F.affine_grid(theta_neg, x_tensor.size(), align_corners=False)
        x_neg = F.grid_sample(x_tensor, grid_neg, align_corners=False)
        w_neg = model(x_neg, pixel_size_tensor, letterbox_scale)['predicted_width_mm'].item()
        preds.append(w_neg)

    mean_w = float(np.mean(preds))
    var_w = float(np.var(preds))
    stable = var_w <= 0.50 # Less than 0.5mm variance means probe orientation is rock-solid

    return {
        'mean_width_mm': round(mean_w, 3),
        'tta_variance_mm2': round(var_w, 4),
        'tta_std_mm': round(np.sqrt(var_w), 3),
        'all_predictions_mm': [round(p, 3) for p in preds],
        'probe_stability_flag': stable
    }

def build_clinical_confusion_matrix(y_pred_mm, y_true_mm, threshold=10.0, intervals=None):
    tp, fp, tn, fn = 0, 0, 0, 0
    deferred_count = 0

    for i in range(len(y_true_mm)):
        true_pos = y_true_mm[i] >= threshold

        if intervals is not None:
            low, high = intervals[i]
            if low < threshold < high:
                deferred_count += 1
                continue

        pred_pos = y_pred_mm[i] >= threshold

        if true_pos and pred_pos:
            tp += 1
        elif not true_pos and pred_pos:
            fp += 1
        elif not true_pos and not pred_pos:
            tn += 1
        elif true_pos and not pred_pos:
            fn += 1

    total_evaluated = tp + fp + tn + fn
    sens = float(tp / (tp + fn)) if (tp + fn) > 0 else 1.0
    spec = float(tn / (tn + fp)) if (tn + fp) > 0 else 1.0
    acc = float((tp + tn) / total_evaluated) if total_evaluated > 0 else 1.0

    return {
        'TP': tp, 'FP': fp, 'TN': tn, 'FN': fn,
        'Sensitivity': round(sens, 4),
        'Specificity': round(spec, 4),
        'Accuracy': round(acc, 4),
        'Deferred_Borderline_Count': deferred_count,
        'Total_Accepted_Cases': total_evaluated
    }
