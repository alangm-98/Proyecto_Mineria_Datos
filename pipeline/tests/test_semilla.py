"""Reproducibilidad con la semilla de config.yaml.

Por ahora cubre la generación de datos y la partición. Cuando exista el paso modelado,
se agrega aquí que dos entrenamientos con la misma semilla den los mismos puntajes.
"""

import pandas as pd
from src import particion as P

from conftest import generar_transacciones


def test_la_semilla_es_un_entero_fijo(cfg):
    assert isinstance(cfg["semilla"], int)


def test_misma_semilla_mismos_datos_y_misma_particion(cfg):
    a = generar_transacciones(cfg["semilla"])
    b = generar_transacciones(cfg["semilla"])
    pd.testing.assert_frame_equal(a, b)
    for n in P.ORDEN:
        pd.testing.assert_frame_equal(P.separar(a, cfg)[n], P.separar(b, cfg)[n])
    assert P.bloques_validacion(cfg) == P.bloques_validacion(cfg)


def test_otra_semilla_otros_datos(cfg):
    a = generar_transacciones(cfg["semilla"])
    b = generar_transacciones(cfg["semilla"] + 1)
    assert not a["TransactionAmt"].equals(b["TransactionAmt"])
