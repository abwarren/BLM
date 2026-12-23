import numpy as np
from ml.tcn.metrics import band_metrics, top2_accuracy, expected_calibration_error


def test_band_metrics_shape():
    y_true = np.array([0,1,2,3,4])
    y_pred = np.array([0,1,2,2,4])
    prob = np.zeros((5,10))
    for i,p in enumerate(y_pred):
        prob[i,p]=0.8
        prob[i,(p+1)%10]=0.2
    m = band_metrics(y_true, y_pred, prob)
    assert 0 <= m['accuracy'] <= 1
    assert 0 <= m['top2_accuracy'] <= 1
    assert m['brier'] >= 0
    assert 'ece' in m


def test_ece_perfect():
    y_true = np.array([0,1,2])
    prob = np.zeros((3,10))
    prob[0,0]=1.0; prob[1,1]=1.0; prob[2,2]=1.0
    e = expected_calibration_error(y_true, prob)
    assert e < 1e-6
