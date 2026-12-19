"""Clasificación: preparación sin fuga, tramo igual al del DataMart y medidas en rango."""

import logging
import math

import numpy as np
import pandas as pd
import pytest
from src import modelado as M

LOG = logging.getLogger("pruebas")


def analitico(
    semilla: int, filas_por_dia: int = 40, hasta_dia: int = 150
) -> pd.DataFrame:
    """Compras inventadas con la forma de analitico_reducido (pocas columnas), con señal sembrada:
    el producto C, la columna V1 y los importes bajos tienen más fraude."""
    rng = np.random.default_rng(semilla)
    dias = np.repeat(np.arange(1, hasta_dia + 1), filas_por_dia)
    n = dias.size
    producto = rng.choice(list("WCRHS"), n, p=[0.6, 0.2, 0.1, 0.06, 0.04])
    importe = np.round(rng.lognormal(4.2, 1.0, n), 2).astype("float32")
    v1 = rng.normal(size=n).astype("float32")
    v1[rng.random(n) < 0.3] = np.nan
    logit = (
        -3.5 + 1.5 * (producto == "C") + 1.0 * np.nan_to_num(v1) + 0.8 * (importe < 9)
    )
    return pd.DataFrame(
        {
            "TransactionID": np.arange(n),
            "isFraud": (rng.random(n) < 1 / (1 + np.exp(-logit))).astype(int),
            "TransactionDT": dias * 86400,
            "dia_relativo": dias,
            "fecha": pd.Timestamp("2017-12-01") + pd.to_timedelta(dias, "D"),
            "hora": rng.integers(0, 24, n),
            "TransactionAmt": importe,
            "log_importe": np.log(importe),
            "ProductCD": producto,
            "P_emaildomain": rng.choice(
                ["gmail.com", "yahoo.com", "hotmail.com", None], n
            ),
            "tiene_identidad": pd.array(producto != "W", dtype="boolean"),
            "M1": pd.array(rng.choice([True, False, None], n), dtype="boolean"),
            "V1": v1,
            "particion": "x",
            "posible_duplicado": None,
            "importe_atipico": None,
            "card1": rng.integers(1000, 18000, n),
        }
    )


@pytest.fixture
def cfg_mod(cfg):
    """Configuración real con una búsqueda mínima, para que las pruebas tarden segundos."""
    m = {
        **cfg["modelado"],
        "rejilla": {
            "learning_rate": [0.1],
            "max_leaf_nodes": [15],
            "max_iter": [20, 40],
        },
        "max_categorias": 2,
    }
    return {**cfg, "modelado": m}


PARAMS = {"learning_rate": 0.1, "max_leaf_nodes": 15, "max_iter": 30}


def test_la_preparacion_y_el_modelo_solo_aprenden_del_entrenamiento(cfg_mod):
    """Alterar la validación (valores, categorías nuevas, filas agregadas) no cambia ni las
    categorías aprendidas ni las probabilidades del modelo."""
    df = analitico(cfg_mod["semilla"])
    modelo, prep = M.entrenar(df, cfg_mod, PARAMS)

    alterado = df.copy()
    val = alterado["dia_relativo"] > 120
    alterado.loc[val, "isFraud"] = 1
    alterado.loc[val, "V1"] = 99.0
    alterado.loc[val, "P_emaildomain"] = "nuevo.com"
    extra = (
        alterado[val]
        .head(300)
        .assign(TransactionID=lambda d: d["TransactionID"] + 10**6)
    )
    modelo2, prep2 = M.entrenar(pd.concat([alterado, extra]), cfg_mod, PARAMS)

    assert prep.categorias == prep2.categorias
    assert "nuevo.com" not in prep2.categorias["P_emaildomain"]
    sonda = df.head(2000)
    np.testing.assert_array_equal(
        modelo.predict_proba(prep.aplicar(sonda)),
        modelo2.predict_proba(prep2.aplicar(sonda)),
    )


def test_las_columnas_excluidas_no_entran_al_modelo(cfg_mod):
    _, prep = M.entrenar(analitico(cfg_mod["semilla"]), cfg_mod, PARAMS)
    assert not set(cfg_mod["modelado"]["excluir"]) & set(prep.columnas)
    assert "isFraud" not in prep.columnas


def test_categoria_no_vista_pasa_a_otros(cfg_mod):
    df = analitico(cfg_mod["semilla"])
    _, prep = M.entrenar(df, cfg_mod, PARAMS)
    x = prep.aplicar(df.head(3).assign(P_emaildomain=["nuevo.com", None, "gmail.com"]))
    assert x["P_emaildomain"].tolist()[0] == M.OTROS
    assert pd.isna(x["P_emaildomain"].tolist()[1])


