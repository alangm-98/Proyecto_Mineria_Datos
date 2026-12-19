"""Partición temporal sin fuga: rangos de config.yaml y separación de los conjuntos."""

import copy
import re

import numpy as np
import pandas as pd
import pytest
from conftest import DIAS_IEEE

from src import particion as P
from src.limpieza import _particion


def test_config_real_cubre_los_182_dias_en_orden_y_sin_traslape(cfg):
    """La sección particion de config.yaml: contigua, del día 1 al 182, en orden de tiempo."""
    bloques = P.rangos(cfg)
    assert [n for n, _, _ in bloques] == ["entrenamiento", "validacion", "prueba"]
    assert bloques[0][1] == 1
    assert bloques[-1][2] == DIAS_IEEE
    for (_, _, fin), (_, ini, _) in zip(bloques, bloques[1:]):
        assert ini == fin + 1  # ni hueco ni traslape
    dias = np.concatenate([np.arange(i, f + 1) for _, i, f in bloques])
    assert np.array_equal(dias, np.arange(1, DIAS_IEEE + 1))


def test_misma_particion_que_la_columna_de_limpieza(cfg):
    """particion.py y el CASE con que limpieza escribe la columna particion usan los mismos rangos."""
    sql = _particion(cfg)
    en_sql = [
        (n, int(i), int(f))
        for i, f, n in re.findall(r"BETWEEN (\d+) AND (\d+) THEN '(\w+)'", sql)
    ]
    assert en_sql == P.rangos(cfg)


@pytest.mark.parametrize(
    "particion, mensaje",
    [
        (
            {"entrenamiento": [1, 120], "validacion": [115, 150], "prueba": [151, 182]},
            "traslape",
        ),
        (
            {"entrenamiento": [1, 120], "validacion": [122, 150], "prueba": [151, 182]},
            "Hueco",
        ),
        (
            {"entrenamiento": [121, 150], "validacion": [1, 120], "prueba": [151, 182]},
            "orden",
        ),
        ({"entrenamiento": [1, 120], "validacion": [121, 182]}, "debe tener"),
        (
            {"entrenamiento": [2, 120], "validacion": [121, 150], "prueba": [151, 182]},
            "día 1",
        ),
        (
            {"entrenamiento": [1, 120], "validacion": [121, 150], "prueba": [151, 180]},
            "terminar en el día",
        ),
    ],
)
def test_rechaza_particiones_mal_formadas(cfg, particion, mensaje):
    c = copy.deepcopy(cfg)
    c["particion"] = particion
    with pytest.raises(AssertionError, match=mensaje):
        P.rangos(c)


def test_cada_fila_queda_en_un_solo_conjunto_y_en_orden(cfg, transacciones):
    partes = P.separar(transacciones, cfg)
    assert sum(len(p) for p in partes.values()) == len(transacciones)
    ids = [set(p["TransactionID"]) for p in partes.values()]
    assert not (ids[0] & ids[1] or ids[0] & ids[2] or ids[1] & ids[2])
    ent, val, pru = (partes[n]["dia_relativo"] for n in P.ORDEN)
    assert ent.max() < val.min() and val.max() < pru.min()


def test_dia_fuera_de_la_particion_detiene_el_proceso(cfg):
    with pytest.raises(AssertionError, match="fuera de la partición"):
        P.asignar([0, 50, DIAS_IEEE + 1], cfg)


def test_entrenamiento_no_cambia_si_se_alteran_validacion_y_prueba(cfg, transacciones):
    """Alterar, quitar o agregar filas posteriores al entrenamiento no cambia el entrenamiento."""
    antes = P.separar(transacciones, cfg)["entrenamiento"]

    alterado = transacciones.copy()
    _, ini_val, _ = P.rangos(cfg)[1]
    despues = alterado["dia_relativo"] >= ini_val
    alterado.loc[despues, "TransactionAmt"] *= 100
    alterado.loc[despues, "isFraud"] = 1 - alterado.loc[despues, "isFraud"]
    alterado = alterado.drop(alterado[despues].index[::2])
    # filas nuevas en el primer día de validación y en el último de prueba
    extra = alterado[alterado["dia_relativo"].isin([ini_val, DIAS_IEEE])].assign(
        TransactionID=lambda d: d["TransactionID"] + 10**6
    )
    assert (extra["dia_relativo"] == ini_val).any()
    alterado = pd.concat([alterado, extra], ignore_index=False)

    ahora = P.separar(alterado, cfg)["entrenamiento"]
    pd.testing.assert_frame_equal(antes, ahora)


def test_bloques_de_validacion(cfg):
    bloques = P.bloques_validacion(cfg)
    _, ini, fin = P.rangos(cfg)[1]
    tam = cfg["modelado"]["bloque_validacion_dias"]
    assert bloques[0][0] == ini and bloques[-1][1] == fin
    assert all(f - i + 1 == tam for i, f in bloques)
    for (_, f), (i, _) in zip(bloques, bloques[1:]):
        assert i == f + 1


def test_bloques_que_no_dividen_la_validacion_fallan(cfg):
    c = copy.deepcopy(cfg)
    c["modelado"]["bloque_validacion_dias"] = 7
    with pytest.raises(AssertionError, match="no dividen"):
        P.bloques_validacion(c)
