from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import List, Optional
import json


@dataclass
class TCNConfig:
    # Architecture
    kernel_size: int = 3
    channels: List[int] = field(default_factory=lambda: [32, 64, 64])
    dilations: List[int] = field(default_factory=lambda: [1, 2, 4, 8, 16])
    dropout: float = 0.1
    num_bands: int = 10

    # Training
    lr: float = 1e-3
    weight_decay: float = 1e-4
    batch_size: int = 32
    epochs: int = 50
    patience: int = 8
    grad_clip: float = 1.0
    band_weight: float = 1.0
    timing_weight: float = 1.0
    magnitude_weight: float = 1.0

    # Data
    max_games: Optional[int] = None
    cutoff_progress: float = 0.5
    max_seq_len: int = 128
    min_valid_rows: int = 5
    seed: int = 42

    # Paths
    db_path: str = "/srv/blm/data/live/blm_metrics_clean.db"
    out_dir: str = "/home/ubuntu/blm/ml/tcn/runs/default"

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "TCNConfig":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})

    def save(self, path: str) -> None:
        with open(path, "w") as f:
            json.dump(self.to_dict(), f, indent=2)

    @classmethod
    def load(cls, path: str) -> "TCNConfig":
        with open(path) as f:
            return cls.from_dict(json.load(f))