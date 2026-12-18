"""Reglas de asociación: tabla transaccional, filtros y minado solo con entrenamiento."""

import logging

import numpy as np
import pandas as pd
import pytest
from conftest import DIAS_IEEE
from src import reglas as R

LOG = logging.getLogger("pruebas")


def base_compras(
    semilla: int, filas_por_dia: int = 60, hasta_dia: int = 150
) -> pd.DataFrame:
    """Compras inventadas con la forma de la tabla base del DW, con un patrón sembrado:
    producto C con tarjeta de crédito tiene más fraude."""
    rng = np.random.default_rng(semilla)
    dias = np.repeat(np.arange(1, hasta_dia + 1), filas_por_dia)
    n = dias.size
    producto = rng.choice(list("WCRHS"), n, p=[0.6, 0.2, 0.1, 0.06, 0.04])
    tarjeta = rng.choice([1, 2, 0], n, p=[0.7, 0.29, 0.01])
    p = 0.02 + 0.25 * ((producto == "C") & (tarjeta == 2))
    return pd.DataFrame(
        {
            "transaccion_id": np.arange(n),
            "dia": dias,
            "hora": rng.integers(0, 24, n),
            "producto_cd": producto,
            "tipo_tarjeta_key": tarjeta,
            "dispositivo_key": np.where(producto == "W", 0, rng.choice([1, 2, 3], n)),
            "es_gratuito": pd.array(
                rng.choice([True, False, None], n), dtype="boolean"
            ),
            "monto_usd": np.round(rng.lognormal(4.2, 1.0, n), 2),
            "es_fraude": (rng.random(n) < p).astype(int),
        }
    )


@pytest.fixture
def cfg_reglas(cfg):
    """La configuración real, con umbrales que dejan reglas en datos pequeños."""
    c = {**cfg, "reglas": {**cfg["reglas"], "min_antecedente": 50, "top": 3}}
    c["reglas"]["soportes"] = [0.01, 0.005, 0.002]
    c["reglas"]["soporte_elegido"] = 0.005
    return c


def test_cada_compra_tiene_un_item_por_atributo(cfg):
    base = base_compras(cfg["semilla"], hasta_dia=10)
    cortes = R.cortes_importe(base["monto_usd"], cfg["limpieza"]["iqr_k"])
    trans = R.tabla_transaccional(
        R.items(base, cortes, cfg["reglas"]["franjas_horarias"])
    )
    assert (trans.sum(axis=1) == len(R.ATRIBUTOS)).all()
    assert trans.columns.is_unique


def test_tramos_del_importe_en_los_limites():
    cortes = {"atipico_bajo": 10.0, "q1": 50.0, "q3": 100.0, "atipico_alto": 500.0}
    tramos = R.tramo_importe([9.99, 10.0, 50.0, 100.0, 500.0, 500.01], cortes)
    assert list(tramos) == [
        "atípico bajo",
        "bajo",
        "medio",
        "medio",
        "alto",
        "atípico alto",
    ]


def test_las_franjas_horarias_cubren_las_24_horas(cfg):
    assert len(R.franja(np.arange(24), cfg["reglas"]["franjas_horarias"])) == 24


def test_redundante_se_descarta_y_la_interaccion_se_conserva():
    """{C, crédito} -> fraude mejora a C y a crédito; {C, mañana} -> fraude no mejora a C."""
    filas = []
    for producto, tarjeta, hora, n, fraudes in [
        ("C", "crédito", "mañana", 100, 30),
        ("C", "crédito", "noche", 100, 30),
        ("C", "débito", "mañana", 100, 5),
        ("C", "débito", "noche", 100, 5),
        ("W", "crédito", "mañana", 300, 6),
        ("W", "débito", "noche", 300, 6),
    ]:
        filas += [(producto, tarjeta, hora, int(i < fraudes)) for i in range(n)]
    d = pd.DataFrame(filas, columns=["p", "t", "h", "f"])
    trans = pd.get_dummies(
        pd.DataFrame(
            {
                "p": "producto=" + d["p"],
                "t": "tarjeta=" + d["t"],
                "h": "hora=" + d["h"],
                "f": np.where(d["f"] == 1, R.FRAUDE, "fraude=no"),
            }
        ),
        prefix="",
        prefix_sep="",
    ).astype(bool)
    itemsets = R.minar(trans, 0.01)
    r = R.reglas_un_consecuente(itemsets, len(trans), 0.01, 0.05)
    filtradas, conteo = R.filtrar(r, itemsets, len(trans), 50, 0.10)
    antecedentes = set(filtradas["antecedents"])
    assert frozenset({"producto=C", "tarjeta=crédito"}) in antecedentes
    assert frozenset({"producto=C", "hora=mañana"}) not in antecedentes
    assert conteo["no_redundantes"] < conteo["concluyen_fraude"]


def test_las_reglas_se_minan_solo_con_entrenamiento(cfg_reglas):
    """Un patrón que solo existe en validación no aparece en las reglas; alterar la
    validación no cambia la sensibilidad, las reglas ni los cortes del importe."""
    base = base_compras(cfg_reglas["semilla"])
    res = R.minar_reglas(base, cfg_reglas, LOG)

    alterada = base.copy()
    en_val = alterada["dia"] > 120
    alterada.loc[en_val, "es_fraude"] = (
        alterada.loc[en_val, "producto_cd"] == "S"
    ).astype(int)
    alterada.loc[en_val, "monto_usd"] *= 50
    extra = (
        alterada[en_val]
        .head(500)
        .assign(transaccion_id=lambda d: d["transaccion_id"] + 10**6)
    )
    res_alt = R.minar_reglas(pd.concat([alterada, extra]), cfg_reglas, LOG)

    pd.testing.assert_frame_equal(res["sensibilidad"], res_alt["sensibilidad"])
    pd.testing.assert_frame_equal(res["filtradas"], res_alt["filtradas"])
    assert res["cortes"] == res_alt["cortes"]
    assert not any("producto=S" in a for a in res_alt["filtradas"]["antecedents"])
    # la validación sí cambia: es donde se mide la estabilidad
    assert not res["principales"]["lift_validacion"].equals(
        res_alt["principales"]["lift_validacion"]
    )


def test_el_patron_sembrado_es_la_regla_principal(cfg_reglas):
    res = R.minar_reglas(base_compras(cfg_reglas["semilla"]), cfg_reglas, LOG)
    primera = res["principales"].iloc[0]
    assert {"producto=C", "tarjeta=crédito"} <= set(primera["antecedente"].split(" y "))
    assert primera["lift"] > 2 and primera["estable"]
    assert res["sensibilidad"]["elegida"].sum() == 1


def test_dias_hasta_la_validacion_no_incluyen_prueba(cfg_reglas):
    """La tabla base de las reglas no necesita días de prueba; si llegan, no se usan."""
    base = base_compras(cfg_reglas["semilla"], hasta_dia=DIAS_IEEE)
    res = R.minar_reglas(base, cfg_reglas, LOG)
    assert res["resumen"]["transacciones_validacion"] == 60 * 30
    assert res["resumen"]["transacciones_entrenamiento"] == 60 * 120
