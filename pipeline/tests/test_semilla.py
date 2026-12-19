"""Reproducibilidad con la semilla de config.yaml.

Cubre la generación de datos, la partición y el entrenamiento del boosting.
"""

import numpy as np
import pandas as pd
from conftest import generar_transacciones

from src import particion as P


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


def test_misma_semilla_mismo_modelo(cfg):
    """Dos entrenamientos con la misma semilla dan las mismas probabilidades."""
    from test_modelado import PARAMS, analitico

    from src import modelado as M

    df = analitico(cfg["semilla"])
    (m1, p1), (m2, p2) = M.entrenar(df, cfg, PARAMS), M.entrenar(df, cfg, PARAMS)
    sonda = p1.aplicar(df.head(1000))
    np.testing.assert_array_equal(
        m1.predict_proba(sonda), m2.predict_proba(p2.aplicar(df.head(1000)))
    )
