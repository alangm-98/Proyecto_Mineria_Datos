"""Tablas de las páginas: se generan desde las salidas guardadas, sin BigQuery."""

import json
import logging

from src import tablas
from src.config import RAIZ

LOG = logging.getLogger("pruebas")
ARCHIVOS = [
    "reglas_datos.md",
    "reglas_sensibilidad.md",
    "reglas_principales.md",
    "modelado_particion.md",
    "modelado_comparacion.md",
    "modelado_busqueda.md",
    "modelado_capacidad.md",
    "modelado_friccion.md",
]


def test_las_tablas_salen_de_las_salidas_del_pipeline(cfg, tmp_path):
    c = {**cfg, "tablas_paginas": {"carpeta": str(tmp_path)}}
    tablas.generar(c, LOG)
    for nombre in ARCHIVOS:
        texto = (tmp_path / nombre).read_text(encoding="utf-8")
        assert texto.startswith("<!-- Generado por el pipeline")
        assert "{#tbl-" in texto  # título y etiqueta para citarla con @tbl-…

    # la cifra principal de la tabla es la de metrics.json, con el mismo redondeo
    metricas = json.loads(
        (RAIZ / cfg["modelado"]["salidas"] / "metrics.json").read_text(encoding="utf-8")
    )
    med = metricas["comparacion"]["boosting, orden por pérdida esperada"][
        "monto_cubierto"
    ]
    assert tablas.media_de(med) in (tmp_path / "modelado_comparacion.md").read_text(
        encoding="utf-8"
    )


def test_formato_de_cifras():
    assert tablas.pct(0.351355) == "35.14 %"
    assert tablas.entero(414542) == "414,542"
    assert (
        tablas.media_de({"media": 15.3748, "de": 3.4743}, en_pct=False)
        == "15.37 ± 3.47"
    )
