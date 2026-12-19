"""Paso «modelado»: clasificación de fraude usada para ordenar el tramo diario de revisión.

Datos: analitico_reducido (las columnas que conservó la reducción), solo las
particiones de entrenamiento y validación. La de prueba no se descarga en este paso:
se usa una sola vez, con el modelo ya elegido.

Modelos:
  - trivial: DummyClassifier (predice a todas la tasa de entrenamiento). Como no
    ordena, su tramo se llena al azar con la semilla.
  - mayor importe: la regla simple de E1 y E2 (ordena por TransactionAmt).
  - boosting: HistGradientBoostingClassifier, sin pesos de clase para que la
    probabilidad sirva para la pérdida esperada (probabilidad × importe). Acepta el
    NULL como información y las categóricas sin codificar.

Preparación (se ajusta solo con entrenamiento): columnas de texto con sus categorías
más frecuentes del entrenamiento y el resto en «otros»; lógicas a 0/1; el NULL se
conserva.

Medidas en validación, por bloques contiguos de días (media ± desviación estándar):
  - en el tramo diario (tramo_revisado, 0.75 % de cada día, con el mismo redondeo que
    la vista p2_tramo_diario): aciertos (precisión), recall, F1, monto cubierto y
    aciertos en veces la tasa de fraude del bloque;
  - sin umbral: PR-AUC y ROC-AUC de la probabilidad.
El tramo se mide con dos órdenes: probabilidad y pérdida esperada.
"""

import json
from itertools import product

import numpy as np
import pandas as pd
from sklearn.dummy import DummyClassifier
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import average_precision_score, roc_auc_score

from .bq import ejecutar
from .config import RAIZ, tabla
from .particion import bloques_validacion, separar

OTROS = "otros"
MEDIDAS_TRAMO = (
    "aciertos",
    "recall",
    "f1",
    "monto_cubierto",
    "veces_azar",
    "legitimas_importe_alto",
)


# --------------------------------------------------------------- preparación
class Preparacion:
    """Tipos y categorías aprendidos del entrenamiento, aplicables a cualquier partición."""

    def __init__(self, columnas: list[str], max_categorias: int):
        self.columnas = columnas
        self.max_categorias = max_categorias
        self.categorias: dict[str, list[str]] = {}
        self.logicas: list[str] = []

    def ajustar(self, ent: pd.DataFrame) -> "Preparacion":
        for c in self.columnas:
            s = ent[c]
            if pd.api.types.is_bool_dtype(s) or s.dtype == "boolean":
                self.logicas.append(c)
            elif not pd.api.types.is_numeric_dtype(s):
                frecuentes = s.dropna().astype(str).value_counts()
                # orden por frecuencia y luego por nombre, para que el resultado no dependa del orden de las filas
                frecuentes = frecuentes.sort_index().sort_values(
                    ascending=False, kind="stable"
                )
                self.categorias[c] = list(frecuentes.index[: self.max_categorias])
        return self

    def aplicar(self, df: pd.DataFrame) -> pd.DataFrame:
        x = {}
        for c in self.columnas:
            if c in self.categorias:
                s = df[c].astype("string")
                s = s.where(s.isna() | s.isin(self.categorias[c]), OTROS)
                x[c] = pd.Categorical(s, categories=self.categorias[c] + [OTROS])
            else:  # lógicas a 0/1 y numéricas; el NULL queda como NaN
                x[c] = pd.to_numeric(df[c].astype("Float32"), errors="raise").to_numpy(
                    dtype="float32", na_value=np.nan
                )
        return pd.DataFrame(x, index=df.index)


def columnas_modelo(df: pd.DataFrame, cfg_m: dict) -> list[str]:
    fuera = set(cfg_m["excluir"]) | {cfg_m["objetivo"]}
    return [c for c in df.columns if c not in fuera]


# --------------------------------------------------------------- entrenamiento
def entrenar(df: pd.DataFrame, cfg: dict, parametros: dict):
    """Ajusta la preparación y el boosting solo con la partición de entrenamiento de `df`."""
    cfg_m = cfg["modelado"]
    ent = separar(df, cfg, columna_dia="dia_relativo")[cfg_m["particion_ajuste"]]
    prep = Preparacion(columnas_modelo(df, cfg_m), cfg_m["max_categorias"]).ajustar(ent)
    modelo = HistGradientBoostingClassifier(
        **parametros,
        categorical_features="from_dtype",
        early_stopping=False,  # la parada temprana tomaría una muestra al azar del entrenamiento
        random_state=cfg["semilla"],
    )
    modelo.fit(prep.aplicar(ent), ent[cfg_m["objetivo"]].to_numpy())
    return modelo, prep


