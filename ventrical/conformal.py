"""
VentriCal Conformal Prediction & Clinical Decision Triage Engine
Features:
- Split Conformal Prediction for calibrated 90% coverage guarantees on atrial width (mm)
- Configurable Clinical Guideline Profiles (SMFM, IJWH, Cureus)
- Borderline Abstention: Safely flags cases where interval straddles clinical decision boundaries
- Referral Risk Cues (CSP visibility & VBR)
"""

import numpy as np

CLINICAL_PROFILES = {
    'SMFM': {
        'name': 'Society for Maternal-Fetal Medicine (SMFM 2020)',
        'thresholds': {'normal_max': 10.0, 'mild_max': 12.0, 'mod_max': 15.0},
        'severe_label': 'Severe Ventriculomegaly (>15 mm)'
    },
    'IJWH': {
        'name': 'International Journal of Women\'s Health (IJWH)',
        'thresholds': {'normal_max': 10.0, 'mild_max': 11.9, 'mod_max': 14.9},
        'severe_label': 'Severe Ventriculomegaly (>=15 mm)'
    },
    'Cureus': {
        'name': 'Cureus Review Profile',
        'thresholds': {'normal_max': 10.0, 'mild_max': 12.0, 'mod_max': 15.9},
        'severe_label': 'Severe Ventriculomegaly (>=16 mm)'
    }
}

class ConformalVentricleCalibrator:
    """
    Split Conformal Prediction for continuous millimeter measurements.
    """
    def __init__(self, target_coverage=0.90):
        self.target_coverage = target_coverage
        self.q_hat = 0.85 # Default calibrated margin in mm before calibration

    def fit_calibration_set(self, y_pred, y_true):
        """
        Calibrates on held-out calibration set.
        q_hat = Quantile_{ (n+1)(1-alpha)/n } ( |y_pred - y_true| )
        """
        residuals = np.abs(np.array(y_pred) - np.array(y_true))
        n = len(residuals)
        if n == 0:
            return self.q_hat

        p = np.clip(np.ceil((n + 1) * self.target_coverage) / n, 0.0, 1.0)
        self.q_hat = float(np.quantile(residuals, p))
        return self.q_hat

    def predict_interval(self, point_prediction_mm):
        """
        Returns (lower_bound, upper_bound) for 90% calibrated coverage.
        """
        low = max(0.0, float(point_prediction_mm) - self.q_hat)
        high = float(point_prediction_mm) + self.q_hat
        return low, high

    def evaluate_triage(self, point_pred_mm, profile_name='SMFM', csp_visible=True, vbr=None):
        """
        Evaluates clinical tier and performs threshold-aware borderline abstention.
        """
        profile = CLINICAL_PROFILES.get(profile_name, CLINICAL_PROFILES['SMFM'])
        t = profile['thresholds']
        low, high = self.predict_interval(point_pred_mm)

        # Decision boundary checks
        critical_thresholds = [t['normal_max'], t['mild_max'], t['mod_max']]
        
        is_borderline = False
        straddled_thresh = None
        for thresh in critical_thresholds:
            if low < thresh < high:
                is_borderline = True
                straddled_thresh = thresh
                break

        # Crisp classification baseline
        if point_pred_mm < t['normal_max']:
            base_tier = "Normal (< 10.0 mm)"
            clinical_risk = "Low"
        elif point_pred_mm <= t['mild_max']:
            base_tier = f"Mild Ventriculomegaly (10.0 - {t['mild_max']} mm)"
            clinical_risk = "Moderate"
        elif point_pred_mm <= t['mod_max']:
            base_tier = f"Moderate Ventriculomegaly ({t['mild_max'] + 0.1:.1f} - {t['mod_max']} mm)"
            clinical_risk = "Elevated"
        else:
            base_tier = profile['severe_label']
            clinical_risk = "High / Critical"

        # Conformal triage recommendation
        if is_borderline:
            recommendation = (
                f"BORDERLINE (Interval [{low:.2f}, {high:.2f}] mm straddles {straddled_thresh:.1f} mm threshold). "
                "Recommendation: Repeat measurement in 2-3 weeks or refer for tertiary fetal neurosonography."
            )
            decision_badge = "BORDERLINE: RE-MEASURE / REFER"
            badge_color = "#f59e0b" # amber
        else:
            recommendation = f"Conformal 90% Confidence Interval: [{low:.2f}, {high:.2f}] mm. Tier: {base_tier}."
            if point_pred_mm < 10.0:
                decision_badge = "NORMAL ANATOMY"
                badge_color = "#10b981" # emerald green
            elif point_pred_mm <= t['mild_max']:
                decision_badge = "MILD VENTRICULOMEGALY"
                badge_color = "#f97316" # orange
            elif point_pred_mm <= t['mod_max']:
                decision_badge = "MODERATE VENTRICULOMEGALY"
                badge_color = "#ef4444" # red
            else:
                decision_badge = "SEVERE VENTRICULOMEGALY"
                badge_color = "#7f1d1d" # dark red

        # Referral Risk Cues
        referral_cues = []
        if not csp_visible:
            referral_cues.append("Non-visualization of Cavum Septi Pellucidi (CSP) - rule out Agenesis of Corpus Callosum / Septo-Optic Dysplasia.")
        if vbr is not None and vbr > 0.35:
            referral_cues.append(f"Elevated Ventricle-to-Brain Ratio ({vbr:.2f}) - higher risk of non-isolated CNS pathology.")

        return {
            'point_prediction_mm': float(point_pred_mm),
            'conformal_interval': (round(low, 2), round(high, 2)),
            'margin_error_mm': round(self.q_hat, 2),
            'base_tier': base_tier,
            'is_borderline': is_borderline,
            'decision_badge': decision_badge,
            'badge_color': badge_color,
            'clinical_risk': clinical_risk,
            'recommendation': recommendation,
            'referral_cues': referral_cues,
            'profile_used': profile['name']
        }
