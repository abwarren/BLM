from __future__ import annotations

import os
import json
import random
import time
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn
from torch.utils.data import TensorDataset, DataLoader

from .config import TCNConfig
from .model import PeakRunMinTCN
from .data import (
    list_games, chronological_split, build_dataset, to_tensors, fit_normalizer,
    normalize_sequence, pad_sequences, GameSplit,
)
from .metrics import band_metrics, regression_metrics


def set_seed(seed: int) -> None:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)


def compute_loss(outputs, labels, cfg: TCNConfig, device):
    ce = nn.CrossEntropyLoss()
    mse = nn.MSELoss()
    loss = 0.0
    loss = loss + cfg.band_weight * (
        ce(outputs["peak_band_logits"], labels["peak_band"].to(device)) +
        ce(outputs["runmin_band_logits"], labels["runmin_band"].to(device))
    )
    loss = loss + cfg.timing_weight * (
        mse(outputs["peak_timing"], labels["peak_timing"].to(device)) +
        mse(outputs["runmin_timing"], labels["runmin_timing"].to(device))
    )
    loss = loss + cfg.magnitude_weight * (
        mse(outputs["peak_mag"], labels["peak_mag"].to(device)) +
        mse(outputs["runmin_mag"], labels["runmin_mag"].to(device))
    )
    return loss


