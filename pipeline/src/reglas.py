"""Paso «reglas»: reglas de asociación entre atributos de la compra y el fraude.

Transacción: una compra del DW. Ítem: un par atributo=valor. Cada compra tiene
exactamente un ítem por atributo:
  producto     W, C, R, H, S (dim_producto)
  tarjeta      débito, crédito, otra o desconocida (dim_tipo_tarjeta)
  dispositivo  sin identidad, escritorio, móvil, no informado (dim_dispositivo)
  correo       gratuito, no gratuito, sin dato (dim_dominio_correo, lista vigente)
  importe      5 tramos con los cuartiles de entrenamiento de ln(importe) y la regla
               del IQR de la limpieza: atípico bajo, bajo, medio, alto, atípico alto
  hora         franjas de config.yaml
  fraude       sí, no

Las reglas se minan solo con la partición de entrenamiento (FP-Growth). Después:
  1. Sensibilidad: número de reglas para cada combinación de soporte y confianza.
  2. Filtros, con la combinación elegida:
     - triviales: las que no concluyen «fraude=sí» (describen la estructura de los
       datos, como W -> sin identidad, o el 96.5 % de compras legítimas);
     - antecedente pequeño: menos de `min_antecedente` compras;
     - redundantes: su confianza no supera en `mejora_minima` a la de cada regla con
       un antecedente más corto contenido en el suyo.
  3. Orden por lift y estabilidad: las reglas principales se miden en validación.
"""

import json
import math
from itertools import combinations

import numpy as np
import pandas as pd
from mlxtend.frequent_patterns import association_rules, fpgrowth

from .bq import ejecutar, leer_sql
from .config import RAIZ, tabla
from .particion import rangos, separar

FRAUDE = "fraude=sí"
ATRIBUTOS = (
    "producto",
    "tarjeta",
    "dispositivo",
    "correo",
    "importe",
    "hora",
    "fraude",
)
TARJETA = {1: "débito", 2: "crédito"}  # 0, 3 y 4 (1,616 compras en total) se agrupan
DISPOSITIVO = {0: "sin identidad", 1: "escritorio", 2: "móvil", 3: "no informado"}
TRAMOS = ("atípico bajo", "bajo", "medio", "alto", "atípico alto")


# --------------------------------------------------------------- tabla transaccional
def cortes_importe(montos_entrenamiento, k: float) -> dict[str, float]:
    """Cortes del importe en USD, calculados solo con entrenamiento.

    Q1 y Q3 de ln(importe) y la regla del IQR con el mismo `k` de la limpieza: los
    límites de atípicos son los de E2 (8.65 y 620.63 USD con los datos reales).
    """
    ln = np.log(np.asarray(montos_entrenamiento, dtype=float))
    q1, q3 = np.quantile(ln, [0.25, 0.75])  # interpolación lineal, como PERCENTILE_CONT
    iqr = q3 - q1
    return {
        "atipico_bajo": float(math.exp(q1 - k * iqr)),
        "q1": float(math.exp(q1)),
        "q3": float(math.exp(q3)),
        "atipico_alto": float(math.exp(q3 + k * iqr)),
    }


def tramo_importe(montos, cortes: dict) -> np.ndarray:
    """Tramo de cada importe. Igual que la limpieza: atípico si queda fuera, sin tocar el límite."""
    m = np.asarray(montos, dtype=float)
    return np.select(
        [
            m < cortes["atipico_bajo"],
            m < cortes["q1"],
            m <= cortes["q3"],
            m <= cortes["atipico_alto"],
        ],
        TRAMOS[:4],
        default=TRAMOS[4],
    )


def franja(horas, franjas: dict) -> np.ndarray:
    h = np.asarray(horas)
    salida = np.full(h.shape, None, dtype=object)
    for nombre, (ini, fin) in franjas.items():
        salida[(h >= ini) & (h <= fin)] = nombre
    assert not pd.isna(salida).any(), "Hay horas fuera de las franjas de config.yaml"
    return salida


