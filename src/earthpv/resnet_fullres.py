"""Native-10 m refinement for the localized SSL4EO-S12 ResNet-50.

The released ResNet backbone returns five features at 20, 40, 80, 160 and 320 m. This
experimental wrapper prepends a two-layer, 32-channel conv-BN-ReLU stem at the input's native
10 m grid. The custom decoder is a subclass of TerraTorch's UNetDecoder: it runs the original
UNet over the five ResNet features, then concatenates its 10 m output with the stem and applies
two more 32-channel conv-BN-ReLU layers.

Subclassing TerraTorch's ResNet encoder wrapper and UNetDecoder is deliberate. Released v28 keys
therefore remain ``model.encoder.resnet_model.*`` and ``model.decoder.decoder.*``; only
``model.encoder.stem_full.*`` and ``model.decoder.refine.*`` are new. The training config must
explicitly allow those two missing prefixes when initializing from v28. Unexpected keys and all
other missing model weights remain errors.

Both classes register in TerraTorch's registries, so ``train`` and ``infer.load_model`` call
``register()`` when a config or checkpoint names this backbone.
"""

from __future__ import annotations

BACKBONE = "earthpv_resnet50_fullres"
DECODER = "EarthpvResNetFullResUNetDecoder"
RESNET_BACKBONE = "ssl4eos12_resnet50_sentinel2_all_moco"
STEM_CHANNELS = 32
REFINE_CHANNELS = 32


def uses_fullres(model_args: dict) -> bool:
    return model_args.get("backbone") == BACKBONE


def register() -> None:
    """Register the ResNet full-resolution backbone and decoder. Idempotent."""
    if getattr(register, "_done", False):
        return

    import torch
    import torch.nn.functional as F
    from terratorch.models.backbones.torchgeo_resnet import ResNetEncoderWrapper
    from terratorch.models.decoders.unet_decoder import UNetDecoder
    from terratorch.registry import (
        BACKBONE_REGISTRY,
        TERRATORCH_BACKBONE_REGISTRY,
        TERRATORCH_DECODER_REGISTRY,
    )
    from torch import nn

    def conv_bn_relu(cin: int, cout: int) -> nn.Sequential:
        return nn.Sequential(
            nn.Conv2d(cin, cout, 3, 1, 1, bias=False),
            nn.BatchNorm2d(cout),
            nn.ReLU(inplace=True),
        )

    class _FullResResNet(ResNetEncoderWrapper):
        """The unchanged ResNet feature pyramid plus a native-resolution stem."""

        def __init__(self, encoder: ResNetEncoderWrapper, in_chans: int):
            # Reuse the original wrapper's child directly: nesting it under `self.encoder` would
            # rename every released v28 backbone key and prevent strict compatible loading.
            super().__init__(
                encoder.resnet_model, encoder.resnet_meta, encoder.weights, encoder.out_indices
            )
            self.stem_full = nn.Sequential(
                conv_bn_relu(in_chans, STEM_CHANNELS),
                conv_bn_relu(STEM_CHANNELS, STEM_CHANNELS),
            )
            self.out_channels = [STEM_CHANNELS, *encoder.out_channels]

        def forward(self, x, **kwargs):
            return [self.stem_full(x), *super().forward(x, **kwargs)]

    def earthpv_resnet50_fullres(
        model_bands: list[str],
        pretrained: bool = False,
        out_indices: list[int] | None = None,
        **kwargs,
    ):
        indices = list(out_indices or [0, 1, 2, 3, 4])
        if indices != [0, 1, 2, 3, 4]:
            raise ValueError(f"{BACKBONE} requires all five ResNet features, got {indices}")
        encoder = BACKBONE_REGISTRY.build(
            RESNET_BACKBONE,
            model_bands=model_bands,
            pretrained=pretrained,
            out_indices=indices,
            **kwargs,
        )
        return _FullResResNet(encoder, len(model_bands))

    class EarthpvResNetFullResUNetDecoder(UNetDecoder):
        """Original five-feature UNet followed by learned native-10 m refinement."""

        def __init__(self, embed_dim: list[int], channels: list[int], **kwargs):
            if len(channels) != len(embed_dim) - 1:
                raise ValueError("one decoder channel per input except the 10 m stem")
            # Subclassing, rather than nesting under `self.unet`, preserves every v28 decoder key.
            super().__init__(list(embed_dim[1:]), list(channels), **kwargs)
            self.refine = nn.Sequential(
                conv_bn_relu(self.out_channels + embed_dim[0], REFINE_CHANNELS),
                conv_bn_relu(REFINE_CHANNELS, REFINE_CHANNELS),
            )
            self.out_channels = REFINE_CHANNELS

        def forward(self, x: list[torch.Tensor]) -> torch.Tensor:
            full, rest = x[0], list(x[1:])
            y = super().forward(rest)
            if y.shape[-2:] != full.shape[-2:]:
                y = F.interpolate(y, size=full.shape[-2:], mode="bilinear", align_corners=False)
            return self.refine(torch.cat([y, full], 1))

    TERRATORCH_BACKBONE_REGISTRY.register(earthpv_resnet50_fullres)
    TERRATORCH_DECODER_REGISTRY.register(EarthpvResNetFullResUNetDecoder)
    register._done = True
