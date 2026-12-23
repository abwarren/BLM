from __future__ import annotations

import numpy as np
from sklearn.metrics import accuracy_score, f1_score


def flatten_sequences(seqs, labels):
    # Use last timestep + mean/std of each feature as tabular features.
    X = []
    y_peak = []
    y_runmin = []
    for seq, lab in zip(seqs, labels):
        last = seq[-1]
        mean = seq.mean(axis=0)
        std = seq.std(axis=0)
        feat = np.concatenate([last, mean, std])
        X.append(feat)
        y_peak.append(lab["peak_band"])
        y_runmin.append(lab["runmin_band"])
    return np.array(X, dtype=np.float32), np.array(y_peak), np.array(y_runmin)


def train_lightgbm_baseline(X_train, y_train, X_val, y_val):
    import lightgbm as lgb
    params = {"objective": "multiclass", "num_class": 10, "metric": "multi_logloss",
              "verbose": -1, "seed": 42}
    dtrain = lgb.Dataset(X_train, label=y_train)
    dval = lgb.Dataset(X_val, label=y_val, reference=dtrain)
    model = lgb.train(params, dtrain, num_boost_round=200, valid_sets=[dval],
                      callbacks=[lgb.early_stopping(20), lgb.log_evaluation(0)])
    prob = model.predict(X_val)
    pred = prob.argmax(axis=1)
    return model, {
        "accuracy": float(accuracy_score(y_val, pred)),
        "macro_f1": float(f1_score(y_val, pred, average="macro", zero_division=0)),
    }


def train_xgboost_baseline(X_train, y_train, X_val, y_val):
    import xgboost as xgb
    dtrain = xgb.DMatrix(X_train, label=y_train)
    dval = xgb.DMatrix(X_val, label=y_val)
    params = {"objective": "multi:softprob", "num_class": 10, "eval_metric": "mlogloss",
              "seed": 42, "tree_method": "hist"}
    model = xgb.train(params, dtrain, num_boost_round=200,
                      evals=[(dval, "val")], early_stopping_rounds=20, verbose_eval=False)
    prob = model.predict(dval)
    pred = prob.argmax(axis=1)
    return model, {
        "accuracy": float(accuracy_score(y_val, pred)),
        "macro_f1": float(f1_score(y_val, pred, average="macro", zero_division=0)),
    }