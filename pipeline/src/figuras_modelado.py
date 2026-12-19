"""Figuras del modelado (PNG para modelado.qmd), con el estilo de las figuras de E2.

Un solo eje vertical por gráfico, título que enuncia lo que muestra y la identidad
nunca solo en el color (etiquetas directas y marcadores distintos).
"""

import matplotlib.pyplot as plt
import numpy as np
from eda.figuras import (  # también aplica el estilo común
    AMARILLO,
    AQUA,
    AZUL,
    NARANJA,
    TEXTO_2,
)
from matplotlib.ticker import PercentFormatter

from .config import RAIZ

COLORES = {
    "trivial (azar)": TEXTO_2,
    "mayor importe": AMARILLO,
    "boosting, orden por probabilidad": AZUL,
    "boosting, orden por pérdida esperada": NARANJA,
}
MARCADORES = {
    "trivial (azar)": "o",
    "mayor importe": "s",
    "boosting, orden por probabilidad": "^",
    "boosting, orden por pérdida esperada": "D",
}
NOMBRE_PARTICION = {
    "entrenamiento": "Entrenamiento",
    "validacion": "Validación",
    "prueba": "Prueba",
}


def _guardar(fig, cfg: dict, nombre: str, log) -> None:
    carpeta = (RAIZ / cfg["modelado"]["figuras"]).resolve()
    carpeta.mkdir(parents=True, exist_ok=True)
    fig.savefig(carpeta / f"{nombre}.png", dpi=150, bbox_inches="tight")
    plt.close(fig)
    log.info("  -> %s.png", nombre)


def m01_clases(clases, cfg, log) -> None:
    """Tasa de fraude por partición, con el número de compras y fraudes en cada barra."""
    fig, ax = plt.subplots(figsize=(7, 3.8))
    x = np.arange(len(clases))
    ax.bar(
        x, clases["tasa_fraude"], color=[AZUL, AQUA, TEXTO_2][: len(clases)], width=0.55
    )
    for i, f in clases.iterrows():
        ax.annotate(
            f"{f['tasa_fraude']:.2%}\n{int(f['fraudes']):,} de {int(f['compras']):,}",
            (i, f["tasa_fraude"]),
            xytext=(0, 4),
            textcoords="offset points",
            ha="center",
            fontsize=9,
        )
    ax.set_xticks(x, [NOMBRE_PARTICION.get(p, p) for p in clases["particion"]])
    ax.yaxis.set_major_formatter(PercentFormatter(1, decimals=1))
    ax.set_ylim(0, clases["tasa_fraude"].max() * 1.35)
    ax.set_ylabel("Compras fraudulentas (%)")
    ax.set_title(
        f"Entre {clases['tasa_fraude'].min():.1%} y {clases['tasa_fraude'].max():.1%} de fraude en cada partición"
    )
    _guardar(fig, cfg, "m01_clases", log)


def m02_tramo(res, cfg, log) -> None:
    """Monto cubierto y aciertos en el tramo diario, media ± DE de los bloques de validación."""
    mt = cfg["medidas_tecnicas"]
    nombres = list(res["comparacion"])
    fig, ejes = plt.subplots(1, 2, figsize=(11, 4.4))
    paneles = [
        (
            "monto_cubierto",
            "Monto defraudado cubierto por el tramo",
            PercentFormatter(1),
            [
                (mt["monto_cubierto_piso"], "Piso de E2 (mayor importe)"),
                (mt["monto_cubierto_meta"], "Meta de trabajo"),
            ],
        ),
        (
            "veces_azar",
            "Aciertos en el tramo (veces la tasa de fraude)",
            None,
            [(1.0, "Azar"), (mt["aciertos_sobre_azar_meta"], "Meta provisional")],
        ),
    ]
    for ax, (medida, titulo, formato, lineas) in zip(ejes, paneles):
        medias = [res["comparacion"][n][medida]["media"] for n in nombres]
        des = [res["comparacion"][n][medida]["de"] for n in nombres]
        y = np.arange(len(nombres))[::-1]
        for yi, n, m, d in zip(y, nombres, medias, des):
            ax.errorbar(
                m,
                yi,
                xerr=d,
                fmt=MARCADORES[n],
                color=COLORES[n],
                capsize=4,
                markersize=8,
            )
            ax.annotate(
                f"{m:.1%}" if formato else f"{m:.2f}",
                (m, yi),
                xytext=(0, 9),
                textcoords="offset points",
                ha="center",
                fontsize=8,
            )
        for j, (valor, etiqueta) in enumerate(lineas):
            ax.axvline(valor, color=TEXTO_2, linestyle="--", linewidth=1)
            ax.annotate(
                etiqueta,
                (valor, y.max() + 0.35 + 0.25 * j),
                xytext=(3, 0),
                textcoords="offset points",
                ha="left",
                fontsize=7,
                color=TEXTO_2,
            )
        ax.set_yticks(y, nombres if ax is ejes[0] else [""] * len(nombres))
        ax.set_ylim(-0.6, len(nombres) + 0.1)
        if formato:
            ax.xaxis.set_major_formatter(formato)
        ax.set_xlim(left=0)
        ax.set_title(titulo, fontsize=10)
    fig.suptitle(
        "Monto cubierto y aciertos del tramo diario en validación (media ± DE de 5 bloques de 6 días)",
        fontweight="bold",
    )
    _guardar(fig, cfg, "m02_tramo_validacion", log)


