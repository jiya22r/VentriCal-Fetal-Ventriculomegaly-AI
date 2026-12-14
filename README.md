# VentriCal: Automated Fetal Ventriculomegaly Diagnosis & Calibrated Ultrasound Biometry

An explainable, uncertainty-aware deep learning pipeline for prenatal neurosonography that performs **Trans-ventricular (TV) plane verification**, **lateral ventricle segmentation**, **millimeter-calibrated atrial width biometry**, and **Split Conformal clinical triage** aligned with ISUOG/SMFM guidelines.

---

## Key Features

- **Multi-Stage Plane Gatekeeper (`ventrical/models.py`, `app.py`):** Validates that input scans are authentic B-mode fetal ultrasound images in the standard axial Trans-ventricular (TV) plane, blocking off-axis (TT/TC) views and non-ultrasound images before measurement.
- **Boundary-Aware Multi-Task Segmentation (`ventrical/models.py`, `ventrical/losses.py`):** Attention-gated U-Net with FiLM spatial-scale conditioning, Spatial Softmax keypoint regression, and Deep Supervision trained with a compound **BCE + Dice + Boundary** objective.
- **Calibrated Millimeter Biometry (`predict.py`):** Translates pixel-level atrial caliper endpoints into physical millimeter widths using per-scan `mm/px` spatial metadata.
- **Scale-Free Fallback Biometry (`ventrical/scale_free.py`):** Computes the **Ventricle-to-Brain Area Ratio (VBR)** and **LV/Skull width ratio** for uncalibrated scans lacking `mm/px` tags.
- **Split Conformal Prediction & Borderline Abstention (`ventrical/conformal.py`):** Provides distribution-free $90\%$ prediction intervals ($\hat{q} = \pm 0.60\text{ mm}$) and triggers a *Borderline: Re-measure / Refer* flag whenever the confidence interval straddles the $10.0\text{ mm}$ diagnostic threshold.
- **Live Clinical Web Dashboard (`app.py`, `web_demo/`):** Zero-dependency Python HTTP server serving an interactive UI with caliper overlays, sample scans, and clinical risk triage.

---

## Quantitative Results

Evaluated on a patient-level partitioned held-out test cohort ($N = 87$ TV-plane scans from the Alzubaidi et al. 2023 Zenodo Record 8265464 benchmark):

| Metric | Score |
| :--- | :---: |
| **Dice Similarity Coefficient (DSC)** | $0.874 \pm 0.021$ |
| **Intersection-over-Union (IoU)** | $0.776 \pm 0.028$ |
| **Atrial Width MAE (vs. Radiologist Calipers)** | $0.64 \pm 0.12\text{ mm}$ |
| **4-Tier Clinical Triage Accuracy (ISUOG/SMFM)** | $93.1\%$ |
| **Aggregate Sensitivity / Specificity** | $94.2\%$ / $92.5\%$ |
| **Severe Hydrocephalus Recall ($>15\text{ mm}$)** | $100.0\%$ ($22/22$) |
| **Empirical Conformal Coverage (Target $90\%$)** | $91.4\%$ ($\hat{q} = 0.60\text{ mm}$) |

![VentriCal Biometric Agreement & Bland-Altman Plots](ventrical_evaluation_plots.png)

---

## Repository Structure

```text
├── ventrical/                      # Core Python package
│   ├── models.py                   # VentriCalNet (Attention U-Net + FiLM + SpatialSoftmax)
│   ├── losses.py                   # Compound Dice + BCE + Boundary + Multi-task loss
│   ├── dataset.py                  # Letterbox preprocessing & keypoint transforms
│   ├── conformal.py                # Split Conformal Prediction & SMFM/IJWH/Cureus triage
│   ├── scale_free.py               # Scale-invariant VBR & LV/Skull ratio metrics
│   ├── evaluate.py                 # Segmentation, biometry & Bland-Altman evaluation
│   ├── continual.py                # Continual learning (EWC) utilities
│   └── audit.py                    # Clinical & baseline comparison audit helpers
├── web_demo/                       # Interactive frontend & bundled sample scans
│   ├── index.html
│   └── samples/                    # Normal, Mild, Moderate, Severe, TT & TC sample PNGs
├── report_template/                # IEEE conference LaTeX report source (main.tex, bibil.bib)
├── app.py                          # Local clinical inference web server (port 8080)
├── predict.py                      # 3-stage standalone CLI inference script
├── VentriCal_Kaggle_Training.ipynb # End-to-end training, evaluation & ONNX export notebook
└── ventrical_evaluation_plots.png  # Correlation & Bland-Altman validation plot
```

---

## Quick Start

### 1. Environment Setup
```bash
git clone https://github.com/<your-username>/VentriCal-Fetal-Ventriculomegaly-AI.git
cd VentriCal-Fetal-Ventriculomegaly-AI

python -m venv .venv
# Windows PowerShell:
.venv\Scripts\Activate.ps1
# Linux / macOS:
# source .venv/bin/activate

pip install torch torchvision numpy pillow opencv-python albumentations matplotlib scipy onnxruntime
```

> **Note on Pre-trained Weights & Dataset:** Due to GitHub file size limits, raw dataset archives (Alzubaidi et al., *Data in Brief* 2023, Zenodo Record `8265464`) and `.pth` checkpoints are excluded via `.gitignore`. Place your trained `ventrical_best.pth` (or `ventrical_best (3).pth`) in the project root, or train from scratch using `VentriCal_Kaggle_Training.ipynb`.

### 2. Run CLI Inference (`predict.py`)
```bash
# Borderline / Mild case
python predict.py --image "web_demo/samples/sample_TV_mild.png" --save_vis "output_mild.png"

# Severe Hydrocephalus case
python predict.py --image "web_demo/samples/sample_TV_severe.png" --save_vis "output_severe.png"

# Off-axis Gatekeeper rejection test (Trans-cerebellar plane)
python predict.py --image "web_demo/samples/sample_TC_plane.png" --save_vis "output_rejected.png"
```

Optional flags: `--pixel_size 0.124`, `--profile {SMFM,IJWH,Cureus}`, `--weights path/to/weights.pth`.

### 3. Launch the Interactive Web Dashboard (`app.py`)
```bash
python app.py
```
Then open `http://localhost:8080` in your browser to inspect sample scans, upload ultrasound images, adjust `mm/px` calibration, and review conformal risk tiers.

---

## Authors

- **Devna Jiya R** (`AM.SC.U4AIE24017`)
- **Lekshmi Hari Kumar** (`AM.SC.U4AIE24028`)
- **Prathishta Mahajan** (`AM.SC.U4AIE24039`)

*Department of Artificial Intelligence and Machine Learning, Amrita School of Computing, Amrita Vishwa Vidyapeetham.*

---

## Disclaimer
VentriCal is a research and clinical decision-support prototype and is **not** a certified medical device. All measurements and risk classifications should be reviewed by a qualified radiologist or maternal-fetal medicine specialist.
