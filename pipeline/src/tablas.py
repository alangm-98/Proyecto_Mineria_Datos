"""Tablas en Markdown para las páginas de E3, a partir de las salidas guardadas.

No calcula nada nuevo: lee los CSV y JSON de `salidas/reglas` y `salidas/modelado` y los
escribe como tablas con título y etiqueta de Quarto, para incluirlas en las páginas con
{{< include >}}. Así ninguna cifra de una tabla se copia a mano.

Los pasos `reglas` y `modelado` lo llaman al terminar. También corre solo, sin BigQuery:

    uv run python -m src.tablas
"""

import json
import logging

import pandas as pd

from .config import RAIZ, cargar_config

AVISO = "<!-- Generado por el pipeline (src/tablas.py) a partir de pipeline/salidas: no editar a mano -->\n\n"
NOMBRE_PARTICION = {
    "entrenamiento": "Entrenamiento",
    "validacion": "Validación",
    "prueba": "Prueba",
}


# ------------------------------------------------------------------ formato
def pct(x: float, decimales: int = 2) -> str:
    return f"{100 * x:,.{decimales}f} %"


def entero(x) -> str:
    return f"{int(round(float(x))):,}"


def media_de(med: dict, en_pct: bool = True, decimales: int = 2) -> str:
    """«media ± DE» de una medida de comparacion (porcentaje o número)."""
    if en_pct:
        return f"{100 * med['media']:.{decimales}f} % ± {100 * med['de']:.{decimales}f}"
    return f"{med['media']:.{decimales}f} ± {med['de']:.{decimales}f}"


def tabla(df: pd.DataFrame, alineacion: str, titulo: str, etiqueta: str) -> str:
    """Tabla de Markdown con título y etiqueta de Quarto (`@tbl-…`)."""
    alin = {"i": ":---", "d": "---:"}
    lineas = [
        "| " + " | ".join(df.columns) + " |",
        "| " + " | ".join(alin[a] for a in alineacion) + " |",
    ]
    lineas += [
        "| " + " | ".join(str(v) for v in fila) + " |"
        for fila in df.itertuples(index=False)
    ]
    return "\n".join(lineas) + f"\n\n: {titulo} {{#tbl-{etiqueta}}}\n"


def _escribir(cfg: dict, nombre: str, contenido: str, log) -> None:
    carpeta = (RAIZ / cfg["tablas_paginas"]["carpeta"]).resolve()
    carpeta.mkdir(parents=True, exist_ok=True)
    (carpeta / nombre).write_text(AVISO + contenido, encoding="utf-8")
    log.info("  -> _tablas/%s", nombre)