def m03_capacidad(res, cfg, log) -> None:
    """Monto cubierto según la capacidad de revisión (efecto de mover el umbral)."""
    cap = res["capacidad"]
    fig, ax = plt.subplots(figsize=(8, 4.4))
    for n, g in cap.groupby("modelo", sort=False):
        ax.plot(
            g["capacidad"],
            g["monto_cubierto"],
            marker=MARCADORES[n],
            color=COLORES[n],
            label=n,
        )
    ax.axvline(cfg["tramo_revisado"], color=TEXTO_2, linestyle="--", linewidth=1)
    ax.annotate(
        "Capacidad actual: 300 de 40,000 (0.75 %)",
        (cfg["tramo_revisado"], ax.get_ylim()[1]),
        xytext=(4, -12),
        textcoords="offset points",
        fontsize=8,
        color=TEXTO_2,
    )
    ax.xaxis.set_major_formatter(PercentFormatter(1, decimals=2))
    ax.yaxis.set_major_formatter(PercentFormatter(1))
    ax.set_xlabel("Capacidad de revisión (% de las compras de cada día)")
    ax.set_ylabel("Monto defraudado cubierto (validación)")
    ax.legend(loc="upper left", fontsize=8)
    ax.set_title("Cuánto monto cubre cada orden si la capacidad baja o sube")
    _guardar(fig, cfg, "m03_capacidad", log)


def m04_friccion(res, cfg, log) -> None:
    """Quién recibe las revisiones: fraudes, legítimas de importe alto y legítimas del resto."""
    f = res["friccion"].iloc[::-1].reset_index(drop=True)
    corte = res["corte_importe_alto"]
    partes = [
        ("fraudes_revisados", "Fraude", NARANJA),
        (
            "legitimas_revisadas_importe_alto",
            f"Legítima, importe alto (> {corte:,.0f} USD)",
            AZUL,
        ),
        ("legitimas_revisadas_resto", "Legítima, resto", AQUA),
    ]
    fig, ax = plt.subplots(figsize=(10, 4.2))
    izquierda = np.zeros(len(f))
    for col, etiqueta, color in partes:
        ax.barh(
            f["modelo"], f[col], left=izquierda, color=color, label=etiqueta, height=0.6
        )
        for i, (x, v) in enumerate(zip(izquierda, f[col])):
            if v >= 0.05 * f["revisadas"].iloc[0]:  # solo etiquetas que caben
                ax.annotate(
                    f"{int(v):,}",
                    (x + v / 2, i),
                    ha="center",
                    va="center",
                    fontsize=8,
                    color="white",
                )
        izquierda += f[col].to_numpy()
    ax.set_xlabel(
        f"Compras revisadas en la validación ({int(f['revisadas'].iloc[0]):,} con cada orden)"
    )
    ax.legend(
        loc="upper center",
        bbox_to_anchor=(0.5, -0.18),
        ncol=3,
        fontsize=8,
        frameon=False,
    )
    ax.set_title("A quién llegan las revisiones con cada orden, con la misma capacidad")
    _guardar(fig, cfg, "m04_friccion", log)


def figuras(res, clases, cfg, log) -> None:
    m01_clases(clases, cfg, log)
    m02_tramo(res, cfg, log)
    m03_capacidad(res, cfg, log)
    m04_friccion(res, cfg, log)
