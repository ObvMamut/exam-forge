"""Exercice 1 : délais de livraison de deux coursiers (exemple du skill exam)."""

from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

SEED = 4821  # must equal `seed` in spec.yaml


def build(out: Path) -> dict[str, object]:
    rng = np.random.default_rng(SEED)
    limit = 45  # a constant the statement gives
    a = np.round(rng.normal(38, 6, size=60))  # whole minutes
    a[[5, 17]] = limit  # planted ties: `>` and `>=` must give different answers on the exam data
    b = np.round(rng.gamma(9, 4.6, size=45))
    df = pd.DataFrame({"coursier": ["A"] * len(a) + ["B"] * len(b), "minutes": np.concatenate([a, b])})

    figures = Path(out) / "figures"
    figures.mkdir(parents=True, exist_ok=True)
    fig, ax = plt.subplots(figsize=(6, 2.6))
    ax.boxplot([a, b], tick_labels=["A", "B"], orientation="horizontal", widths=0.5,
               medianprops={"color": "black"})
    ax.set_xlabel("durée de livraison (min)")
    ax.set_ylabel("coursier")
    fig.tight_layout()
    fig.savefig(figures / "fig1.pdf")  # rewritten by every build: verify checks it
    plt.close(fig)

    q_a, q_b = np.quantile(a, [0.25, 0.75]), np.quantile(b, [0.25, 0.75])
    return {
        "df": df,
        "a": a,
        "b": b,
        "limit": limit,
        "n_a": len(a),
        "n_b": len(b),
        "sum_a": int(a.sum()),  # givens printed in the prompt: exact integers
        "sumsq_a": int((a**2).sum()),
        "mean_a": float(a.mean()),
        "var_a": float(a.var(ddof=1)),
        "sd_a": float(a.std(ddof=1)),
        "late_a": float(np.mean(a > limit)),
        "iqr_a": float(q_a[1] - q_a[0]),
        "iqr_b": float(q_b[1] - q_b[0]),
        "rows": df.iloc[[0, 1, len(a), len(a) + 1]].to_dict("records"),  # the table in the statement
    }