def test_el_tramo_se_calcula_como_en_la_vista_del_datamart():
    """CEIL(tramo × compras del día) por día; empates por TransactionID."""
    df = pd.DataFrame(
        {
            "dia_relativo": [1] * 401 + [2] * 10,
            "TransactionID": np.arange(411),
            "isFraud": [1] * 5 + [0] * 406,
            "TransactionAmt": np.ones(411, dtype="float32"),
        }
    )
    dias = M.tramo_por_dia(df, np.zeros(len(df)), 0.0075)  # todos empatados
    assert dias["en_tramo"].tolist() == [
        math.ceil(0.0075 * 401),
        math.ceil(0.0075 * 10),
    ]
    assert (
        dias.loc[0, "fraudes_tramo"] == 4
    )  # los 4 primeros TransactionID del día 1 son fraude


def test_las_medidas_quedan_en_rango_y_el_orden_perfecto_cubre_mas(cfg):
    df = analitico(cfg["semilla"], hasta_dia=30)
    rng = np.random.default_rng(cfg["semilla"])
    perfecto = df["isFraud"] * df["TransactionAmt"]
    medidas = {
        n: M.medidas_tramo(M.tramo_por_dia(df, p, cfg["tramo_revisado"]))
        for n, p in {"azar": rng.random(len(df)), "perfecto": perfecto}.items()
    }
    for m in medidas.values():
        for clave in ("aciertos", "recall", "f1", "monto_cubierto"):
            assert 0 <= m[clave] <= 1
        assert m["veces_azar"] >= 0
    assert medidas["perfecto"]["monto_cubierto"] >= medidas["azar"]["monto_cubierto"]


def test_el_modelado_no_acepta_la_particion_de_prueba(cfg_mod):
    with pytest.raises(AssertionError, match="prueba"):
        M.modelar(
            analitico(cfg_mod["semilla"], filas_por_dia=5, hasta_dia=182), cfg_mod, LOG
        )


def test_el_modelado_compara_con_las_lineas_base(cfg_mod):
    res = M.modelar(analitico(cfg_mod["semilla"]), cfg_mod, LOG)
    assert set(res["comparacion"]) == {
        "trivial (azar)",
        "mayor importe",
        "boosting, orden por probabilidad",
        "boosting, orden por pérdida esperada",
    }
    assert len(res["busqueda"]) == 2  # 1 x 1 x 2 combinaciones
    assert res["bloques"]["bloque"].nunique() == 5
    for med in res["comparacion"].values():
        assert (
            0 <= med["monto_cubierto"]["media"] <= 1
            and med["monto_cubierto"]["de"] >= 0
        )
    clases = pd.DataFrame(
        {
            "particion": ["entrenamiento"],
            "compras": [10],
            "fraudes": [1],
            "tasa_fraude": [0.1],
        }
    )
    j = M.metricas_json(res, cfg_mod, clases)
    assert j["hiperparametros_elegidos"] == res["elegidos"]
    assert "prueba" in j["evaluado_en"]


def test_el_tramo_separa_las_legitimas_por_importe():
    """Fricción: legítimas revisadas y, de ellas, las de importe mayor que el corte."""
    df = pd.DataFrame(
        {
            "dia_relativo": [1] * 200,
            "TransactionID": np.arange(200),
            "isFraud": [1, 0, 0, 0] + [0] * 196,
            "TransactionAmt": np.array(
                [500, 300, 20, 400] + [10] * 196, dtype="float32"
            ),
        }
    )
    puntaje = np.r_[[4, 3, 2, 1], np.zeros(196)]
    dias = M.tramo_por_dia(
        df, puntaje, 0.02, corte_alto=100.0
    )  # CEIL(0.02 × 200) = 4 revisadas
    fila = dias.iloc[0]
    assert fila["en_tramo"] == 4 and fila["fraudes_tramo"] == 1
    assert fila["legitimas_tramo"] == 3
    assert (
        fila["legitimas_importe_alto_tramo"] == 2
    )  # 300 y 400 USD; 20 USD es del resto
    assert (
        fila["legitimas_importe_alto"] == 2
    )  # en todo el día solo hay dos legítimas altas
    m = M.medidas_tramo(dias)
    assert m["legitimas_importe_alto"] == pytest.approx(2 / 3)


def test_la_friccion_cuadra_y_su_corte_sale_del_entrenamiento(cfg_mod):
    """Revisadas = fraudes + legítimas; legítimas = importe alto + resto; alterar los importes
    de validación no cambia el corte de importe alto."""
    df = analitico(cfg_mod["semilla"])
    res = M.modelar(df, cfg_mod, LOG)
    f = res["friccion"]
    assert (f["revisadas"] == f["fraudes_revisados"] + f["legitimas_revisadas"]).all()
    assert (
        f["legitimas_revisadas"]
        == f["legitimas_revisadas_importe_alto"] + f["legitimas_revisadas_resto"]
    ).all()
    assert f["pct_importe_alto_entre_legitimas_revisadas"].between(0, 1).all()

    alterado = df.copy()
    alterado.loc[alterado["dia_relativo"] > 120, "TransactionAmt"] *= 100
    assert (
        M.modelar(alterado, cfg_mod, LOG)["corte_importe_alto"]
        == res["corte_importe_alto"]
    )