def items(base: pd.DataFrame, cortes: dict, franjas: dict) -> pd.DataFrame:
    """Un ítem por atributo y compra, como texto «atributo=valor»."""
    correo = np.where(
        base["es_gratuito"].isna(),
        "sin dato",
        np.where(
            base["es_gratuito"].fillna(False).astype(bool), "gratuito", "no gratuito"
        ),
    )
    return pd.DataFrame(
        {
            "producto": "producto="
            + base["producto_cd"].fillna("desconocido").astype(str),
            "tarjeta": "tarjeta="
            + base["tipo_tarjeta_key"].map(TARJETA).fillna("otra o desconocida"),
            "dispositivo": "dispositivo=" + base["dispositivo_key"].map(DISPOSITIVO),
            "correo": "correo=" + pd.Series(correo, index=base.index),
            "importe": "importe="
            + pd.Series(tramo_importe(base["monto_usd"], cortes), index=base.index),
            "hora": "hora="
            + pd.Series(franja(base["hora"], franjas), index=base.index),
            "fraude": np.where(base["es_fraude"] == 1, FRAUDE, "fraude=no"),
        },
        index=base.index,
    )


def tabla_transaccional(it: pd.DataFrame) -> pd.DataFrame:
    """Matriz booleana compra × ítem, la entrada de FP-Growth."""
    bool_ = pd.get_dummies(it, prefix="", prefix_sep="").astype(bool)
    bool_ = (
        bool_.T.groupby(level=0).any().T
    )  # un ítem por columna aunque se repita el nombre
    assert (bool_.sum(axis=1) == len(ATRIBUTOS)).all(), (
        "Cada compra debe tener un ítem por atributo"
    )
    return bool_


# --------------------------------------------------------------------- reglas
def minar(trans: pd.DataFrame, soporte_min: float) -> pd.DataFrame:
    return fpgrowth(trans, min_support=soporte_min, use_colnames=True)


def reglas_un_consecuente(
    itemsets: pd.DataFrame, n: int, soporte: float, confianza: float
) -> pd.DataFrame:
    """Reglas X -> y (un solo ítem consecuente) con soporte y confianza mínimos."""
    base = itemsets[itemsets["support"] >= soporte]
    if base["itemsets"].map(len).max() < 2:
        return pd.DataFrame(
            columns=["antecedents", "consequents", "support", "confidence", "lift"]
        )
    r = association_rules(
        base, num_itemsets=n, metric="confidence", min_threshold=confianza
    )
    return r[r["consequents"].map(len) == 1].reset_index(drop=True)


def _mejora_suficiente(
    regla, soportes: dict, prevalencia: float, mejora: float
) -> bool:
    """La regla mejora en `mejora` la confianza de cada sub-regla con el mismo consecuente."""
    ant, cons = regla["antecedents"], regla["consequents"]
    for tam in range(0, len(ant)):
        for sub in combinations(sorted(ant), tam):
            sub = frozenset(sub)
            conf_sub = prevalencia if not sub else soportes[sub | cons] / soportes[sub]
            if regla["confidence"] < (1 + mejora) * conf_sub:
                return False
    return True


def filtrar(
    reglas_: pd.DataFrame,
    itemsets: pd.DataFrame,
    n: int,
    min_antecedente: int,
    mejora: float,
    con_redundantes: bool = False,
):
    """Quita triviales, antecedentes pequeños y redundantes. Devuelve las reglas y el conteo de cada filtro.

    Con `con_redundantes`, devuelve además las reglas que solo quitó el filtro de redundancia (para la figura).
    """
    soportes = dict(zip(itemsets["itemsets"], itemsets["support"]))
    conteo = {"reglas": len(reglas_)}
    r = reglas_[reglas_["consequents"] == frozenset([FRAUDE])]
    conteo["concluyen_fraude"] = len(r)
    r = r[r["antecedent support"] * n >= min_antecedente - 1e-9]
    conteo["antecedente_suficiente"] = len(r)
    prevalencia = soportes[frozenset([FRAUDE])]
    candidatas = r
    if len(r):
        r = r[r.apply(_mejora_suficiente, axis=1, args=(soportes, prevalencia, mejora))]
    conteo["no_redundantes"] = len(r)
    if con_redundantes:
        return (
            r.reset_index(drop=True),
            conteo,
            candidatas.drop(r.index).reset_index(drop=True),
        )
    return r.reset_index(drop=True), conteo


