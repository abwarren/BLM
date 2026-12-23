from __future__ import annotations
import os, json, math, random, time, sqlite3
from pathlib import Path
from collections import Counter

import numpy as np
from datetime import datetime, timezone
import torch
import torch.nn as nn
from torch.utils.data import TensorDataset, DataLoader

from .config import TCNConfig
from .model import PeakRunMinTCN
from .data import (
    list_games, chronological_split, build_dataset, to_tensors, fit_normalizer,
    FEATURE_COLS, make_sequence, connect,
)
from .metrics import band_metrics, regression_metrics, timing_error, top2_accuracy, expected_calibration_error


def set_seed(seed: int) -> None:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)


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


def make_loader(X, L, labs, batch_size, shuffle):
    ds = TensorDataset(X, L, labs["peak_band"], labs["runmin_band"],
                       labs["peak_timing"], labs["runmin_timing"],
                       labs["peak_mag"], labs["runmin_mag"])
    return DataLoader(ds, batch_size=batch_size, shuffle=shuffle)


def eval_model(model, loader, device):
    model.eval()
    out = {k: [] for k in ["peak_band_true","peak_band_pred","peak_band_prob",
                           "runmin_band_true","runmin_band_pred","runmin_band_prob",
                           "peak_timing_true","peak_timing_pred","runmin_timing_true","runmin_timing_pred",
                           "peak_mag_true","peak_mag_pred","runmin_mag_true","runmin_mag_pred",
                           "peak_band_logits","runmin_band_logits"]}
    with torch.no_grad():
        for batch in loader:
            xb, lb, pb, rb, pt, rt, pm, rm = [b.to(device) for b in batch]
            o = model(xb, lb)
            out["peak_band_true"].append(pb.cpu().numpy())
            out["peak_band_pred"].append(o["peak_band_logits"].argmax(dim=1).cpu().numpy())
            out["peak_band_prob"].append(torch.softmax(o["peak_band_logits"], dim=1).cpu().numpy())
            out["peak_band_logits"].append(o["peak_band_logits"].cpu().numpy())
            out["runmin_band_true"].append(rb.cpu().numpy())
            out["runmin_band_pred"].append(o["runmin_band_logits"].argmax(dim=1).cpu().numpy())
            out["runmin_band_prob"].append(torch.softmax(o["runmin_band_logits"], dim=1).cpu().numpy())
            out["runmin_band_logits"].append(o["runmin_band_logits"].cpu().numpy())
            out["peak_timing_true"].append(pt.cpu().numpy() * 100.0)
            out["peak_timing_pred"].append(o["peak_timing"].cpu().numpy() * 100.0)
            out["runmin_timing_true"].append(rt.cpu().numpy() * 100.0)
            out["runmin_timing_pred"].append(o["runmin_timing"].cpu().numpy() * 100.0)
            out["peak_mag_true"].append(pm.cpu().numpy() * 200.0)
            out["peak_mag_pred"].append(o["peak_mag"].cpu().numpy() * 200.0)
            out["runmin_mag_true"].append(rm.cpu().numpy() * 200.0)
            out["runmin_mag_pred"].append(o["runmin_mag"].cpu().numpy() * 200.0)
    def cat(k):
        if not out[k]: return np.array([])
        return np.concatenate(out[k])
    return {k: cat(k) for k in out}


def metrics_from_eval(ev, prefix):
    m = {}
    for target in ["peak", "runmin"]:
        yt = ev[f"{target}_band_true"].astype(int)
        yp = ev[f"{target}_band_pred"].astype(int)
        pr = ev[f"{target}_band_prob"]
        bm = band_metrics(yt, yp, pr)
        bm["class_distribution_true"] = {str(k): int(v) for k, v in Counter(yt.tolist()).items()}
        bm["class_distribution_pred"] = {str(k): int(v) for k, v in Counter(yp.tolist()).items()}
        m[f"{target}_band"] = bm
        m[f"{target}_timing_mae"] = timing_error(ev[f"{target}_timing_true"], ev[f"{target}_timing_pred"])
        m[f"{target}_mag_mae"] = float(np.mean(np.abs(ev[f"{target}_mag_true"] - ev[f"{target}_mag_pred"]))) if len(ev[f"{target}_mag_true"]) else float('nan')
    m["n"] = int(len(ev["peak_band_true"]))
    return m


