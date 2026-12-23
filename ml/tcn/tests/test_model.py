import torch

from ml.tcn.config import TCNConfig
from ml.tcn.model import PeakRunMinTCN


def test_model_forward():
    cfg = TCNConfig(channels=[8, 16], dilations=[1, 2, 4], max_seq_len=16)
    model = PeakRunMinTCN(in_channels=4, config=cfg)
    x = torch.randn(3, 4, 16)
    lengths = torch.tensor([16, 10, 5])
    out = model(x, lengths)
    assert out["peak_band_logits"].shape == (3, 10)
    assert out["runmin_band_logits"].shape == (3, 10)
    assert out["peak_timing"].shape == (3,)
    assert out["peak_mag"].shape == (3,)