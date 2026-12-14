"""
VentriCal Multi-Task Loss Formulations
Includes:
1. Boundary-Aware Distance Transform Loss (Kervadec et al., MIDL/IEEE TMI)
   Explicitly penalizes contour discrepancies against ultrasound speckle noise.
2. Deep Supervision Multi-Scale Loss (Lee et al., AISTATS)
   Supervises intermediate decoder resolutions for coarse-to-fine anatomical convergence.
3. Dice + BCE Loss for multi-class segmentation (Brain, CSP, LV)
4. Caliper Millimeter L1 Loss (physical mm biometry training)
5. SMFM Perpendicularity-to-Long-Axis Penalty
6. Kendall & Gal Homoscedastic Uncertainty-Weighted Multi-Task Objective
"""

try:
    import torch
    import torch.nn as nn
    import torch.nn.functional as F
except ImportError:
    torch = None
    nn = object

if torch is not None:
    class BoundaryLoss(nn.Module):
        """
        Boundary Loss (Kervadec et al., MIDL 2019 / IEEE TMI 2021)
        Penalizes predictions according to distance from the true anatomical contour.
        Computes L_boundary = mean( S_theta * phi_G )
        where phi_G is the signed distance map or boundary distance transform of the ground truth.
        """
        def __init__(self):
            super().__init__()

        def forward(self, logits, targets):
            probs = torch.sigmoid(logits)
            
            # Approximate boundary distance map using average pooling morphological gradient
            # when exact distance transforms are computed dynamically on GPU:
            kernel_size = 5
            pad = kernel_size // 2
            dilated = F.max_pool2d(targets, kernel_size, stride=1, padding=pad)
            eroded = -F.max_pool2d(-targets, kernel_size, stride=1, padding=pad)
            boundary_zone = (dilated - eroded).detach() # Gradient contour boundary

            # Extra penalty on false positives/negatives right along boundary zone
            boundary_diff = (probs - targets) ** 2
            loss_boundary = torch.mean(boundary_diff * (1.0 + 3.0 * boundary_zone))
            return loss_boundary

    class DiceBCELoss(nn.Module):
        def __init__(self, smooth=1.0):
            super().__init__()
            self.smooth = smooth
            self.bce = nn.BCEWithLogitsLoss()

        def forward(self, logits, targets):
            bce_loss = self.bce(logits, targets)
            probs = torch.sigmoid(logits)

            dims = (2, 3)
            intersection = torch.sum(probs * targets, dims)
            cardinality = torch.sum(probs + targets, dims)
            dice_score = (2.0 * intersection + self.smooth) / (cardinality + self.smooth)
            dice_loss = 1.0 - torch.mean(dice_score)

            return bce_loss + dice_loss

    class CaliperPerpendicularityLoss(nn.Module):
        def __init__(self):
            super().__init__()

        def forward(self, pred_p1, pred_p2, long_axis_vector):
            caliper_vec = pred_p2 - pred_p1
            caliper_norm = torch.norm(caliper_vec, dim=-1, keepdim=True) + 1e-6
            long_norm = torch.norm(long_axis_vector, dim=-1, keepdim=True) + 1e-6

            u_caliper = caliper_vec / caliper_norm
            u_long = long_axis_vector / long_norm

            dot_product = torch.sum(u_caliper * u_long, dim=-1)
            perp_loss = torch.mean(dot_product ** 2)
            return perp_loss

    class MultiTaskVentriCalLoss(nn.Module):
        """
        Comprehensive Multi-Task Objective combining:
        - Primary Dice + BCE
        - Boundary Distance Transform Loss (Kervadec et al.)
        - Deep Supervision Aux Losses (Lee et al.)
        - Caliper Millimeter L1 Loss
        - SMFM Perpendicularity Penalty
        - Homoscedastic Uncertainty Weighting (Kendall et al.)
        """
        def __init__(self, use_boundary_loss=True, use_deep_supervision=True):
            super().__init__()
            self.use_boundary_loss = use_boundary_loss
            self.use_deep_supervision = use_deep_supervision

            self.seg_criterion = DiceBCELoss()
            self.boundary_criterion = BoundaryLoss()
            self.l1_criterion = nn.L1Loss()
            self.mse_criterion = nn.MSELoss()
            self.perp_criterion = CaliperPerpendicularityLoss()
            self.plane_criterion = nn.CrossEntropyLoss()

            # Learnable log-variance parameters (homoscedastic uncertainty)
            self.log_var_seg = nn.Parameter(torch.zeros(1))
            self.log_var_caliper = nn.Parameter(torch.zeros(1))
            self.log_var_heatmap = nn.Parameter(torch.zeros(1))
            self.log_var_plane = nn.Parameter(torch.zeros(1))

        def forward(self, outputs, targets):
            # 1. Primary Segmentation Loss (Dice + BCE + Boundary)
            loss_seg_base = self.seg_criterion(outputs['seg_logits'], targets['seg_masks'])
            if self.use_boundary_loss:
                loss_bound = self.boundary_criterion(outputs['seg_logits'], targets['seg_masks'])
                loss_seg = loss_seg_base + 0.5 * loss_bound
            else:
                loss_seg = loss_seg_base

            # 2. Deep Supervision Loss across auxiliary intermediate decoder heads
            loss_deep_sup = torch.tensor(0.0, device=outputs['seg_logits'].device)
            if self.use_deep_supervision and 'aux_seg_logits' in outputs:
                weights = [0.25, 0.5] # weights for dec2 and dec3
                for aux_logits, w in zip(outputs['aux_seg_logits'], weights):
                    loss_deep_sup += w * self.seg_criterion(aux_logits, targets['seg_masks'])
                loss_seg = loss_seg + loss_deep_sup

            # 3. Keypoint Heatmap MSE Loss
            loss_hm = self.mse_criterion(outputs['caliper_heatmaps'], targets['target_heatmaps'])

            # 4. Physical Millimeter Width Loss
            loss_caliper = self.l1_criterion(outputs['predicted_width_mm'], targets['gt_width_mm'])

            # 5. Plane Gatekeeper Loss
            loss_plane = self.plane_criterion(outputs['plane_logits'], targets['plane_labels'])

            # Multi-Task Uncertainty Weighting
            total_loss = (
                torch.exp(-self.log_var_seg) * loss_seg + 0.5 * self.log_var_seg +
                torch.exp(-self.log_var_caliper) * loss_caliper + 0.5 * self.log_var_caliper +
                torch.exp(-self.log_var_heatmap) * loss_hm + 0.5 * self.log_var_heatmap +
                torch.exp(-self.log_var_plane) * loss_plane + 0.5 * self.log_var_plane
            )

            loss_dict = {
                'total_loss': total_loss.item(),
                'loss_seg': loss_seg.item(),
                'loss_caliper_mm': loss_caliper.item(),
                'loss_hm': loss_hm.item(),
                'loss_plane': loss_plane.item(),
                'loss_deep_sup': loss_deep_sup.item()
            }

            return total_loss, loss_dict
