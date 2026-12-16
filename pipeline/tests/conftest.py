"""Datos y configuración compartidos por las pruebas.

Las pruebas no usan BigQuery ni los archivos de data/sample/: generan sus propios datos
pequeños, con la forma mínima que necesita cada función (día relativo, importe, etiqueta).
"""

import numpy as np
import pandas as pd
import pytest
from src.config import cargar_config

DIAS_IEEE = cargar_config()["esperado"][
    "ieee_dias_relativos"
]  # 182: último día relativo de la fuente


def generar_transacciones(semilla: int, filas_por_dia: int = 20) -> pd.DataFrame:
    """Transacciones inventadas para los días 1 a 182, reproducibles con la semilla."""
    rng = np.random.default_rng(semilla)
    dias = np.repeat(np.arange(1, DIAS_IEEE + 1), filas_por_dia)
    n = dias.size
    return pd.DataFrame(
        {
            "TransactionID": np.arange(1, n + 1),
            "dia_relativo": dias,
            "TransactionAmt": np.round(rng.lognormal(mean=4.2, sigma=1.0, size=n), 2),
            "isFraud": (rng.random(n) < 0.035).astype(int),
        }
    )


@pytest.fixture(scope="session")
def cfg() -> dict:
    """La configuración real del pipeline (pipeline/config.yaml)."""
    return cargar_config()


@pytest.fixture
def transacciones(cfg) -> pd.DataFrame:
    return generar_transacciones(cfg["semilla"])
