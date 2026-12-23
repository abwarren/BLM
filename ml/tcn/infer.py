from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import torch

from .config import TCNConfig
from .model import PeakRunMinTCN
from .data import normalize_sequence, pad_sequences


class TCNPredictor:
    def __init__(self, run_dir: str):
        self.run_dir = Path(run_dir)
        self.cfg = TCNConfig.load(str(self.run_dir / "config.json"))
        self.mean = np.load(self.run_dir / "norm_mean.npy")
        self.std = np.load(self.run_dir / "norm_std.npy")
        self.feature_cols = json.loads((self.run_dir / "feature_cols.json").read_text())
        ckpt = torch.load(self.run_dir / "best_checkpoint.pt", map_location="cpu")
        in_channels = len(self.feature_cols)
        self.model = PeakRunMinTCN(in_channels, self.cfg)
        self.model.load_state_dict(ckpt["model_state_dict"])
        self.model.eval()

    def predict_sequences(self, sequences_raw: list, max_seq_len: int = None):
        max_len = max_seq_len or self.cfg.max_seq_len
        norm = [normalize_sequence(s, self.mean, self.std) for s in sequences_raw]
        X, lengths = pad_sequences(norm, max_len)
        X_t = torch.from_numpy(X).permute(0, 2, 1).contiguous()
        L_t = torch.from_numpy(lengths)
        with torch.no_grad():
            out = self.model(X_t, L_t)
        # convert
        res = {}
        for k, v in out.items():
            if v.dim() == 2:
                res[k] = torch.softmax(v, dim=1).numpy()
            else:
                arr = v.numpy()
                if "timing" in k:
                    arr = arr * 100.0
                elif "mag" in k:
                    arr = arr * 200.0
                res[k] = arr
        return res