def train(cfg: TCNConfig) -> dict:
    set_seed(cfg.seed)
    out_dir = Path(cfg.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    games_df = list_games(cfg.db_path)
    if cfg.max_games is not None:
        games_df = games_df.head(cfg.max_games)
    game_ids = games_df["source_game_id"].tolist()
    first_seen = dict(zip(games_df["source_game_id"], games_df["first_seen_at"]))
    split = chronological_split(game_ids, first_seen, (0.7, 0.15, 0.15))

    # Build raw sequences
    train_raw, train_labels, train_games = build_dataset(
        cfg.db_path, split.train, cfg.cutoff_progress, cfg.max_seq_len, 5)
    val_raw, val_labels, val_games = build_dataset(
        cfg.db_path, split.val, cfg.cutoff_progress, cfg.max_seq_len, 5)

    if not train_raw:
        raise RuntimeError("No training sequences built.")

    mean, std = fit_normalizer(train_raw)
    np.save(out_dir / "norm_mean.npy", mean)
    np.save(out_dir / "norm_std.npy", std)

    X_train, len_train, lab_train = to_tensors(train_raw, train_labels, mean, std, cfg.max_seq_len)
    X_val, len_val, lab_val = to_tensors(val_raw, val_labels, mean, std, cfg.max_seq_len)

    # save feature list
    from .data import FEATURE_COLS
    (out_dir / "feature_cols.json").write_text(json.dumps(FEATURE_COLS, indent=2))

    in_channels = X_train.shape[1]
    model = PeakRunMinTCN(in_channels, cfg)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model.to(device)

    optimizer = torch.optim.AdamW(model.parameters(), lr=cfg.lr, weight_decay=cfg.weight_decay)

    train_ds = TensorDataset(X_train, len_train, *lab_train.values())
    # Need custom collation; use indices instead
    train_indices = torch.arange(len(X_train))

    def make_loader(X, L, labs, shuffle):
        ds = TensorDataset(X, L, labs["peak_band"], labs["runmin_band"],
                           labs["peak_timing"], labs["runmin_timing"],
                           labs["peak_mag"], labs["runmin_mag"])
        return DataLoader(ds, batch_size=cfg.batch_size, shuffle=shuffle)

    train_loader = make_loader(X_train, len_train, lab_train, True)
    val_loader = make_loader(X_val, len_val, lab_val, False)

    best_val_loss = float("inf")
    best_epoch = 0
    patience_counter = 0
    history = []

    cfg.save(str(out_dir / "config.json"))

    for epoch in range(1, cfg.epochs + 1):
        model.train()
        train_loss = 0.0
        n_train = 0
        for batch in train_loader:
            xb, lb, pb, rb, pt, rt, pm, rm = [b.to(device) for b in batch]
            optimizer.zero_grad()
            out = model(xb, lb)
            labels = {
                "peak_band": pb, "runmin_band": rb,
                "peak_timing": pt, "runmin_timing": rt,
                "peak_mag": pm, "runmin_mag": rm,
            }
            loss = compute_loss(out, labels, cfg, device)
            loss.backward()
            if cfg.grad_clip:
                torch.nn.utils.clip_grad_norm_(model.parameters(), cfg.grad_clip)
            optimizer.step()
            train_loss += loss.item() * xb.size(0)
            n_train += xb.size(0)
        train_loss /= max(n_train, 1)

        # validation
        model.eval()
        val_loss = 0.0
        n_val = 0
        with torch.no_grad():
            for batch in val_loader:
                xb, lb, pb, rb, pt, rt, pm, rm = [b.to(device) for b in batch]
                out = model(xb, lb)
                labels = {
                    "peak_band": pb, "runmin_band": rb,
                    "peak_timing": pt, "runmin_timing": rt,
                    "peak_mag": pm, "runmin_mag": rm,
                }
                loss = compute_loss(out, labels, cfg, device)
                val_loss += loss.item() * xb.size(0)
                n_val += xb.size(0)
        val_loss /= max(n_val, 1)

        history.append({"epoch": epoch, "train_loss": train_loss, "val_loss": val_loss})
        print(f"epoch {epoch}: train_loss={train_loss:.4f} val_loss={val_loss:.4f}", flush=True)

        if val_loss < best_val_loss:
            best_val_loss = val_loss
            best_epoch = epoch
            patience_counter = 0
            # checkpoint
            torch.save({
                "epoch": epoch,
                "model_state_dict": model.state_dict(),
                "optimizer_state_dict": optimizer.state_dict(),
                "best_val_loss": best_val_loss,
                "config": cfg.to_dict(),
            }, out_dir / "best_checkpoint.pt")
        else:
            patience_counter += 1
            if patience_counter >= cfg.patience:
                print(f"Early stopping at epoch {epoch}", flush=True)
                break

    (out_dir / "history.json").write_text(json.dumps(history, indent=2))
    (out_dir / "train_games.json").write_text(json.dumps(train_games))
    (out_dir / "val_games.json").write_text(json.dumps(val_games))

    # Final evaluation on validation set using best checkpoint.
    ckpt = torch.load(out_dir / "best_checkpoint.pt", map_location=device)
    model.load_state_dict(ckpt["model_state_dict"])
    model.eval()
    peak_band_true, peak_band_pred, peak_band_prob = [], [], []
    runmin_band_true, runmin_band_pred, runmin_band_prob = [], [], []
    peak_timing_true, peak_timing_pred = [], []
    runmin_timing_true, runmin_timing_pred = [], []
    peak_mag_true, peak_mag_pred = [], []
    runmin_mag_true, runmin_mag_pred = [], []
    with torch.no_grad():
        for batch in val_loader:
            xb, lb, pb, rb, pt, rt, pm, rm = [b.to(device) for b in batch]
            out = model(xb, lb)
            peak_band_true.append(pb.cpu().numpy())
            peak_band_pred.append(out["peak_band_logits"].argmax(dim=1).cpu().numpy())
            peak_band_prob.append(torch.softmax(out["peak_band_logits"], dim=1).cpu().numpy())
            runmin_band_true.append(rb.cpu().numpy())
            runmin_band_pred.append(out["runmin_band_logits"].argmax(dim=1).cpu().numpy())
            runmin_band_prob.append(torch.softmax(out["runmin_band_logits"], dim=1).cpu().numpy())
            peak_timing_true.append(pt.cpu().numpy() * 100.0)
            peak_timing_pred.append(out["peak_timing"].cpu().numpy() * 100.0)
            runmin_timing_true.append(rt.cpu().numpy() * 100.0)
            runmin_timing_pred.append(out["runmin_timing"].cpu().numpy() * 100.0)
            peak_mag_true.append(pm.cpu().numpy() * 200.0)
            peak_mag_pred.append(out["peak_mag"].cpu().numpy() * 200.0)
            runmin_mag_true.append(rm.cpu().numpy() * 200.0)
            runmin_mag_pred.append(out["runmin_mag"].cpu().numpy() * 200.0)

    def cat(x): return np.concatenate(x) if x else np.array([])
    peak_band_true = cat(peak_band_true); peak_band_pred = cat(peak_band_pred); peak_band_prob = np.concatenate(peak_band_prob)
    runmin_band_true = cat(runmin_band_true); runmin_band_pred = cat(runmin_band_pred); runmin_band_prob = np.concatenate(runmin_band_prob)
    peak_timing_true = cat(peak_timing_true); peak_timing_pred = cat(peak_timing_pred)
    runmin_timing_true = cat(runmin_timing_true); runmin_timing_pred = cat(runmin_timing_pred)
    peak_mag_true = cat(peak_mag_true); peak_mag_pred = cat(peak_mag_pred)
    runmin_mag_true = cat(runmin_mag_true); runmin_mag_pred = cat(runmin_mag_pred)

    from .metrics import band_metrics, regression_metrics, timing_error
    val_metrics = {
        "peak_band": band_metrics(peak_band_true, peak_band_pred, peak_band_prob),
        "runmin_band": band_metrics(runmin_band_true, runmin_band_pred, runmin_band_prob),
        "peak_timing_mae": timing_error(peak_timing_true, peak_timing_pred),
        "runmin_timing_mae": timing_error(runmin_timing_true, runmin_timing_pred),
        "peak_mag_mae": regression_metrics(peak_mag_true, peak_mag_pred)["mae"],
        "runmin_mag_mae": regression_metrics(runmin_mag_true, runmin_mag_pred)["mae"],
    }
    (out_dir / "metrics.json").write_text(json.dumps(val_metrics, indent=2))

    return {
        "best_epoch": best_epoch,
        "best_val_loss": best_val_loss,
        "n_train": len(train_games),
        "n_val": len(val_games),
        "out_dir": str(out_dir),
        "val_metrics": val_metrics,
    }