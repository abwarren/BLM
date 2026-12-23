from __future__ import annotations

import time

from .config import TCNConfig
from .train import train


def main():
    cfg = TCNConfig(
        db_path="/srv/blm/data/live/blm_metrics_clean.db",
        out_dir="/home/ubuntu/blm/ml/tcn/runs/smoke",
        max_games=60,
        cutoff_progress=0.5,
        max_seq_len=32,
        epochs=1,
        batch_size=8,
        patience=1,
    )
    t0 = time.time()
    res = train(cfg)
    print("RESULT:", res, "time", round(time.time() - t0, 1))


if __name__ == "__main__":
    main()