def probabilidades_por_etapa(
    modelo, x: pd.DataFrame, etapas: list[int]
) -> dict[int, np.ndarray]:
    """Probabilidad de fraude con las primeras `etapa` iteraciones del boosting, para cada etapa pedida."""
    salida = {}
    for i, p in enumerate(modelo.staged_predict_proba(x), start=1):
        if i in etapas:
            salida[i] = p[:, 1]
    assert set(salida) == set(etapas), (
        f"El modelo no llegó a las etapas {sorted(set(etapas) - set(salida))}"
    )
    return salida


# --------------------------------------------------------------- medidas
def tramo_por_dia(
    df: pd.DataFrame, puntaje, tramo: float, corte_alto: float | None = None
) -> pd.DataFrame:
    """Por día: compras, compras en el tramo, fraudes y monto defraudado, dentro y fuera del tramo.

    El tramo de cada día son las CEIL(tramo × compras del día) de mayor puntaje; los
    empates se rompen por TransactionID, como en la vista p2_tramo_diario.

    Fricción: compras legítimas en el tramo (cada una es una llamada a un cliente honesto)
    y, de ellas, las de importe mayor que `corte_alto`; también las legítimas de todo el
    día, para comparar contra su proporción natural. Sin `corte_alto` no se separan.
    """
    d = pd.DataFrame(
        {
            "dia": df["dia_relativo"].to_numpy(),
            "id": df["TransactionID"].to_numpy(),
            "y": df["isFraud"].to_numpy(),
            "monto_fraude": (df["TransactionAmt"] * df["isFraud"]).to_numpy(),
            "puntaje": np.asarray(puntaje, dtype=float),
            "alto": (
                (df["TransactionAmt"] > corte_alto).to_numpy()
                if corte_alto is not None
                else np.zeros(len(df), dtype=bool)
            ),
        }
    ).sort_values(["dia", "puntaje", "id"], ascending=[True, False, True])
    d["posicion"] = d.groupby("dia").cumcount()
    d["compras_dia"] = d.groupby("dia")["id"].transform("size")
    d["en_tramo"] = d["posicion"] < np.ceil(tramo * d["compras_dia"])
    d["y_tramo"] = d["y"] * d["en_tramo"]
    d["monto_tramo"] = d["monto_fraude"] * d["en_tramo"]
    d["legitima"] = d["y"] == 0
    d["legitima_alto"] = d["legitima"] & d["alto"]
    d["legitima_tramo"] = d["legitima"] & d["en_tramo"]
    d["legitima_alto_tramo"] = d["legitima_alto"] & d["en_tramo"]
    return (
        d.groupby("dia")
        .agg(
            compras=("id", "size"),
            en_tramo=("en_tramo", "sum"),
            fraudes=("y", "sum"),
            fraudes_tramo=("y_tramo", "sum"),
            monto_fraude=("monto_fraude", "sum"),
            monto_tramo=("monto_tramo", "sum"),
            legitimas=("legitima", "sum"),
            legitimas_importe_alto=("legitima_alto", "sum"),
            legitimas_tramo=("legitima_tramo", "sum"),
            legitimas_importe_alto_tramo=("legitima_alto_tramo", "sum"),
        )
        .reset_index()
    )


def medidas_tramo(dias: pd.DataFrame) -> dict:
    """Medidas del tramo sumando los días de `dias` (fracción global, como el DataMart)."""
    s = dias[
        [
            "compras",
            "en_tramo",
            "fraudes",
            "fraudes_tramo",
            "monto_fraude",
            "monto_tramo",
            "legitimas_tramo",
            "legitimas_importe_alto_tramo",
        ]
    ].sum()
    aciertos = s["fraudes_tramo"] / s["en_tramo"]
    recall = s["fraudes_tramo"] / s["fraudes"] if s["fraudes"] else float("nan")
    f1 = 2 * aciertos * recall / (aciertos + recall) if (aciertos + recall) else 0.0
    prevalencia = s["fraudes"] / s["compras"]
    return {
        "aciertos": float(aciertos),
        "recall": float(recall),
        "f1": float(f1),
        "monto_cubierto": float(s["monto_tramo"] / s["monto_fraude"])
        if s["monto_fraude"]
        else float("nan"),
        "veces_azar": float(aciertos / prevalencia) if prevalencia else float("nan"),
        # de las compras legítimas revisadas, qué proporción es de importe alto
        "legitimas_importe_alto": float(
            s["legitimas_importe_alto_tramo"] / s["legitimas_tramo"]
        )
        if s["legitimas_tramo"]
        else float("nan"),
    }


