import numpy as np
import pandas as pd
from sklearn.metrics import brier_score_loss, log_loss, roc_auc_score


def probability_metrics(y, p, sessions=None):
    y, p = np.asarray(y), np.asarray(p)
    bins = np.minimum((p * 10).astype(int), 9)
    reliability = []
    ece = 0.
    for b in range(10):
        mask = bins == b
        if not mask.any():
            continue
        q, observed = float(p[mask].mean()), float(y[mask].mean())
        n = int(mask.sum())
        ece += n / len(y) * abs(q - observed)
        reliability.append(dict(bin=b, count=n, predicted=q, observed=observed,
                                sessions=int(pd.Series(np.asarray(sessions)[mask]).nunique()) if sessions is not None else None))
    return dict(samples=len(y), event_frequency=float(y.mean()), mean_probability=float(p.mean()),
                brier=float(brier_score_loss(y, p)), log_loss=float(log_loss(y, p, labels=[0, 1])),
                auc=float(roc_auc_score(y, p)) if len(np.unique(y)) == 2 else None,
                accuracy_at_half=float(((p >= .5) == y).mean()), ece_10_bins=float(ece),
                reliability=reliability)


def session_bootstrap_difference(y, p, reference, sessions, seed, iterations=500):
    f = pd.DataFrame(dict(session=np.asarray(sessions), difference=(np.asarray(y)-p)**2 - (np.asarray(y)-reference)**2))
    groups = f.groupby('session').difference.agg(['sum', 'count']).to_numpy()
    rng, out = np.random.default_rng(seed), []
    for _ in range(iterations):
        sampled = groups[rng.integers(0, len(groups), len(groups))]
        out.append(sampled[:, 0].sum() / sampled[:, 1].sum())
    return dict(metric='Brier(model) - Brier(training_prior); negative favors model',
                mean=float(f.difference.mean()), ci95=[float(v) for v in np.quantile(out, [.025, .975])],
                resampling='whole sessions jointly across assets; adjacent sessions may still be dependent',
                sessions=len(groups), bootstrap_samples=iterations)