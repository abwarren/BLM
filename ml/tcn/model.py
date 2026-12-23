from __future__ import annotations

import math
from typing import List, Tuple

import torch
import torch.nn as nn
import torch.nn.functional as F


class CausalConv1d(nn.Module):
    def __init__(self, in_channels: int, out_channels: int, kernel_size: int,
                 dilation: int = 1):
        super().__init__()
        self.padding = (kernel_size - 1) * dilation
        self.conv = nn.Conv1d(in_channels, out_channels, kernel_size,
                              padding=self.padding, dilation=dilation)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        out = self.conv(x)
        if self.padding > 0:
            out = out[:, :, :-self.padding]
        return out


class ResidualBlock(nn.Module):
    def __init__(self, in_channels: int, out_channels: int, kernel_size: int,
                 dilation: int, dropout: float):
        super().__init__()
        self.conv1 = CausalConv1d(in_channels, out_channels, kernel_size, dilation)
        self.conv2 = CausalConv1d(out_channels, out_channels, kernel_size, dilation)
        self.relu = nn.ReLU()
        self.dropout = nn.Dropout(dropout)
        self.downsample = None
        if in_channels != out_channels:
            self.downsample = nn.Conv1d(in_channels, out_channels, 1)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        residual = x
        out = self.relu(self.conv1(x))
        out = self.dropout(out)
        out = self.relu(self.conv2(out))
        out = self.dropout(out)
        if self.downsample is not None:
            residual = self.downsample(residual)
        return out + residual


class TCNEncoder(nn.Module):
    def __init__(self, in_channels: int, channels: List[int], kernel_size: int,
                 dilations: List[int], dropout: float):
        super().__init__()
        layers = []
        current = in_channels
        # One residual block per dilation, cycling through channel widths.
        for i, dilation in enumerate(dilations):
            out_ch = channels[i % len(channels)]
            # If moving to a new channel width, use it; otherwise keep last.
            if i < len(channels):
                out_ch = channels[min(i, len(channels) - 1)]
            layers.append(ResidualBlock(current, out_ch, kernel_size, dilation, dropout))
            current = out_ch
        self.blocks = nn.ModuleList(layers)
        self.out_channels = current

    def forward(self, x: torch.Tensor, lengths: torch.Tensor) -> torch.Tensor:
        # x: (B, C, T)
        for block in self.blocks:
            x = block(x)
        # Masked global average pooling.
        B, C, T = x.shape
        mask = torch.arange(T, device=x.device).unsqueeze(0) < lengths.unsqueeze(1)
        mask = mask.unsqueeze(1).float()
        summed = (x * mask).sum(dim=2)
        denom = mask.sum(dim=2).clamp(min=1.0)
        return summed / denom


class PeakRunMinTCN(nn.Module):
    def __init__(self, in_channels: int, config):
        super().__init__()
        self.config = config
        self.encoder = TCNEncoder(
            in_channels=in_channels,
            channels=config.channels,
            kernel_size=config.kernel_size,
            dilations=config.dilations,
            dropout=config.dropout,
        )
        c = self.encoder.out_channels
        self.peak_band = nn.Linear(c, config.num_bands)
        self.peak_timing = nn.Linear(c, 1)
        self.peak_mag = nn.Linear(c, 1)
        self.runmin_band = nn.Linear(c, config.num_bands)
        self.runmin_timing = nn.Linear(c, 1)
        self.runmin_mag = nn.Linear(c, 1)

    def forward(self, x: torch.Tensor, lengths: torch.Tensor):
        z = self.encoder(x, lengths)
        return {
            "peak_band_logits": self.peak_band(z),
            "peak_timing": self.peak_timing(z).squeeze(-1),
            "peak_mag": self.peak_mag(z).squeeze(-1),
            "runmin_band_logits": self.runmin_band(z),
            "runmin_timing": self.runmin_timing(z).squeeze(-1),
            "runmin_mag": self.runmin_mag(z).squeeze(-1),
        }