def _medidas_umbral_libre(y, prob) -> dict:
    if prob is None or len(np.unique(y)) < 2:
        return {"pr_auc": float("nan"), "roc_auc": float("nan")}
    return {
        "pr_auc": float(average_precision_score(y, prob)),
        "roc_auc": float(roc_auc_score(y, prob)),
    }


def evaluar(
    val: pd.DataFrame, cfg: dict, puntaje, prob=None, corte_alto: float | None = None
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Medidas por bloque de validación y la tabla diaria del tramo."""
    dias = tramo_por_dia(val, puntaje, cfg["tramo_revisado"], corte_alto)
    filas = []
    y, dia = val["isFraud"].to_numpy(), val["dia_relativo"].to_numpy()
    for i, (ini, fin) in enumerate(bloques_validacion(cfg), start=1):
        en = (dia >= ini) & (dia <= fin)
        filas.append(
            {
                "bloque": i,
                "dias": f"{ini}-{fin}",
                **medidas_tramo(dias[(dias["dia"] >= ini) & (dias["dia"] <= fin)]),
                **_medidas_umbral_libre(
                    y[en], None if prob is None else np.asarray(prob)[en]
                ),
            }
        )
    return pd.DataFrame(filas), dias


def resumir(bloques: pd.DataFrame) -> dict:
    """Media y desviación estándar (muestral) de cada medida entre bloques."""
    medidas = [c for c in bloques.columns if c not in ("bloque", "dias")]
    return {
        m: {"media": float(bloques[m].mean()), "de": float(bloques[m].std(ddof=1))}
        for m in medidas
    }


def capacidad(
    val: pd.DataFrame, cfg: dict, puntajes: dict, corte_alto: float | None = None
) -> pd.DataFrame:
    """Efecto de mover el umbral: medidas del tramo en toda la validación para cada capacidad."""
    filas = []
    for k in cfg["modelado"]["capacidades"]:
        for nombre, p in puntajes.items():
            dias = tramo_por_dia(val, p, k, corte_alto)
            filas.append(
                {
                    "capacidad": k,
                    "modelo": nombre,
                    "revisadas_por_dia": float(dias["en_tramo"].mean()),
                    **medidas_tramo(dias),
                }
            )
    return pd.DataFrame(filas)


# --------------------------------------------------------------- flujo sin BigQuery
def modelar(df: pd.DataFrame, cfg: dict, log) -> dict:
    """Búsqueda, comparación y tablas a partir de entrenamiento y validación; no usa BigQuery."""
    cfg_m = cfg["modelado"]
    partes = separar(df, cfg, columna_dia="dia_relativo")
    assert len(partes["prueba"]) == 0, (
        "El modelado de selección no debe recibir la partición de prueba"
    )
    ent, val = partes[cfg_m["particion_ajuste"]], partes[cfg_m["particion_seleccion"]]
    log.info(
        "  entrenamiento %s (%.2f %% fraude), validación %s (%.2f %%)",
        f"{len(ent):,}",
        100 * ent["isFraud"].mean(),
        f"{len(val):,}",
        100 * val["isFraud"].mean(),
    )

    rejilla = cfg_m["rejilla"]
    etapas = sorted(rejilla["max_iter"])
    busqueda, mejor = [], None
    for lr, hojas in product(rejilla["learning_rate"], rejilla["max_leaf_nodes"]):
        modelo, prep = entrenar(
            df,
            cfg,
            {"learning_rate": lr, "max_leaf_nodes": hojas, "max_iter": max(etapas)},
        )
        x_val = prep.aplicar(val)
        for it, prob in probabilidades_por_etapa(modelo, x_val, etapas).items():
            pe = prob * val["TransactionAmt"].to_numpy()
            r_pe = resumir(evaluar(val, cfg, pe, prob)[0])
            r_p = resumir(evaluar(val, cfg, prob, prob)[0])
            fila = {
                "learning_rate": lr,
                "max_leaf_nodes": hojas,
                "max_iter": it,
                "monto_cubierto_media": r_pe["monto_cubierto"]["media"],
                "monto_cubierto_de": r_pe["monto_cubierto"]["de"],
                "veces_azar_media": r_p["veces_azar"]["media"],
                "pr_auc_media": r_pe["pr_auc"]["media"],
            }
            busqueda.append(fila)
            log.info(
                "  lr %.2f, hojas %d, iteraciones %d: monto cubierto %.2f %% ± %.2f, aciertos %.2f veces el azar, PR-AUC %.3f",
                lr,
                hojas,
                it,
                100 * fila["monto_cubierto_media"],
                100 * fila["monto_cubierto_de"],
                fila["veces_azar_media"],
                fila["pr_auc_media"],
            )
            clave = (fila["monto_cubierto_media"], fila["pr_auc_media"])
            if mejor is None or clave > mejor[0]:
                mejor = (
                    clave,
                    {"learning_rate": lr, "max_leaf_nodes": hojas, "max_iter": it},
                )
    assert mejor is not None, "La rejilla de config.yaml no tiene ninguna combinación"
    elegidos = mejor[1]
    log.info("  elegido por monto cubierto medio (desempate: PR-AUC): %s", elegidos)

    modelo, prep = entrenar(df, cfg, elegidos)
    prob = modelo.predict_proba(prep.aplicar(val))[:, 1]
    trivial = DummyClassifier(strategy="prior").fit(
        np.zeros((len(ent), 1)), ent["isFraud"]
    )
    prob_trivial = trivial.predict_proba(np.zeros((len(val), 1)))[:, 1]
    azar = np.random.default_rng(cfg["semilla"]).random(
        len(val)
    )  # desempate del trivial
    importe = val["TransactionAmt"].to_numpy()
    # importe alto: arriba del tercer cuartil del entrenamiento (el mismo Q3 de las reglas)
    corte_alto = float(np.quantile(ent["TransactionAmt"].to_numpy(dtype=float), 0.75))
    log.info("  importe alto: más de %.2f USD (Q3 del entrenamiento)", corte_alto)
    puntajes = {
        "trivial (azar)": (azar, prob_trivial),
        "mayor importe": (
            importe,
            importe,
        ),  # PR-AUC y ROC-AUC del importe como puntaje
        "boosting, orden por probabilidad": (prob, prob),
        "boosting, orden por pérdida esperada": (prob * importe, prob),
    }
    comparacion, bloques, diarios = {}, [], []
    for nombre, (p, pr) in puntajes.items():
        b, d = evaluar(val, cfg, p, pr, corte_alto)
        comparacion[nombre] = resumir(b)
        bloques.append(b.assign(modelo=nombre))
        diarios.append(d.assign(modelo=nombre))
    cap = capacidad(val, cfg, {n: p for n, (p, _) in puntajes.items()}, corte_alto)
    diario = pd.concat(diarios, ignore_index=True)
    return {
        "elegidos": elegidos,
        "busqueda": pd.DataFrame(busqueda),
        "comparacion": comparacion,
        "bloques": pd.concat(bloques, ignore_index=True),
        "diario": diario,
        "capacidad": cap,
        "corte_importe_alto": corte_alto,
        "friccion": friccion(diario, corte_alto),
        "modelo": modelo,
        "preparacion": prep,
        "prevalencia": {
            "entrenamiento": float(ent["isFraud"].mean()),
            "validacion": float(val["isFraud"].mean()),
        },
        "filas": {"entrenamiento": len(ent), "validacion": len(val)},
        "columnas": len(prep.columnas),
    }


def friccion(diario: pd.DataFrame, corte_alto: float) -> pd.DataFrame:
    """Sobre quién recae la revisión en toda la validación, por modelo.

    Compara la proporción de importe alto entre las legítimas revisadas con la proporción
    de importe alto entre todas las legítimas: si es mayor, la fricción se concentra en
    los clientes de compras altas.
    """
    t = diario.groupby("modelo", sort=False)[
        [
            "en_tramo",
            "fraudes_tramo",
            "legitimas_tramo",
            "legitimas_importe_alto_tramo",
            "legitimas",
            "legitimas_importe_alto",
        ]
    ].sum()
    return pd.DataFrame(
        {
            "modelo": t.index,
            "revisadas": t["en_tramo"].to_numpy(),
            "fraudes_revisados": t["fraudes_tramo"].to_numpy(),
            "legitimas_revisadas": t["legitimas_tramo"].to_numpy(),
            "legitimas_revisadas_importe_alto": t[
                "legitimas_importe_alto_tramo"
            ].to_numpy(),
            "legitimas_revisadas_resto": (
                t["legitimas_tramo"] - t["legitimas_importe_alto_tramo"]
            ).to_numpy(),
            "pct_importe_alto_entre_legitimas_revisadas": (
                t["legitimas_importe_alto_tramo"] / t["legitimas_tramo"]
            ).to_numpy(),
            "pct_importe_alto_entre_todas_las_legitimas": (
                t["legitimas_importe_alto"] / t["legitimas"]
            ).to_numpy(),
            "corte_importe_alto_usd": corte_alto,
        }
    )


def tabla_comparacion(comparacion: dict) -> pd.DataFrame:
    filas = []
    for nombre, med in comparacion.items():
        fila = {"modelo": nombre}
        for m in (*MEDIDAS_TRAMO, "pr_auc", "roc_auc"):
            fila[f"{m}_media"], fila[f"{m}_de"] = med[m]["media"], med[m]["de"]
        filas.append(fila)
    return pd.DataFrame(filas)


def metricas_json(res: dict, cfg: dict, clases: pd.DataFrame) -> dict:
    """Contenido de metrics.json: todo sale de los resultados, nada se copia a mano."""
    mt = cfg["medidas_tecnicas"]
    mejor = res["comparacion"]["boosting, orden por pérdida esperada"]
    aciertos = res["comparacion"]["boosting, orden por probabilidad"]["veces_azar"][
        "media"
    ]
    regla = res["comparacion"]["mayor importe"]["veces_azar"]["media"]
    return {
        "variable_objetivo": cfg["modelado"]["objetivo"],
        "particion": {k: v for k, v in cfg["particion"].items()},
        "clases": clases.to_dict(orient="records"),
        "evaluado_en": "validación (5 bloques); la partición de prueba aún no se usa",
        "tramo_revisado": cfg["tramo_revisado"],
        "columnas": res["columnas"],
        "hiperparametros_elegidos": res["elegidos"],
        "criterio_de_eleccion": "mayor monto cubierto medio en validación (orden por pérdida esperada); desempate: PR-AUC",
        "comparacion": res["comparacion"],
        "medidas_tecnicas": {
            "monto_cubierto": {
                "valor": mejor["monto_cubierto"]["media"],
                "piso": mt["monto_cubierto_piso"],
                "meta": mt["monto_cubierto_meta"],
                "supera_piso": mejor["monto_cubierto"]["media"]
                > mt["monto_cubierto_piso"],
                "alcanza_meta": mejor["monto_cubierto"]["media"]
                >= mt["monto_cubierto_meta"],
            },
            "aciertos_veces_azar": {
                "valor": aciertos,
                "piso": mt["aciertos_sobre_azar_piso"],
                "regla_en_validacion": regla,
                "meta": mt["aciertos_sobre_azar_meta"],
                "supera_piso_y_regla": aciertos
                > max(mt["aciertos_sobre_azar_piso"], regla),
                "alcanza_meta": aciertos >= mt["aciertos_sobre_azar_meta"],
            },
        },
        "friccion": {
            "corte_importe_alto_usd": res["corte_importe_alto"],
            "por_modelo": res["friccion"]
            .drop(columns="corte_importe_alto_usd")
            .to_dict(orient="records"),
        },
    }


# --------------------------------------------------------------- BigQuery y salidas
def _extracto(client, cfg: dict, log) -> pd.DataFrame:
    """Entrenamiento y validación de analitico_reducido, en una caché local que git ignora."""
    cfg_m = cfg["modelado"]
    limpio = tabla(cfg, "prep", cfg["tablas_prep"]["analitico_limpio"])
    reducido = tabla(cfg, "prep", cfg["tablas_prep"]["analitico_reducido"])
    modificada = client.get_table(limpio).modified
    carpeta = RAIZ / cfg_m["cache"]
    carpeta.mkdir(parents=True, exist_ok=True)
    archivo = carpeta / f"entrenamiento_validacion_{modificada:%Y%m%d_%H%M%S}.parquet"
    if archivo.exists():
        log.info("  extracto local vigente: %s", archivo.name)
        return pd.read_parquet(archivo)
    for viejo in carpeta.glob("entrenamiento_validacion_*.parquet"):
        viejo.unlink()
    df = ejecutar(
        client,
        f"""SELECT * FROM `{reducido}`
                              WHERE particion IN ('{cfg_m["particion_ajuste"]}', '{cfg_m["particion_seleccion"]}')
                              ORDER BY TransactionID""",
        log,
    ).to_dataframe()
    num = df.select_dtypes("float64").columns
    df[num] = df[num].astype(
        "float32"
    )  # mitad de memoria; el boosting trabaja en float32 de todos modos
    log.info(
        "  extracto: %s filas x %d columnas -> %s",
        f"{len(df):,}",
        df.shape[1],
        archivo.name,
    )
    df.to_parquet(archivo, index=False)
    return df


def _clases(client, cfg: dict, log) -> pd.DataFrame:
    """Compras y fraudes por partición (solo conteos; incluye prueba para el gráfico de clases)."""
    limpio = tabla(cfg, "prep", cfg["tablas_prep"]["analitico_limpio"])
    return ejecutar(
        client,
        f"""SELECT particion, COUNT(*) AS compras, SUM(isFraud) AS fraudes
                                FROM `{limpio}` GROUP BY particion""",
        log,
    ).to_dataframe()


def guardar(res: dict, clases: pd.DataFrame, cfg: dict, log) -> None:
    carpeta = RAIZ / cfg["modelado"]["salidas"]
    carpeta.mkdir(parents=True, exist_ok=True)
    (carpeta / "metrics.json").write_text(
        json.dumps(metricas_json(res, cfg, clases), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    tabla_comparacion(res["comparacion"]).to_csv(
        carpeta / "comparacion.csv", index=False
    )
    res["busqueda"].to_csv(carpeta / "busqueda.csv", index=False)
    res["bloques"].to_csv(carpeta / "bloques.csv", index=False)
    res["diario"].to_csv(carpeta / "tramo_diario.csv", index=False)
    res["capacidad"].to_csv(carpeta / "capacidad.csv", index=False)
    clases.to_csv(carpeta / "clases.csv", index=False)
    res["friccion"].to_csv(carpeta / "friccion.csv", index=False)
    log.info("  -> %s (8 archivos)", cfg["modelado"]["salidas"])
    from .figuras_modelado import figuras

    figuras(res, clases, cfg, log)
    from .tablas import modelado_md

    modelado_md(cfg, log)


def modelado(client, cfg: dict, log) -> None:
    clases = _clases(client, cfg, log)
    orden = {"entrenamiento": 0, "validacion": 1, "prueba": 2}
    clases = clases.sort_values("particion", key=lambda s: s.map(orden)).reset_index(
        drop=True
    )
    clases["tasa_fraude"] = clases["fraudes"] / clases["compras"]
    df = _extracto(client, cfg, log)
    res = modelar(df, cfg, log)
    for nombre, med in res["comparacion"].items():
        log.info(
            "  %-38s monto cubierto %.2f %% ± %.2f · aciertos %.2f ± %.2f veces el azar · PR-AUC %.3f",
            nombre,
            100 * med["monto_cubierto"]["media"],
            100 * med["monto_cubierto"]["de"],
            med["veces_azar"]["media"],
            med["veces_azar"]["de"],
            med["pr_auc"]["media"],
        )
    for _, f in res["friccion"].iterrows():
        log.info(
            "  %-38s revisadas %s: legítimas %s (importe alto %s, resto %s); importe alto: %.1f %% de las legítimas revisadas frente a %.1f %% de todas",
            f["modelo"],
            f"{f['revisadas']:,}",
            f"{f['legitimas_revisadas']:,}",
            f"{f['legitimas_revisadas_importe_alto']:,}",
            f"{f['legitimas_revisadas_resto']:,}",
            100 * f["pct_importe_alto_entre_legitimas_revisadas"],
            100 * f["pct_importe_alto_entre_todas_las_legitimas"],
        )
    guardar(res, clases, cfg, log)
