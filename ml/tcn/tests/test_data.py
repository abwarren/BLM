import numpy as np

from ml.tcn.data import list_games, chronological_split, build_dataset


def test_build_dataset_small():
    db = "/srv/blm/data/live/blm_metrics_clean.db"
    gdf = list_games(db).head(40)
    ids = gdf["source_game_id"].tolist()
    first_seen = dict(zip(gdf["source_game_id"], gdf["first_seen_at"]))
    split = chronological_split(ids, first_seen, (0.7, 0.15, 0.15))
    seqs, labels, games = build_dataset(db, split.train, 0.5, 32, 3)
    assert len(seqs) > 0
    assert len(seqs) == len(labels) == len(games)
    assert seqs[0].shape[1] == 17