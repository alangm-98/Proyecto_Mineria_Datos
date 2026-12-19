<!-- Generado por el pipeline (src/tablas.py) a partir de pipeline/salidas: no editar a mano -->

| Modelo y orden | Precisión (aciertos) | Recall | F1 | Monto cubierto | Veces la tasa | PR-AUC | ROC-AUC |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| trivial (azar) | 4.16 % ± 2.07 | 0.94 % ± 0.44 | 1.53 % ± 0.72 | 0.93 % ± 0.20 | 1.22 ± 0.58 | 0.034 ± 0.003 | 0.500 ± 0.000 |
| mayor importe | 2.80 % ± 2.20 | 0.64 % ± 0.51 | 1.04 % ± 0.83 | 8.37 % ± 5.17 | 0.83 ± 0.67 | 0.042 ± 0.007 | 0.515 ± 0.012 |
| boosting, orden por probabilidad | 88.28 % ± 7.92 | 20.00 % ± 2.16 | 32.57 % ± 3.22 | 13.48 % ± 1.81 | 25.99 ± 2.85 | 0.561 ± 0.112 | 0.916 ± 0.021 |
| boosting, orden por pérdida esperada | 52.73 % ± 13.44 | 11.83 % ± 2.65 | 19.31 % ± 4.42 | 35.14 % ± 6.26 | 15.37 ± 3.47 | 0.561 ± 0.112 | 0.916 ± 0.021 |

: Líneas base y modelo en validación, tramo diario de 0.75 % (media ± DE de 5 bloques de 6 días) {#tbl-modelado-comparacion}