def fit_temperature(logits: np.ndarray, y_true: np.ndarray, max_iter: int = 200) -> float:
    # Simple scalar temperature scaling fitted on validation logits.
    if len(y_true) == 0:
        return 1.0
    logits_t = torch.tensor(logits, dtype=torch.float32)
    y_t = torch.tensor(y_true, dtype=torch.long)
    T = torch.nn.Parameter(torch.ones(1))
    opt = torch.optim.LBFGS([T], lr=0.1, max_iter=max_iter)
    nll = nn.CrossEntropyLoss()
    def closure():
        opt.zero_grad()
        loss = nll(logits_t / T.clamp(min=0.05), y_t)
        loss.backward()
        return loss
    try:
        opt.step(closure)
    except Exception:
        pass
    return float(T.detach().clamp(min=0.05, max=10.0).item())


def apply_temperature(logits: np.ndarray, T: float) -> np.ndarray:
    z = logits / max(T, 0.05)
    z = z - z.max(axis=1, keepdims=True)
    e = np.exp(z)
    return e / e.sum(axis=1, keepdims=True)


def run_for_cutoff(cutoff: float, cfg: TCNConfig, split, out_dir: Path, ledger_path: str | None = None):
    t0 = time.time()
    cutoff_dir = out_dir / f"cutoff_{int(cutoff*100)}"
    cutoff_dir.mkdir(parents=True, exist_ok=True)

    train_raw, train_labels, train_games = build_dataset(
        cfg.db_path, split.train, cutoff, cfg.max_seq_len, cfg.min_valid_rows)
    val_raw, val_labels, val_games = build_dataset(
        cfg.db_path, split.val, cutoff, cfg.max_seq_len, cfg.min_valid_rows)
    if not train_raw or not val_raw:
        return {"cutoff": cutoff, "error": "insufficient data", "n_train": len(train_raw) if train_raw else 0, "n_val": len(val_raw) if val_raw else 0}

    mean, std = fit_normalizer(train_raw)
    X_train, len_train, lab_train = to_tensors(train_raw, train_labels, mean, std, cfg.max_seq_len)
    X_val, len_val, lab_val = to_tensors(val_raw, val_labels, mean, std, cfg.max_seq_len)

    in_channels = X_train.shape[1]
    model = PeakRunMinTCN(in_channels, cfg)
    device = torch.device("cpu")
    model.to(device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=cfg.lr, weight_decay=cfg.weight_decay)
    train_loader = make_loader(X_train, len_train, lab_train, cfg.batch_size, True)
    val_loader = make_loader(X_val, len_val, lab_val, cfg.batch_size, False)

    best_val = float("inf"); best_state = None; best_epoch = 0; patience = 0
    history = []
    for epoch in range(1, cfg.epochs + 1):
        model.train()
        tr_loss = 0.0; ntr = 0
        for batch in train_loader:
            xb, lb, pb, rb, pt, rt, pm, rm = [b.to(device) for b in batch]
            optimizer.zero_grad()
            o = model(xb, lb)
            labels = {"peak_band": pb, "runmin_band": rb, "peak_timing": pt, "runmin_timing": rt, "peak_mag": pm, "runmin_mag": rm}
            loss = compute_loss(o, labels, cfg, device)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), cfg.grad_clip)
            optimizer.step()
            tr_loss += loss.item() * xb.size(0); ntr += xb.size(0)
        tr_loss /= max(ntr,1)
        model.eval(); va_loss=0.0; nva=0
        with torch.no_grad():
            for batch in val_loader:
                xb, lb, pb, rb, pt, rt, pm, rm = [b.to(device) for b in batch]
                o = model(xb, lb)
                labels = {"peak_band": pb, "runmin_band": rb, "peak_timing": pt, "runmin_timing": rt, "peak_mag": pm, "runmin_mag": rm}
                loss = compute_loss(o, labels, cfg, device)
                va_loss += loss.item() * xb.size(0); nva += xb.size(0)
        va_loss /= max(nva,1)
        history.append({"epoch": epoch, "train_loss": tr_loss, "val_loss": va_loss})
        print(f"cutoff {int(cutoff*100)} epoch {epoch} train={tr_loss:.4f} val={va_loss:.4f}", flush=True)
        if va_loss < best_val:
            best_val = va_loss; best_epoch = epoch; patience = 0
            best_state = {k: v.cpu().clone() for k, v in model.state_dict().items()}
        else:
            patience += 1
            if patience >= cfg.patience:
                break

    model.load_state_dict(best_state)
    ev = eval_model(model, val_loader, device)
    raw_metrics = metrics_from_eval(ev, "val")

    if ledger_path:
        ts = datetime.now(timezone.utc).isoformat()
        mv = f"tcn-multistage-{cfg.max_games}g-{cfg.epochs}ep-c{int(cutoff*100)}"
        rows = []
        for i, gid in enumerate(val_games):
            for target in ("peak", "runmin"):
                yb = int(ev[f"{target}_band_true"][i]); pb = int(ev[f"{target}_band_pred"][i])
                rows.append({
                    "game_id": str(gid), "prediction_ts": ts, "cutoff_pct": cutoff*100.0,
                    "model_version": mv, "target": target,
                    "band_probs": [float(x) for x in ev[f"{target}_band_prob"][i].tolist()],
                    "predicted_band": pb, "predicted_timing": float(ev[f"{target}_timing_pred"][i]),
                    "predicted_magnitude": float(ev[f"{target}_mag_pred"][i]),
                    "actual_band": yb, "actual_timing": float(ev[f"{target}_timing_true"][i]),
                    "actual_magnitude": float(ev[f"{target}_mag_true"][i]),
                    "band_correct": int(pb == yb),
                    "timing_error": float(abs(ev[f"{target}_timing_pred"][i]-ev[f"{target}_timing_true"][i])),
                    "magnitude_error": float(abs(ev[f"{target}_mag_pred"][i]-ev[f"{target}_mag_true"][i])),
                })
        write_prediction_ledger(ledger_path, rows)
        print(f"wrote {len(rows)} ledger rows to {ledger_path}", flush=True)

    cal = {}
    for target in ["peak", "runmin"]:
        logits = ev[f"{target}_band_logits"]
        y = ev[f"{target}_band_true"].astype(int)
        T = fit_temperature(logits, y)
        prob_cal = apply_temperature(logits, T)
        pred_cal = prob_cal.argmax(axis=1)
        bm_cal = band_metrics(y, pred_cal, prob_cal)
        cal[target] = {
            "temperature": T,
            "before": {"brier": raw_metrics[f"{target}_band"]["brier"], "log_loss": raw_metrics[f"{target}_band"]["log_loss"], "ece": raw_metrics[f"{target}_band"]["ece"]},
            "after": {"brier": bm_cal["brier"], "log_loss": bm_cal["log_loss"], "ece": bm_cal["ece"], "accuracy": bm_cal["accuracy"], "macro_f1": bm_cal["macro_f1"]},
        }
    torch.save({"model_state_dict": best_state, "config": cfg.to_dict(), "cutoff": cutoff,
                "mean": mean, "std": std, "best_epoch": best_epoch, "best_val": best_val}, cutoff_dir / "best_checkpoint.pt")
    (cutoff_dir / "history.json").write_text(json.dumps(history, indent=2))
    (cutoff_dir / "metrics_raw.json").write_text(json.dumps(raw_metrics, indent=2))
    (cutoff_dir / "calibration.json").write_text(json.dumps(cal, indent=2))
    (cutoff_dir / "split.json").write_text(json.dumps({"n_train": len(train_games), "n_val": len(val_games),
        "train_games_sample": train_games[:5], "val_games_sample": val_games[:5]}, indent=2))

    return {
        "cutoff": cutoff,
        "n_train": len(train_games),
        "n_val": len(val_games),
        "best_epoch": best_epoch,
        "best_val_loss": best_val,
        "raw": raw_metrics,
        "calibration": cal,
        "seconds": round(time.time() - t0, 2),
    }