def sensibilidad(trans: pd.DataFrame, cfg_r: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Número de reglas en cada combinación de soporte y confianza; FP-Growth se corre una vez."""
    n = len(trans)
    itemsets = minar(trans, min(cfg_r["soportes"]))
    filas = []
    for s in cfg_r["soportes"]:
        for c in cfg_r["confianzas"]:
            r = reglas_un_consecuente(itemsets, n, s, c)
            _, conteo = filtrar(
                r,
                itemsets[itemsets["support"] >= s],
                n,
                cfg_r["min_antecedente"],
                cfg_r["mejora_minima"],
            )
            elegida = math.isclose(s, cfg_r["soporte_elegido"]) and math.isclose(
                c, cfg_r["confianza_elegida"]
            )
            filas.append(
                {"soporte_min": s, "confianza_min": c, **conteo, "elegida": elegida}
            )
    tabla_ = pd.DataFrame(filas)
    assert tabla_["elegida"].sum() == 1, (
        "La combinación elegida debe estar en la rejilla de sensibilidad"
    )
    return tabla_, itemsets


def medir(it: pd.DataFrame, antecedente: frozenset) -> dict:
    """Compras que cumplen el antecedente, fraudes entre ellas, confianza y lift en otro conjunto."""
    cumple = np.ones(len(it), dtype=bool)
    for item in antecedente:
        atributo = item.split("=", 1)[0]
        cumple &= (it[atributo] == item).to_numpy()
    fraude = (it["fraude"] == FRAUDE).to_numpy()
    compras, fraudes = int(cumple.sum()), int((cumple & fraude).sum())
    confianza = fraudes / compras if compras else float("nan")
    return {
        "compras": compras,
        "fraudes": fraudes,
        "confianza": confianza,
        "lift": confianza / fraude.mean() if compras else float("nan"),
    }


def principales(
    filtradas: pd.DataFrame, it_ent: pd.DataFrame, it_val: pd.DataFrame, cfg_r: dict
) -> pd.DataFrame:
    """Las `top` reglas por lift, con sus medidas en entrenamiento y en validación."""
    top = filtradas.sort_values(
        ["lift", "confidence", "support"], ascending=False
    ).head(cfg_r["top"])  # mismo orden que la figura
    filas = []
    for rango, (_, r) in enumerate(top.iterrows(), start=1):
        ent, val = medir(it_ent, r["antecedents"]), medir(it_val, r["antecedents"])
        caida = val["lift"] / ent["lift"]
        filas.append(
            {
                "rango": rango,
                "antecedente": " y ".join(sorted(r["antecedents"])),
                "consecuente": FRAUDE,
                "soporte": r["support"],
                "confianza": r["confidence"],
                "lift": r["lift"],
                "compras_entrenamiento": ent["compras"],
                "fraudes_entrenamiento": ent["fraudes"],
                "compras_validacion": val["compras"],
                "fraudes_validacion": val["fraudes"],
                "confianza_validacion": val["confianza"],
                "lift_validacion": val["lift"],
                "lift_validacion_sobre_entrenamiento": caida,
                "estable": bool(caida >= 1 - cfg_r["max_caida_lift"]),
            }
        )
    return pd.DataFrame(filas)


# ---------------------------------------------------------------------- paso
def _base(client, cfg: dict, log) -> pd.DataFrame:
    (_, ini, _), (_, _, fin_val) = rangos(cfg)[0], rangos(cfg)[1]
    sql = leer_sql(
        "11_reglas_transacciones.sql",
        cfg,
        {"dia_inicio": str(ini), "dia_fin": str(fin_val)},
    )
    base = ejecutar(client, sql, log).to_dataframe()
    log.info("  compras de entrenamiento y validación: %s", f"{len(base):,}")
    return base


def _comprobar_con_limpieza(
    client, cfg: dict, ent: pd.DataFrame, cortes: dict, log
) -> None:
    """El día del DW y los cortes del importe reproducen la partición y los atípicos de la limpieza."""
    limpio = tabla(cfg, "prep", cfg["tablas_prep"]["analitico_limpio"])
    q = dict(
        next(
            iter(
                ejecutar(
                    client,
                    f"""SELECT COUNTIF(particion = 'entrenamiento') AS filas,
                               COUNTIF(particion = 'entrenamiento' AND importe_atipico = 'bajo') AS bajo,
                               COUNTIF(particion = 'entrenamiento' AND importe_atipico = 'alto') AS alto
                        FROM `{limpio}`""",
                    log,
                )
            )
        ).items()
    )
    tramo = tramo_importe(ent["monto_usd"], cortes)
    propios = {
        "filas": len(ent),
        "bajo": int((tramo == TRAMOS[0]).sum()),
        "alto": int((tramo == TRAMOS[4]).sum()),
    }
    log.info(
        "  entrenamiento: %s compras; atípicos bajos %s y altos %s (limpieza: %s, %s, %s)",
        f"{propios['filas']:,}",
        f"{propios['bajo']:,}",
        f"{propios['alto']:,}",
        f"{q['filas']:,}",
        f"{q['bajo']:,}",
        f"{q['alto']:,}",
    )
    assert propios["filas"] == q["filas"], (
        "El entrenamiento del DW no coincide con la partición de la limpieza"
    )
    for lado in (
        "bajo",
        "alto",
    ):  # un empate exacto en el límite puede caer distinto por redondeo
        assert abs(propios[lado] - q[lado]) <= 2, (
            f"Los atípicos {lado}s no coinciden con la limpieza"
        )


def figura_reglas(
    filtradas: pd.DataFrame,
    redundantes: pd.DataFrame,
    top: pd.DataFrame,
    prevalencia: float,
    cfg: dict,
    log,
) -> None:
    import matplotlib.pyplot as plt
    from eda.figuras import TEXTO_2  # estilo común de las figuras del proyecto
    from matplotlib.ticker import PercentFormatter

    fig, ax = plt.subplots(figsize=(9, 5))
    ax.scatter(
        redundantes["support"],
        redundantes["confidence"],
        s=10,
        color=TEXTO_2,
        alpha=0.35,
        marker="x",
        linewidths=0.8,
        label=f"Redundantes, descartadas ({len(redundantes)})",
    )
    puntos = ax.scatter(
        filtradas["support"],
        filtradas["confidence"],
        c=filtradas["lift"],
        cmap="viridis",
        s=26,
        alpha=0.85,
        edgecolors="none",
    )
    fig.colorbar(
        puntos, ax=ax, label="Lift (veces la tasa de fraude del entrenamiento)"
    )
    orden = filtradas.sort_values(
        ["lift", "confidence", "support"], ascending=False
    ).head(len(top))
    for rango, (_, r) in enumerate(orden.iterrows(), start=1):
        ax.scatter(
            r["support"],
            r["confidence"],
            s=90,
            facecolors="none",
            edgecolors="black",
            linewidths=1.2,
        )
        ax.annotate(
            str(rango),
            (r["support"], r["confidence"]),
            xytext=(5, 4),
            textcoords="offset points",
            fontsize=8,
        )
    ax.axhline(prevalencia, color=TEXTO_2, linestyle="--", linewidth=1)
    ax.annotate(
        f"Tasa de fraude del entrenamiento: {prevalencia:.2%}",
        (ax.get_xlim()[1], prevalencia),
        xytext=(-4, 4),
        textcoords="offset points",
        ha="right",
        fontsize=8,
        color=TEXTO_2,
    )
    ax.set_xscale("log")
    ax.xaxis.set_major_formatter(PercentFormatter(1, decimals=2))
    ax.yaxis.set_major_formatter(PercentFormatter(1))
    ax.set_xlabel(
        "Soporte: compras con el antecedente y fraude (% del entrenamiento, escala log)"
    )
    ax.set_ylabel("Confianza: tasa de fraude entre las compras con el antecedente")
    ax.legend(loc="upper right")
    ax.set_title(
        f"{len(filtradas)} reglas útiles concluyen fraude; las {len(top)} de mayor lift, numeradas"
    )
    carpeta = (RAIZ / cfg["reglas"]["figuras"]).resolve()
    carpeta.mkdir(parents=True, exist_ok=True)
    ruta = carpeta / "r01_reglas_dispersion.png"
    fig.savefig(ruta, dpi=150, bbox_inches="tight")
    plt.close(fig)
    log.info("  -> %s", ruta.name)


def minar_reglas(base: pd.DataFrame, cfg: dict, log) -> dict:
    """Todo el análisis a partir de la tabla base (entrenamiento y validación); no usa BigQuery.

    Solo la partición de entrenamiento entra a los cortes del importe y a FP-Growth; la
    validación solo se usa para medir la estabilidad de las reglas ya elegidas.
    """
    cfg_r = cfg["reglas"]
    partes = separar(base, cfg, columna_dia="dia")
    ent, val = partes[cfg_r["particion_minado"]], partes[cfg_r["particion_estabilidad"]]

    cortes = cortes_importe(ent["monto_usd"], cfg["limpieza"]["iqr_k"])
    log.info(
        "  cortes del importe (USD): %s",
        ", ".join(f"{k} {v:,.2f}" for k, v in cortes.items()),
    )
    it_ent = items(ent, cortes, cfg_r["franjas_horarias"])
    it_val = items(val, cortes, cfg_r["franjas_horarias"])
    trans = tabla_transaccional(it_ent)
    n = len(trans)
    log.info(
        "  tabla transaccional: %s compras x %d ítems distintos",
        f"{n:,}",
        trans.shape[1],
    )

    sens, itemsets = sensibilidad(trans, cfg_r)
    for _, f in sens.iterrows():
        log.info(
            "  soporte %.4f, confianza %.2f: %6d reglas, %5d concluyen fraude, %4d tras filtros%s",
            f["soporte_min"],
            f["confianza_min"],
            f["reglas"],
            f["concluyen_fraude"],
            f["no_redundantes"],
            "  <- elegida" if f["elegida"] else "",
        )

    s, c = cfg_r["soporte_elegido"], cfg_r["confianza_elegida"]
    filtradas, conteo, redundantes = filtrar(
        reglas_un_consecuente(itemsets, n, s, c),
        itemsets[itemsets["support"] >= s],
        n,
        cfg_r["min_antecedente"],
        cfg_r["mejora_minima"],
        con_redundantes=True,
    )
    assert len(filtradas) > 0, "La combinación elegida no deja ninguna regla útil"
    if len(filtradas) < cfg_r["top"]:
        log.warning(
            "  solo %d reglas pasan los filtros (se pidieron %d)",
            len(filtradas),
            cfg_r["top"],
        )
    top = principales(filtradas, it_ent, it_val, cfg_r)
    prevalencia = float((it_ent["fraude"] == FRAUDE).mean())
    for _, r in top.iterrows():
        log.info(
            "  %2d. %s -> fraude: confianza %.1f %%, lift %.2f (validación %.2f)%s",
            r["rango"],
            r["antecedente"],
            100 * r["confianza"],
            r["lift"],
            r["lift_validacion"],
            "" if r["estable"] else "  INESTABLE",
        )
    resumen = {
        "transacciones_entrenamiento": n,
        "transacciones_validacion": len(it_val),
        "items_distintos": int(trans.shape[1]),
        "prevalencia_entrenamiento": prevalencia,
        "prevalencia_validacion": float((it_val["fraude"] == FRAUDE).mean()),
        "cortes_importe_usd": cortes,
        "soporte_elegido": s,
        "confianza_elegida": c,
        "filtros": conteo,
        "reglas_estables_en_validacion": int(top["estable"].sum()),
    }
    return {
        "sensibilidad": sens,
        "filtradas": filtradas,
        "redundantes": redundantes,
        "principales": top,
        "frecuencia": trans.sum().sort_values(ascending=False),
        "resumen": resumen,
        "entrenamiento": ent,
        "cortes": cortes,
    }


def guardar(res: dict, cfg: dict, log) -> None:
    """CSV y resumen en salidas/reglas y la figura en la carpeta de imágenes de E3."""
    cfg_r = cfg["reglas"]
    carpeta = RAIZ / cfg_r["salidas"]
    carpeta.mkdir(parents=True, exist_ok=True)
    n = res["resumen"]["transacciones_entrenamiento"]
    res["sensibilidad"].to_csv(carpeta / "sensibilidad.csv", index=False)
    res["principales"].to_csv(carpeta / "reglas_principales.csv", index=False)
    f = res["filtradas"]
    pd.DataFrame(
        {
            "antecedente": f["antecedents"].map(lambda a: " y ".join(sorted(a))),
            "soporte": f["support"],
            "confianza": f["confidence"],
            "lift": f["lift"],
            "compras_antecedente": (f["antecedent support"] * n).round().astype(int),
        }
    ).sort_values("lift", ascending=False).to_csv(
        carpeta / "reglas_filtradas.csv", index=False
    )
    res["frecuencia"].rename("compras").rename_axis("item").to_csv(
        carpeta / "items_frecuencia.csv"
    )
    (carpeta / "resumen.json").write_text(
        json.dumps(res["resumen"], ensure_ascii=False, indent=2), encoding="utf-8"
    )
    log.info("  -> %s (5 archivos)", cfg_r["salidas"])
    figura_reglas(
        f,
        res["redundantes"],
        res["principales"],
        res["resumen"]["prevalencia_entrenamiento"],
        cfg,
        log,
    )
    from .tablas import reglas_md

    reglas_md(cfg, log)


def reglas(client, cfg: dict, log) -> None:
    base = _base(client, cfg, log)
    res = minar_reglas(base, cfg, log)
    _comprobar_con_limpieza(client, cfg, res["entrenamiento"], res["cortes"], log)
    guardar(res, cfg, log)
