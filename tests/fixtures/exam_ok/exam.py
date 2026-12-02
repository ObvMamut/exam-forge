"""Fictional TEST101 exam: commute times of 40 students (fixture for ``forge verify``)."""

from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

SEED = 7


def build(out: Path) -> dict[str, object]:
    rng = np.random.default_rng(SEED)
    duree = np.round(rng.normal(loc=24, scale=6, size=40), 1)
    n = len(duree)
    df = pd.DataFrame({"mode": np.where(np.arange(n) % 2 == 0, "bus", "vélo"), "duree": duree})
    moyenne = float(duree.mean())
    ecart_type = float(duree.std(ddof=1))
    z = 1.96
    marge = z * ecart_type / np.sqrt(n)

    figures = Path(out) / "figures"
    figures.mkdir(parents=True, exist_ok=True)
    fig, ax = plt.subplots(figsize=(5, 3))
    ax.hist(duree, bins=8, color="0.6", edgecolor="black")
    ax.set_xlabel("durée du trajet (min)")
    ax.set_ylabel("effectif")
    fig.tight_layout()
    fig.savefig(figures / "fig1.pdf")
    plt.close(fig)

    return {
        "n": n,
        "duree": duree,
        "df": df,
        "moyenne": moyenne,
        "ecart_type": ecart_type,
        "z": z,
        "niveau": 95,  # constants the statement sets, printed from v
        "seuil": 20,
        "ic_bas": moyenne - marge,
        "ic_haut": moyenne + marge,
    }
