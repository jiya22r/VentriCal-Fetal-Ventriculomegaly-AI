"""
VentriCal Continual Learning & Anti-Catastrophic Forgetting Module
Includes:
- Elastic Weight Consolidation (EWC) (Kirkpatrick et al., PNAS 2017)
  Computes the diagonal of the Fisher Information Matrix (FIM) on the base multicenter dataset.
  Penalizes changes to parameter weights critical to normal head anatomy and multi-plane gatekeeping.
- Experience Replay Buffer (Exemplar Memory) with balanced sampling
- Forgetting Measure (FM) and Backward Transfer (BWT) metrics for domain incremental evaluation
"""

import copy
import numpy as np

try:
    import torch
    import torch.nn as nn
    import torch.nn.functional as F
except ImportError:
    torch = None
    nn = object

if torch is not None:
    class ElasticWeightConsolidation:
        """
        Elastic Weight Consolidation (EWC) implementation for VentriCal.
        Protects the network from forgetting baseline anatomical knowledge (normal LV biometry,
        CSP, Brain boundary, and plane classification) when adapting to new clinical scanner domains
        or rare dilated ventriculomegaly cohorts.
        """
        def __init__(self, model, dataloader, criterion, device, num_samples=100):
            self.model = model
            self.device = device
            self.criterion = criterion
            self.num_samples = num_samples

            # Store reference parameters (theta_A^*)
            self.star_params = {}
            for name, param in self.model.named_parameters():
                if param.requires_grad:
                    self.star_params[name] = param.data.clone()

            # Compute diagonal of Fisher Information Matrix (F)
            self.fisher_matrix = self._compute_fisher_diagonal(dataloader)

        def _compute_fisher_diagonal(self, dataloader):
            fisher = {}
            for name, param in self.model.named_parameters():
                if param.requires_grad:
                    fisher[name] = torch.zeros_like(param.data)

            self.model.eval()
            self.model.zero_grad()

            sample_count = 0
            for batch in dataloader:
                if sample_count >= self.num_samples:
                    break

                # Support both dictionary format and tensor tuples
                if isinstance(batch, dict):
                    x = batch['image'].to(self.device)
                    px = batch.get('pixel_size_mm', None)
                    if px is not None:
                        px = px.to(self.device)
                    targets = {k: v.to(self.device) for k, v in batch.items() if k not in ['image', 'pixel_size_mm']}
                else:
                    x, px, targets = batch[0].to(self.device), batch[1].to(self.device), {k: v.to(self.device) for k, v in batch[2].items()}

                outputs = self.model(x, px)
                loss, _, _, _ = self.criterion(outputs, targets) if isinstance(self.criterion, nn.Module) else (self.criterion(outputs, targets), 0, 0, 0)

                loss.backward()

                for name, param in self.model.named_parameters():
                    if param.requires_grad and param.grad is not None:
                        fisher[name] += (param.grad.data ** 2)

                self.model.zero_grad()
                sample_count += x.size(0)

            # Normalize Fisher matrix
            for name in fisher:
                fisher[name] = fisher[name] / max(1, sample_count)

            return fisher

        def penalty(self, current_model, importance_lambda=400.0):
            """
            Computes EWC quadratic loss penalty:
            L_EWC = (lambda / 2) * sum_i [ F_i * (theta_i - theta_i^*)^2 ]
            """
            loss = torch.tensor(0.0, device=self.device)
            for name, param in current_model.named_parameters():
                if name in self.fisher_matrix:
                    loss += torch.sum(self.fisher_matrix[name] * (param - self.star_params[name]) ** 2)
            return (importance_lambda / 2.0) * loss

    class ExemplarReplayBuffer:
        """
        Maintains a small, balanced memory buffer of prototypical baseline cases
        (Normal Trans-ventricular, CSP, Brain, and Off-Axis Plane checks)
        to interleave with incoming hospital data during fine-tuning.
        """
        def __init__(self, max_size=128):
            self.max_size = max_size
            self.buffer = []

        def push(self, sample):
            if len(self.buffer) < self.max_size:
                self.buffer.append(sample)
            else:
                # Random reservoir replacement
                idx = np.random.randint(0, len(self.buffer))
                self.buffer[idx] = sample

        def sample(self, batch_size):
            if len(self.buffer) == 0:
                return []
            indices = np.random.choice(len(self.buffer), min(batch_size, len(self.buffer)), replace=False)
            return [self.buffer[i] for i in indices]

        def __len__(self):
            return len(self.buffer)

    def evaluate_continual_metrics(base_acc_before, base_acc_after, new_task_acc):
        """
        Evaluates Continual Learning performance:
        - Retained Accuracy (baseline performance retention)
        - Forgetting Measure (FM) = max(0, Acc_before - Acc_after)
        - Backward Transfer (BWT) = Acc_after - Acc_before
        """
        forgetting = max(0.0, base_acc_before - base_acc_after)
        bwt = base_acc_after - base_acc_before
        return {
            'retained_accuracy': round(base_acc_after, 4),
            'forgetting_measure': round(forgetting, 4),
            'backward_transfer': round(bwt, 4),
            'adaptation_accuracy': round(new_task_acc, 4)
        }