def flatten_sequences_for_baseline(seqs_raw, labels):
    X = []
    y_peak = []
    y_runmin = []
    y_peak_t = []
    y_runmin_t = []
    y_peak_m = []
    y_runmin_m = []
    for seq, lab in zip(seqs_raw, labels):
        last = seq[-1]
        mean = seq.mean(axis=0)
        std = seq.std(axis=0)
        mn = np.nanmin(seq, axis=0)
        mx = np.nanmax(seq, axis=0)
        feat = np.nan_to_num(np.concatenate([last, mean, std, mn, mx]), nan=0.0, posinf=0.0, neginf=0.0)
        X.append(feat)
        y_peak.append(lab["peak_band"])
        y_runmin.append(lab["runmin_band"])
        y_peak_t.append(lab["peak_progress"])
        y_runmin_t.append(lab["runmin_progress"])
        y_peak_m.append(lab["peak_value"])
        y_runmin_m.append(lab["runmin_value"])
    return (np.array(X, dtype=np.float32),
            np.array(y_peak), np.array(y_runmin),
            np.array(y_peak_t, dtype=np.float32), np.array(y_runmin_t, dtype=np.float32),
            np.array(y_peak_m, dtype=np.float32), np.array(y_runmin_m, dtype=np.float32))


def run_baselines_for_cutoff(cutoff, cfg, split):
    train_raw, train_labels, _ = build_dataset(cfg.db_path, split.train, cutoff, cfg.max_seq_len, cfg.min_valid_rows)
    val_raw, val_labels, _ = build_dataset(cfg.db_path, split.val, cutoff, cfg.max_seq_len, cfg.min_valid_rows)
    if not train_raw or not val_raw:
        return {"cutoff": cutoff, "error": "insufficient data"}
    Xtr, ytr_p, ytr_r, ytr_pt, ytr_rt, ytr_pm, ytr_rm = flatten_sequences_for_baseline(train_raw, train_labels)
    Xva, yva_p, yva_r, yva_pt, yva_rt, yva_pm, yva_rm = flatten_sequences_for_baseline(val_raw, val_labels)

    res = {"cutoff": cutoff, "n_train": int(len(Xtr)), "n_val": int(len(Xva))}
    # LightGBM band classifiers
    import lightgbm as lgb
    import xgboost as xgb
    for name, ytr, yva, key in [("lgb_peak", ytr_p, yva_p, "peak_band"), ("lgb_runmin", ytr_r, yva_r, "runmin_band")]:
        params = {"objective": "multiclass", "num_class": 10, "metric": "multi_logloss", "verbose": -1, "seed": 42}
        model = lgb.train(params, lgb.Dataset(Xtr, label=ytr), num_boost_round=200,
                          valid_sets=[lgb.Dataset(Xva, label=yva)], callbacks=[lgb.early_stopping(20, verbose=False), lgb.log_evaluation(0)])
        prob = model.predict(Xva)
        pred = prob.argmax(axis=1)
        res[name] = band_metrics(yva.astype(int), pred.astype(int), prob)
        res[name]["class_distribution_true"] = {str(k): int(v) for k, v in Counter(yva.astype(int).tolist()).items()}
    for name, ytr, yva, key in [("xgb_peak", ytr_p, yva_p, "peak_band"), ("xgb_runmin", ytr_r, yva_r, "runmin_band")]:
        params = {"objective": "multi:softprob", "num_class": 10, "eval_metric": "mlogloss", "seed": 42, "tree_method": "hist"}
        dtr = xgb.DMatrix(Xtr, label=ytr); dva = xgb.DMatrix(Xva, label=yva)
        model = xgb.train(params, dtr, num_boost_round=200, evals=[(dva, "val")], early_stopping_rounds=20, verbose_eval=False)
        prob = model.predict(dva)
        pred = prob.argmax(axis=1)
        res[name] = band_metrics(yva.astype(int), pred.astype(int), prob)
        res[name]["class_distribution_true"] = {str(k): int(v) for k, v in Counter(yva.astype(int).tolist()).items()}

    # Timing/magnitude baselines with LGBM regressor
    def reg(name, ytr, yva):
        params = {"objective": "regression", "metric": "mae", "verbose": -1, "seed": 42}
        model = lgb.train(params, lgb.Dataset(Xtr, label=ytr), num_boost_round=200,
                          valid_sets=[lgb.Dataset(Xva, label=yva)], callbacks=[lgb.early_stopping(20, verbose=False), lgb.log_evaluation(0)])
        pred = model.predict(Xva)
        return float(np.mean(np.abs(yva - pred)))
    res["lgb_peak_timing_mae"] = reg("pt", ytr_pt, yva_pt)
    res["lgb_runmin_timing_mae"] = reg("rt", ytr_rt, yva_rt)
    res["lgb_peak_mag_mae"] = reg("pm", ytr_pm, yva_pm)
    res["lgb_runmin_mag_mae"] = reg("rm", ytr_rm, yva_rm)

    def xreg(name, ytr, yva):
        params = {"objective": "reg:squarederror", "eval_metric": "mae", "seed": 42, "tree_method": "hist"}
        dtr = xgb.DMatrix(Xtr, label=ytr); dva = xgb.DMatrix(Xva, label=yva)
        model = xgb.train(params, dtr, num_boost_round=200, evals=[(dva, "val")], early_stopping_rounds=20, verbose_eval=False)
        pred = model.predict(dva)
        return float(np.mean(np.abs(yva - pred)))
    res["xgb_peak_timing_mae"] = xreg("pt", ytr_pt, yva_pt)
    res["xgb_runmin_timing_mae"] = xreg("rt", ytr_rt, yva_rt)
    res["xgb_peak_mag_mae"] = xreg("pm", ytr_pm, yva_pm)
    res["xgb_runmin_mag_mae"] = xreg("rm", ytr_rm, yva_rm)
    return res


