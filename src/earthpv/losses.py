"""Custom losses for TerraTorch tasks not covered by built-in strings."""

from __future__ import annotations

import torch
from torch import nn


class TargetWeightedMSE(nn.Module):
    """MSE weighted by (1 + k*target), to counter zero-inflation in PV-fraction regression.

    Most pixels have zero PV coverage; without weighting the loss is dominated by getting
    zeros exactly right and the model can collapse to predict-zero. Weighting by the target
    itself (not a fixed class balance) keeps the gradient scaled to how much signal a pixel
    actually carries, without needing a separate positive/negative split.

    PixelwiseRegressionTask uses an nn.Module loss unwrapped (no ignore_index wrapper is
    applied, unlike its built-in string losses), so this module must mask ignore_index itself.
    """

    def __init__(self, k: float = 10.0, ignore_index: float = -1.0):
        super().__init__()
        self.k = k
        self.ignore_index = ignore_index

    def forward(self, output: torch.Tensor, target: torch.Tensor) -> torch.Tensor:
        if output.ndim == target.ndim + 1:
            output = output.squeeze(1)
        valid = (target != self.ignore_index).float()
        weight = (1.0 + self.k * target.clamp(min=0)) * valid
        se = (output - target) ** 2 * weight
        return se.sum() / weight.sum().clamp(min=1.0)


class SizeWeightedTversky(nn.Module):
    """Tversky loss in which each PV array's pixels are weighted by its size^-power (v29).

    With plain Tversky the PV terms are sums over pixels, so a park of 10,000 pixels outweighs
    a 7-pixel roof array 1,400 to 1: in v14's training masks, arrays under 5,000 m2 are 69% of
    the arrays and 5.5% of the positive pixels, parks above 50,000 m2 7.6% and 83%. Here every
    8-connected PV component of a mask is one array; its pixels carry weight n^-power (n its
    pixel count in the chip), rescaled so that the batch's positive weights still sum to its
    positive pixel count. Background pixels keep weight 1 and ignore pixels 0, so only the
    split of the positive mass between arrays changes, not PV against background. At power 0.5
    arrays under 5,000 m2 hold 34% of the mass and parks above 50,000 m2 39%.

    Otherwise smp.losses.TverskyLoss(mode="multiclass", from_logits=True, smooth=0, eps=1e-7):
    a Tversky score per class over the whole batch, 1 - score, zero for a class absent from
    the batch, mean over classes, ** gamma. At power 0 it is that loss (to float rounding).
    """

    def __init__(self, alpha: float = 0.3, beta: float = 0.7, gamma: float = 1.0,
                 power: float = 0.5, ignore_index: int = -1, eps: float = 1e-7):
        super().__init__()
        self.alpha, self.beta, self.gamma = alpha, beta, gamma
        self.power = power
        self.ignore_index = ignore_index
        self.eps = eps

    def pixel_weights(self, y_true: torch.Tensor) -> torch.Tensor:
        """(B, H, W) weights: positives n^-power renormalised over the batch, background 1,
        ignore 0. Components are labelled on the CPU (scipy), a few ms for a batch of 8."""
        import numpy as np
        from scipy import ndimage

        y = y_true.detach().cpu().numpy()
        w = (y != self.ignore_index).astype("float32")
        pos = y == 1
        if self.power and pos.any():
            structure = np.ones((3, 3), dtype=bool)
            for b in range(y.shape[0]):
                lab, n = ndimage.label(pos[b], structure=structure)
                if n:
                    size = np.bincount(lab.ravel()).astype("float64")
                    w[b][pos[b]] = (size[lab[pos[b]]] ** -self.power).astype("float32")
            w[pos] *= pos.sum() / w[pos].sum()
        return torch.from_numpy(w).to(y_true.device)

    def forward(self, y_pred: torch.Tensor, y_true: torch.Tensor) -> torch.Tensor:
        bs, num_classes = y_pred.shape[:2]
        prob = y_pred.float().log_softmax(dim=1).exp().view(bs, num_classes, -1)
        w = self.pixel_weights(y_true).view(bs, 1, -1)
        valid = (y_true != self.ignore_index).view(bs, -1)
        target = torch.nn.functional.one_hot((y_true.view(bs, -1) * valid).long(), num_classes)
        target = target.permute(0, 2, 1).float() * valid.unsqueeze(1)
        dims = (0, 2)
        tp = (w * prob * target).sum(dims)
        fp = (w * prob * (1 - target)).sum(dims)
        fn = (w * (1 - prob) * target).sum(dims)
        score = tp / (tp + self.alpha * fp + self.beta * fn).clamp_min(self.eps)
        loss = (1.0 - score) * (target.sum(dims) > 0).float()
        return loss.mean() ** self.gamma
