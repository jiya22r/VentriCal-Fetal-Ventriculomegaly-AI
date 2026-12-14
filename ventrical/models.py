"""
VentriCal Neural Network Architecture
Enhanced with:
- Feature Extractor: ResNet-style Conv Blocks
- FiLM Scale Conditioning Layer (mm/px modulation)
- Spatial Softmax Layer (differentiable coordinate regression)
- Attention-Gated U-Net Decoder
- Deep Supervision Auxiliary Heads (Lee et al., AISTATS) at Decoder Blocks 2 & 3
- Multi-Task Outputs:
    1. Primary Segmentation (Brain, CSP, LV)
    2. Caliper Keypoint Heatmaps (2 endpoints for atrial width)
    3. Plane Gatekeeper Classifier (TV, TT, TC, Other)
    4. Auxiliary Deep Supervision Segmentation Logits (Coarse-to-fine learning)
"""

try:
    import torch
    import torch.nn as nn
    import torch.nn.functional as F
except ImportError:
    torch = None
    nn = object

if torch is not None:
    class SpatialSoftmax(nn.Module):
        def __init__(self, temperature=1.0):
            super().__init__()
            self.temperature = temperature

        def forward(self, heatmaps):
            B, K, H, W = heatmaps.shape
            flat_hm = heatmaps.view(B, K, -1)
            weights = F.softmax(flat_hm / self.temperature, dim=-1)

            pos_y, pos_x = torch.meshgrid(
                torch.linspace(0, H - 1, H, device=heatmaps.device),
                torch.linspace(0, W - 1, W, device=heatmaps.device),
                indexing='ij'
            )
            pos_x = pos_x.reshape(-1)
            pos_y = pos_y.reshape(-1)

            expected_x = torch.sum(weights * pos_x, dim=-1)
            expected_y = torch.sum(weights * pos_y, dim=-1)

            coords = torch.stack([expected_x, expected_y], dim=-1)
            return coords

    class FiLMScaleConditioning(nn.Module):
        def __init__(self, in_features=1, num_channels=512):
            super().__init__()
            self.mlp = nn.Sequential(
                nn.Linear(in_features, 64),
                nn.ReLU(inplace=True),
                nn.Linear(64, num_channels * 2)
            )

        def forward(self, feature_map, pixel_sizes):
            gamma_beta = self.mlp(pixel_sizes)
            gamma, beta = torch.chunk(gamma_beta, 2, dim=-1)
            gamma = gamma.unsqueeze(-1).unsqueeze(-1)
            beta = beta.unsqueeze(-1).unsqueeze(-1)
            return feature_map * (1.0 + gamma) + beta

    class AttentionGate(nn.Module):
        def __init__(self, F_g, F_l, F_int):
            super().__init__()
            self.W_g = nn.Sequential(
                nn.Conv2d(F_g, F_int, kernel_size=1, stride=1, padding=0, bias=True),
                nn.BatchNorm2d(F_int)
            )
            self.W_x = nn.Sequential(
                nn.Conv2d(F_l, F_int, kernel_size=1, stride=1, padding=0, bias=True),
                nn.BatchNorm2d(F_int)
            )
            self.psi = nn.Sequential(
                nn.Conv2d(F_int, 1, kernel_size=1, stride=1, padding=0, bias=True),
                nn.BatchNorm2d(1),
                nn.Sigmoid()
            )
            self.relu = nn.ReLU(inplace=True)

        def forward(self, g, x):
            g1 = self.W_g(g)
            x1 = self.W_x(x)
            psi = self.relu(g1 + x1)
            psi = self.psi(psi)
            return x * psi

    class ConvBlock(nn.Module):
        def __init__(self, in_ch, out_ch):
            super().__init__()
            self.conv = nn.Sequential(
                nn.Conv2d(in_ch, out_ch, kernel_size=3, padding=1, bias=False),
                nn.BatchNorm2d(out_ch),
                nn.ReLU(inplace=True),
                nn.Conv2d(out_ch, out_ch, kernel_size=3, padding=1, bias=False),
                nn.BatchNorm2d(out_ch),
                nn.ReLU(inplace=True)
            )

        def forward(self, x):
            return self.conv(x)

    class VentriCalNet(nn.Module):
        def __init__(self, num_seg_classes=3, num_planes=4, use_film=True, use_deep_supervision=True):
            super().__init__()
            self.use_film = use_film
            self.use_deep_supervision = use_deep_supervision
            self.spatial_softmax = SpatialSoftmax(temperature=1.0)

            # Encoder stages
            self.enc1 = ConvBlock(1, 64)
            self.pool1 = nn.MaxPool2d(2, 2)
            self.enc2 = ConvBlock(64, 128)
            self.pool2 = nn.MaxPool2d(2, 2)
            self.enc3 = ConvBlock(128, 256)
            self.pool3 = nn.MaxPool2d(2, 2)
            self.enc4 = ConvBlock(256, 512)
            self.pool4 = nn.MaxPool2d(2, 2)

            # Bottleneck
            self.bottleneck = ConvBlock(512, 512)

            # Scale conditioning
            if use_film:
                self.film = FiLMScaleConditioning(in_features=1, num_channels=512)

            # Decoder with Attention Gates
            self.up4 = nn.ConvTranspose2d(512, 256, kernel_size=2, stride=2)
            self.ag4 = AttentionGate(F_g=256, F_l=512, F_int=128)
            self.dec4 = ConvBlock(512 + 256, 256)

            self.up3 = nn.ConvTranspose2d(256, 128, kernel_size=2, stride=2)
            self.ag3 = AttentionGate(F_g=128, F_l=256, F_int=64)
            self.dec3 = ConvBlock(256 + 128, 128)

            self.up2 = nn.ConvTranspose2d(128, 64, kernel_size=2, stride=2)
            self.ag2 = AttentionGate(F_g=64, F_l=128, F_int=32)
            self.dec2 = ConvBlock(128 + 64, 64)

            self.up1 = nn.ConvTranspose2d(64, 32, kernel_size=2, stride=2)
            self.dec1 = ConvBlock(32 + 64, 32)

            # Primary Multi-Task Heads
            self.seg_head = nn.Conv2d(32, num_seg_classes, kernel_size=1)
            self.caliper_head = nn.Conv2d(32, 2, kernel_size=1)
            self.plane_classifier = nn.Sequential(
                nn.AdaptiveAvgPool2d((1, 1)),
                nn.Flatten(),
                nn.Linear(512, 128),
                nn.ReLU(inplace=True),
                nn.Linear(128, num_planes)
            )

            # Deep Supervision Auxiliary Heads (Lee et al., AISTATS)
            if self.use_deep_supervision:
                self.aux_head3 = nn.Conv2d(128, num_seg_classes, kernel_size=1) # From dec3 (1/4 scale)
                self.aux_head2 = nn.Conv2d(64, num_seg_classes, kernel_size=1)  # From dec2 (1/2 scale)

        def forward(self, x, pixel_size_mm=None, letterbox_scale=1.0):
            orig_h, orig_w = x.shape[2], x.shape[3]

            # Encoder
            e1 = self.enc1(x)
            p1 = self.pool1(e1)
            e2 = self.enc2(p1)
            p2 = self.pool2(e2)
            e3 = self.enc3(p2)
            p3 = self.pool3(e3)
            e4 = self.enc4(p3)
            p4 = self.pool4(e4)

            # Bottleneck
            b = self.bottleneck(p4)

            if self.use_film and pixel_size_mm is not None:
                b = self.film(b, pixel_size_mm)

            plane_logits = self.plane_classifier(b)

            # Decoder with Attention
            d4 = self.up4(b)
            a4 = self.ag4(g=d4, x=e4)
            d4 = self.dec4(torch.cat([d4, a4], dim=1))

            d3 = self.up3(d4)
            a3 = self.ag3(g=d3, x=e3)
            d3 = self.dec3(torch.cat([d3, a3], dim=1))

            d2 = self.up2(d3)
            a2 = self.ag2(g=d2, x=e2)
            d2 = self.dec2(torch.cat([d2, a2], dim=1))

            d1 = self.up1(d2)
            d1 = self.dec1(torch.cat([d1, e1], dim=1))

            # Primary Heads
            seg_logits = self.seg_head(d1)
            caliper_heatmaps = self.caliper_head(d1)

            coords_letterbox = self.spatial_softmax(caliper_heatmaps)
            p1_coords = coords_letterbox[:, 0, :]
            p2_coords = coords_letterbox[:, 1, :]

            dist_px_letterbox = torch.norm(p1_coords - p2_coords, dim=-1, keepdim=True)
            dist_px_original = dist_px_letterbox / letterbox_scale

            if pixel_size_mm is not None:
                predicted_width_mm = dist_px_original * pixel_size_mm
            else:
                predicted_width_mm = dist_px_original

            out = {
                'seg_logits': seg_logits,
                'caliper_heatmaps': caliper_heatmaps,
                'caliper_keypoints_px': coords_letterbox,
                'predicted_width_mm': predicted_width_mm,
                'plane_logits': plane_logits
            }

            # Deep Supervision outputs during training
            if self.use_deep_supervision and self.training:
                aux_seg3 = F.interpolate(self.aux_head3(d3), size=(orig_h, orig_w), mode='bilinear', align_corners=False)
                aux_seg2 = F.interpolate(self.aux_head2(d2), size=(orig_h, orig_w), mode='bilinear', align_corners=False)
                out['aux_seg_logits'] = [aux_seg2, aux_seg3]

            return out