# ------------------------------------------------------------------ reglas
def reglas_md(cfg: dict, log) -> None:
    sal = RAIZ / cfg["reglas"]["salidas"]
    resumen = json.loads((sal / "resumen.json").read_text(encoding="utf-8"))
    cortes = resumen["cortes_importe_usd"]
    datos = pd.DataFrame(
        [
            (
                "Transacciones (compras de entrenamiento, días 1 a 120)",
                entero(resumen["transacciones_entrenamiento"]),
            ),
            (
                "Compras de validación para medir estabilidad (días 121 a 150)",
                entero(resumen["transacciones_validacion"]),
            ),
            ("Ítems distintos", entero(resumen["items_distintos"])),
            (
                "Tasa de fraude en entrenamiento / validación",
                f"{pct(resumen['prevalencia_entrenamiento'])} / {pct(resumen['prevalencia_validacion'])}",
            ),
            (
                "Cortes del importe (USD): atípico bajo, Q1, Q3, atípico alto",
                ", ".join(
                    f"{cortes[k]:,.2f}"
                    for k in ("atipico_bajo", "q1", "q3", "atipico_alto")
                ),
            ),
            (
                "Reglas con la combinación elegida → concluyen fraude → antecedente ≥ mínimo → no redundantes",
                " → ".join(
                    entero(resumen["filtros"][k])
                    for k in (
                        "reglas",
                        "concluyen_fraude",
                        "antecedente_suficiente",
                        "no_redundantes",
                    )
                ),
            ),
            (
                "Reglas principales estables en validación",
                f"{resumen['reglas_estables_en_validacion']} de {cfg['reglas']['top']}",
            ),
        ],
        columns=["Dato", "Valor"],
    )
    _escribir(
        cfg,
        "reglas_datos.md",
        tabla(
            datos,
            "ii",
            "Datos de la tabla transaccional y de los filtros",
            "reglas-datos",
        ),
        log,
    )

    sens = pd.read_csv(sal / "sensibilidad.csv")
    sens_t = pd.DataFrame(
        {
            "Soporte mínimo": sens["soporte_min"].map(lambda x: pct(x)),
            "Confianza mínima": sens["confianza_min"].map(lambda x: pct(x, 0)),
            "Reglas": sens["reglas"].map(entero),
            "Concluyen fraude": sens["concluyen_fraude"].map(entero),
            "Antecedente ≥ mínimo": sens["antecedente_suficiente"].map(entero),
            "No redundantes": sens["no_redundantes"].map(entero),
            "Elegida": sens["elegida"].map(lambda e: "**sí**" if e else ""),
        }
    )
    _escribir(
        cfg,
        "reglas_sensibilidad.md",
        tabla(
            sens_t,
            "ddddddi",
            "Sensibilidad: número de reglas por combinación de soporte y confianza mínimos",
            "reglas-sensibilidad",
        ),
        log,
    )

    top = pd.read_csv(sal / "reglas_principales.csv")
    top_t = pd.DataFrame(
        {
            "#": top["rango"],
            "Antecedente": top["antecedente"].str.replace(" y ", " · ", regex=False),
            "Consecuente": top["consecuente"],
            "Soporte": top["soporte"].map(lambda x: pct(x, 3)),
            "Confianza": top["confianza"].map(lambda x: pct(x, 1)),
            "Lift": top["lift"].map(lambda x: f"{x:.2f}"),
            "Compras (ent. / val.)": [
                f"{entero(a)} / {entero(b)}"
                for a, b in zip(top["compras_entrenamiento"], top["compras_validacion"])
            ],
            "Lift en validación": top["lift_validacion"].map(lambda x: f"{x:.2f}"),
        }
    )
    _escribir(
        cfg,
        "reglas_principales.md",
        tabla(
            top_t,
            "diiddddd",
            "Las 10 reglas de mayor lift que concluyen fraude, con su estabilidad en validación",
            "reglas-principales",
        ),
        log,
    )


