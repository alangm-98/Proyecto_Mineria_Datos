<!-- Generado por el pipeline (src/tablas.py) a partir de pipeline/salidas: no editar a mano -->

| Modelo y orden | Revisadas | Fraudes | Legítimas | Legítimas de importe alto | Legítimas del resto | Importe alto entre las legítimas revisadas |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| trivial (azar) | 643 | 26 | 617 | 170 | 447 | 27.6 % |
| mayor importe | 643 | 19 | 624 | 624 | 0 | 100.0 % |
| boosting, orden por probabilidad | 643 | 571 | 72 | 14 | 58 | 19.4 % |
| boosting, orden por pérdida esperada | 643 | 343 | 300 | 298 | 2 | 99.3 % |

: A quién llegan las revisiones en la validación; importe alto: más de 125.00 USD (entre todas las compras legítimas, 23.8 % es de importe alto) {#tbl-modelado-friccion}
