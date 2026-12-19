"""A 10 m path into the segmentation decoder: TerraMind tokens plus a full-resolution stem.

Every TerraMind checkpoint here decodes from 16 px tokens (160 m). The neck stack
`SelectIndices -> ReshapeTokensToImage -> LearnedInterpolateToPyramidal` turns four token
layers into a pyramid at 40, 80, 160 and 320 m, and `UNetDecoder` ends one 2x upsample above
its finest input, at 20 m; the head's logits are then resized to 10 m bilinearly. No learned
feature ever sees the image at its own 10 m grid, while a rooftop array of 400-5,000 m2 is 4 to
50 pixels: a 400 m2 array is a quarter of one 40 m cell (2026-11-05, step 2a of the model plan
after v23; docs/experiments.md).

`earthpv_terramind_fullres` keeps that token path exactly (same encoder, same three necks, run
inside the backbone) and adds a small convolutional stem on the raw bands: two 3x3 conv-BN-ReLU
layers at 10 m, and one stride-2 layer at 20 m. It returns
`[stem 10 m, stem 20 m, 40 m, 80 m, 160 m, 320 m]`. `EarthpvFullResUNetDecoder` runs TerraTorch's
`UNetDecoder` over the five coarser maps, which with the 20 m stem as its finest skip ends at
10 m, then refines that against the 10 m stem with two more conv layers. So the config sets
`necks: []`, and `decoder_channels` has one entry per UNet input (five).

Input is unchanged (DN / 10000, as `datamodule`, `infer` and `evaluate` feed it); the stem's
BatchNorm takes care of its scale. Both classes register in TerraTorch's registries, so
`train` and `infer.load_model` call `register()` when a config or checkpoint names the
backbone, as for `terramind_backbone`.
"""

from __future__ import annotations

BACKBONE = "earthpv_terramind_fullres"
DECODER = "EarthpvFullResUNetDecoder"


def uses_fullres(model_args: dict) -> bool:
    return model_args.get("backbone") == BACKBONE


def register() -> None:
    """Register the backbone and decoder in TerraTorch's registries. Idempotent."""
    if getattr(register, "_done", False):
        return

    import torch
    import torch.nn.functional as F
    from terratorch.models.decoders.unet_decoder import UNetDecoder
    from terratorch.models.necks import (
        LearnedInterpolateToPyramidal,
        ReshapeTokensToImage,
        SelectIndices,
    )
    from terratorch.registry import (
        BACKBONE_REGISTRY,
        TERRATORCH_BACKBONE_REGISTRY,
        TERRATORCH_DECODER_REGISTRY,
    )
    from torch import nn

    def conv_bn_relu(cin: int, cout: int, stride: int = 1) -> nn.Sequential:
        return nn.Sequential(nn.Conv2d(cin, cout, 3, stride, 1, bias=False),
                             nn.BatchNorm2d(cout), nn.ReLU(inplace=True))

    class _FullResTerraMind(nn.Module):
        """TerraMind's token pyramid (the production necks, inside) plus a 10 m / 20 m stem."""

        def __init__(self, encoder: nn.Module, indices: list[int], in_chans: int,
                     stem: list[int]):
            super().__init__()
            self.encoder = encoder
            ch = list(encoder.out_channels)
            self.select = SelectIndices(ch, indices=indices)
            ch = self.select.process_channel_list(ch)
            self.reshape = ReshapeTokensToImage(ch, remove_cls_token=False)
            ch = self.reshape.process_channel_list(ch)
            self.pyramid = LearnedInterpolateToPyramidal(ch)
            ch = self.pyramid.process_channel_list(ch)
            self.stem_full = nn.Sequential(conv_bn_relu(in_chans, stem[0]),
                                           conv_bn_relu(stem[0], stem[0]))
            self.stem_half = conv_bn_relu(stem[0], stem[1], stride=2)
            self._out = [stem[0], stem[1], *ch]

        @property
        def out_channels(self) -> list[int]:
            return self._out

        def forward(self, x, **kwargs):
            size = tuple(x.shape[-2:])
            f = self.encoder(x, **kwargs)
            f = self.pyramid(self.reshape(self.select(f), image_size=size))
            s1 = self.stem_full(x)
            return [s1, self.stem_half(s1), *f]

    def earthpv_terramind_fullres(
        pretrained: bool = True,
        variant: str = "terramind_v1_tiny",
        modalities: list[str] | None = None,
        bands: dict[str, list[str]] | None = None,
        indices: list[int] | None = None,
        stem_channels: list[int] | None = None,
        **kwargs,
    ):
        if list(modalities or []) != ["S2L2A"] or not bands or list(bands) != ["S2L2A"]:
            raise ValueError(f"{BACKBONE} takes one modality, S2L2A, with explicit bands")
        encoder = BACKBONE_REGISTRY.build(variant, pretrained=pretrained, modalities=modalities,
                                          bands=bands, **kwargs)
        return _FullResTerraMind(encoder, list(indices or [2, 5, 8, 11]), len(bands["S2L2A"]),
                                 list(stem_channels or [32, 64]))

    class EarthpvFullResUNetDecoder(nn.Module):
        """UNetDecoder over [20 m stem, 40, 80, 160, 320 m] (ends at 10 m), then two conv layers
        on its output concatenated with the 10 m stem."""

        def __init__(self, embed_dim: list[int], channels: list[int], refine: int = 32):
            super().__init__()
            if len(channels) != len(embed_dim) - 1:
                raise ValueError("one decoder channel per input except the 10 m stem")
            self.unet = UNetDecoder(list(embed_dim[1:]), list(channels))
            self.refine = nn.Sequential(conv_bn_relu(self.unet.out_channels + embed_dim[0], refine),
                                        conv_bn_relu(refine, refine))
            self.out_channels = refine

        def forward(self, x: list[torch.Tensor]) -> torch.Tensor:
            full, rest = x[0], list(x[1:])
            y = self.unet(rest)
            if y.shape[-2:] != full.shape[-2:]:
                y = F.interpolate(y, size=full.shape[-2:], mode="bilinear", align_corners=False)
            return self.refine(torch.cat([y, full], 1))

    TERRATORCH_BACKBONE_REGISTRY.register(earthpv_terramind_fullres)
    TERRATORCH_DECODER_REGISTRY.register(EarthpvFullResUNetDecoder)
    register._done = True