def write_prediction_ledger(db_path_out: str, rows: list[dict]):
    conn = sqlite3.connect(db_path_out)
    conn.execute("""
    CREATE TABLE IF NOT EXISTS prediction_ledger (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        game_id TEXT,
        prediction_ts TEXT,
        cutoff_pct REAL,
        model_version TEXT,
        target TEXT,
        band_probs_json TEXT,
        predicted_band INTEGER,
        predicted_timing REAL,
        predicted_magnitude REAL,
        actual_band INTEGER,
        actual_timing REAL,
        actual_magnitude REAL,
        band_correct INTEGER,
        timing_error REAL,
        magnitude_error REAL
    )
    """)
    for r in rows:
        conn.execute("""
        INSERT INTO prediction_ledger
        (game_id,prediction_ts,cutoff_pct,model_version,target,band_probs_json,predicted_band,predicted_timing,predicted_magnitude,
         actual_band,actual_timing,actual_magnitude,band_correct,timing_error,magnitude_error)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, (r.get("game_id"), r.get("prediction_ts"), r.get("cutoff_pct"), r.get("model_version"), r.get("target"),
               json.dumps(r.get("band_probs")), r.get("predicted_band"), r.get("predicted_timing"), r.get("predicted_magnitude"),
               r.get("actual_band"), r.get("actual_timing"), r.get("actual_magnitude"),
               r.get("band_correct"), r.get("timing_error"), r.get("magnitude_error")))
    conn.commit()
    conn.close()


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="/srv/blm/data/live/blm_metrics_clean.db")
    ap.add_argument("--out", default="/home/ubuntu/blm/ml/tcn/runs/multistage")
    ap.add_argument("--max-games", type=int, default=3000)
    ap.add_argument("--epochs", type=int, default=8)
    ap.add_argument("--batch-size", type=int, default=64)
    ap.add_argument("--cutoffs", default="0.1,0.3,0.5,0.7,0.9")
    ap.add_argument("--max-seq-len", type=int, default=64)
    ap.add_argument("--ledger", default=None)
    args = ap.parse_args()

    cutoffs = [float(x) for x in args.cutoffs.split(",")]
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    cfg = TCNConfig(
        db_path=args.db,
        out_dir=str(out_dir),
        max_games=args.max_games,
        epochs=args.epochs,
        batch_size=args.batch_size,
        max_seq_len=args.max_seq_len,
        patience=3,
    )
    set_seed(cfg.seed)

    games_df = list_games(cfg.db_path)
    if cfg.max_games:
        games_df = games_df.head(cfg.max_games)
    game_ids = games_df["source_game_id"].tolist()
    first_seen = dict(zip(games_df["source_game_id"], games_df["first_seen_at"]))
    split = chronological_split(game_ids, first_seen, (0.7, 0.15, 0.15))
    (out_dir / "split_summary.json").write_text(json.dumps({
        "n_total": len(game_ids), "n_train": len(split.train), "n_val": len(split.val), "n_test": len(split.test),
        "train_range": [split.train[0], split.train[-1]] if split.train else [],
        "val_range": [split.val[0], split.val[-1]] if split.val else [],
        "test_range": [split.test[0], split.test[-1]] if split.test else [],
        "note": "Chronological split by first_seen_at. Test set not used in this run."
    }, indent=2))

    ledger_path = args.ledger or str(out_dir / "prediction_ledger.db")
    all_results = {"config": cfg.to_dict(), "cutoffs": {}, "ledger": ledger_path}
    baseline_results = {}
    for cutoff in cutoffs:
        print(f"\n=== CUTOFF {int(cutoff*100)}% ===", flush=True)
        r = run_for_cutoff(cutoff, cfg, split, out_dir, ledger_path)
        all_results["cutoffs"][str(cutoff)] = r
        print(f"Baselines for cutoff {cutoff}", flush=True)
        b = run_baselines_for_cutoff(cutoff, cfg, split)
        baseline_results[str(cutoff)] = b
        (out_dir / f"cutoff_{int(cutoff*100)}_baselines.json").write_text(json.dumps(b, indent=2))

    all_results["baselines"] = baseline_results
    (out_dir / "multistage_results.json").write_text(json.dumps(all_results, indent=2))

    # Simple markdown report
    lines = []
    lines.append("# Multi-stage TCN/GBDT comparison")
    lines.append("")
    lines.append(f"Games: {len(game_ids)} (train {len(split.train)}, val {len(split.val)}, test {len(split.test)} untouched)")
    lines.append(f"Cutoffs: {cutoffs}")
    lines.append("")
    for cutoff in cutoffs:
        k = str(cutoff)
        r = all_results["cutoffs"].get(k, {})
        b = baseline_results.get(k, {})
        lines.append(f"## Cutoff {int(cutoff*100)}%")
        if "error" in r:
            lines.append(f"TCN error: {r['error']}")
            continue
        raw = r["raw"]
        lines.append(f"Samples: train={r['n_train']} val={r['n_val']}")
        lines.append("")
        lines.append("| Model | Peak F1 | Peak Acc | Peak Top2 | Peak Brier | Peak LogLoss | Peak ECE | RunMin F1 | RunMin Acc | RunMin Top2 | RunMin Brier | RunMin LogLoss | RunMin ECE | Peak Time MAE | RunMin Time MAE | Peak Mag MAE | RunMin Mag MAE |")
        lines.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
        def fmt(m, key, field):
            try: return f"{m[key][field]:.4f}"
            except: return "na"
        lines.append(f"| TCN (raw) | {fmt(raw,'peak_band','macro_f1')} | {fmt(raw,'peak_band','accuracy')} | {fmt(raw,'peak_band','top2_accuracy')} | {fmt(raw,'peak_band','brier')} | {fmt(raw,'peak_band','log_loss')} | {fmt(raw,'peak_band','ece')} | {fmt(raw,'runmin_band','macro_f1')} | {fmt(raw,'runmin_band','accuracy')} | {fmt(raw,'runmin_band','top2_accuracy')} | {fmt(raw,'runmin_band','brier')} | {fmt(raw,'runmin_band','log_loss')} | {fmt(raw,'runmin_band','ece')} | {raw.get('peak_timing_mae',float('nan')):.3f} | {raw.get('runmin_timing_mae',float('nan')):.3f} | {raw.get('peak_mag_mae',float('nan')):.3f} | {raw.get('runmin_mag_mae',float('nan')):.3f} |")
        # calibrated
        cal = r.get("calibration", {})
        if cal:
            pb = cal["peak"]["after"]
            rb = cal["runmin"]["after"]
            lines.append(f"| TCN (temp-scaled) | {pb.get('macro_f1',float('nan')):.4f} | {pb.get('accuracy',float('nan')):.4f} | na | {pb.get('brier',float('nan')):.4f} | {pb.get('log_loss',float('nan')):.4f} | {pb.get('ece',float('nan')):.4f} | {rb.get('macro_f1',float('nan')):.4f} | {rb.get('accuracy',float('nan')):.4f} | na | {rb.get('brier',float('nan')):.4f} | {rb.get('log_loss',float('nan')):.4f} | {rb.get('ece',float('nan')):.4f} | {raw.get('peak_timing_mae',float('nan')):.3f} | {raw.get('runmin_timing_mae',float('nan')):.3f} | {raw.get('peak_mag_mae',float('nan')):.3f} | {raw.get('runmin_mag_mae',float('nan')):.3f} |")
        if b and 'error' not in b:
            lines.append(f"| LightGBM | {fmt(b,'lgb_peak','macro_f1')} | {fmt(b,'lgb_peak','accuracy')} | {fmt(b,'lgb_peak','top2_accuracy')} | {fmt(b,'lgb_peak','brier')} | {fmt(b,'lgb_peak','log_loss')} | {fmt(b,'lgb_peak','ece')} | {fmt(b,'lgb_runmin','macro_f1')} | {fmt(b,'lgb_runmin','accuracy')} | {fmt(b,'lgb_runmin','top2_accuracy')} | {fmt(b,'lgb_runmin','brier')} | {fmt(b,'lgb_runmin','log_loss')} | {fmt(b,'lgb_runmin','ece')} | {b.get('lgb_peak_timing_mae',float('nan')):.3f} | {b.get('lgb_runmin_timing_mae',float('nan')):.3f} | {b.get('lgb_peak_mag_mae',float('nan')):.3f} | {b.get('lgb_runmin_mag_mae',float('nan')):.3f} |")
            lines.append(f"| XGBoost | {fmt(b,'xgb_peak','macro_f1')} | {fmt(b,'xgb_peak','accuracy')} | {fmt(b,'xgb_peak','top2_accuracy')} | {fmt(b,'xgb_peak','brier')} | {fmt(b,'xgb_peak','log_loss')} | {fmt(b,'xgb_peak','ece')} | {fmt(b,'xgb_runmin','macro_f1')} | {fmt(b,'xgb_runmin','accuracy')} | {fmt(b,'xgb_runmin','top2_accuracy')} | {fmt(b,'xgb_runmin','brier')} | {fmt(b,'xgb_runmin','log_loss')} | {fmt(b,'xgb_runmin','ece')} | {b.get('xgb_peak_timing_mae',float('nan')):.3f} | {b.get('xgb_runmin_timing_mae',float('nan')):.3f} | {b.get('xgb_peak_mag_mae',float('nan')):.3f} | {b.get('xgb_runmin_mag_mae',float('nan')):.3f} |")
        lines.append("")
        # class distribution
        lines.append(f"Peak class distribution (true): {raw['peak_band'].get('class_distribution_true',{})}")
        lines.append(f"RunMin class distribution (true): {raw['runmin_band'].get('class_distribution_true',{})}")
        lines.append("")

    (out_dir / "comparison.md").write_text("\n".join(lines))
    print(f"Wrote {out_dir / 'comparison.md'}", flush=True)


if __name__ == "__main__":
    main()