# ------------------------------------------------------------------ modelado
def modelado_md(cfg: dict, log) -> None:
    sal = RAIZ / cfg["modelado"]["salidas"]
    metricas = json.loads((sal / "metrics.json").read_text(encoding="utf-8"))

    clases = pd.read_csv(sal / "clases.csv")
    dias = {n: f"{i} a {f}" for n, (i, f) in cfg["particion"].items()}
    part_t = pd.DataFrame(
        {
            "Partición": clases["particion"].map(NOMBRE_PARTICION),
            "Días": clases["particion"].map(dias),
            "Compras": clases["compras"].map(entero),
            "Fraudes": clases["fraudes"].map(entero),
            "Tasa de fraude": clases["tasa_fraude"].map(pct),
        }
    )
    _escribir(
        cfg,
        "modelado_particion.md",
        tabla(
            part_t,
            "iiddd",
            "Partición temporal y balance de clases",
            "modelado-particion",
        ),
        log,
    )

    filas = []
    for nombre, med in metricas["comparacion"].items():
        filas.append(
            {
                "Modelo y orden": nombre,
                "Precisión (aciertos)": media_de(med["aciertos"]),
                "Recall": media_de(med["recall"]),
                "F1": media_de(med["f1"]),
                "Monto cubierto": media_de(med["monto_cubierto"]),
                "Veces la tasa": media_de(med["veces_azar"], en_pct=False),
                "PR-AUC": media_de(med["pr_auc"], en_pct=False, decimales=3),
                "ROC-AUC": media_de(med["roc_auc"], en_pct=False, decimales=3),
            }
        )
    _escribir(
        cfg,
        "modelado_comparacion.md",
        tabla(
            pd.DataFrame(filas),
            "iddddddd",
            "Líneas base y modelo en validación, tramo diario de 0.75 % (media ± DE de 5 bloques de 6 días)",
            "modelado-comparacion",
        ),
        log,
    )

    bus = pd.read_csv(sal / "busqueda.csv")
    elegidos = metricas["hiperparametros_elegidos"]
    es_elegida = (
        (bus["learning_rate"] == elegidos["learning_rate"])
        & (bus["max_leaf_nodes"] == elegidos["max_leaf_nodes"])
        & (bus["max_iter"] == elegidos["max_iter"])
    )
    bus_t = pd.DataFrame(
        {
            "Tasa de aprendizaje": bus["learning_rate"].map(lambda x: f"{x:.2f}"),
            "Hojas": bus["max_leaf_nodes"],
            "Iteraciones": bus["max_iter"],
            "Monto cubierto (pérdida esperada)": [
                f"{100 * m:.2f} % ± {100 * d:.2f}"
                for m, d in zip(bus["monto_cubierto_media"], bus["monto_cubierto_de"])
            ],
            "Veces la tasa (probabilidad)": bus["veces_azar_media"].map(
                lambda x: f"{x:.2f}"
            ),
            "PR-AUC": bus["pr_auc_media"].map(lambda x: f"{x:.3f}"),
            "Elegida": es_elegida.map(lambda e: "**sí**" if e else ""),
        }
    )
    _escribir(
        cfg,
        "modelado_busqueda.md",
        tabla(
            bus_t,
            "ddddddi",
            "Búsqueda acotada de hiperparámetros del boosting en validación",
            "modelado-busqueda",
        ),
        log,
    )

    cap = pd.read_csv(sal / "capacidad.csv")
    pivote = cap.pivot_table(
        index="capacidad", columns="modelo", values="monto_cubierto", sort=False
    )
    pivote = pivote[list(dict.fromkeys(cap["modelo"]))]
    revisadas = cap.groupby("capacidad")["revisadas_por_dia"].first()
    cap_t = pd.DataFrame(
        {
            "Capacidad diaria": [pct(k) for k in pivote.index],
            "Revisadas por día (promedio)": [
                f"{revisadas[k]:.1f}" for k in pivote.index
            ],
        }
    )
    for m in pivote.columns:
        cap_t[m] = pivote[m].map(lambda x: pct(x, 1)).to_numpy()
    _escribir(
        cfg,
        "modelado_capacidad.md",
        tabla(
            cap_t,
            "dd" + "d" * len(pivote.columns),
            "Efecto de mover el umbral: monto defraudado cubierto según la capacidad de revisión (toda la validación)",
            "modelado-capacidad",
        ),
        log,
    )

    fr = pd.read_csv(sal / "friccion.csv")
    fr_t = pd.DataFrame(
        {
            "Modelo y orden": fr["modelo"],
            "Revisadas": fr["revisadas"].map(entero),
            "Fraudes": fr["fraudes_revisados"].map(entero),
            "Legítimas": fr["legitimas_revisadas"].map(entero),
            "Legítimas de importe alto": fr["legitimas_revisadas_importe_alto"].map(
                entero
            ),
            "Legítimas del resto": fr["legitimas_revisadas_resto"].map(entero),
            "Importe alto entre las legítimas revisadas": fr[
                "pct_importe_alto_entre_legitimas_revisadas"
            ].map(lambda x: pct(x, 1)),
        }
    )
    corte = fr["corte_importe_alto_usd"].iloc[0]
    base = fr["pct_importe_alto_entre_todas_las_legitimas"].iloc[0]
    _escribir(
        cfg,
        "modelado_friccion.md",
        tabla(
            fr_t,
            "idddddd",
            f"A quién llegan las revisiones en la validación; importe alto: más de {corte:,.2f} USD "
            f"(entre todas las compras legítimas, {pct(base, 1)} es de importe alto)",
            "modelado-friccion",
        ),
        log,
    )


def generar(cfg: dict, log) -> None:
    reglas_md(cfg, log)
    modelado_md(cfg, log)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    generar(cargar_config(), logging.getLogger("tablas"))
