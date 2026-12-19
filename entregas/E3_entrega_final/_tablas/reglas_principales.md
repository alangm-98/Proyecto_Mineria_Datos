<!-- Generado por el pipeline (src/tablas.py) a partir de pipeline/salidas: no editar a mano -->

| # | Antecedente | Consecuente | Soporte | Confianza | Lift | Compras (ent. / val.) | Lift en validación |
| ---: | :--- | :--- | ---: | ---: | ---: | ---: | ---: |
| 1 | dispositivo=móvil · importe=alto · producto=H | fraude=sí | 0.098 % | 31.0 % | 8.81 | 1,315 / 134 | 8.10 |
| 2 | dispositivo=móvil · hora=06-11 h · tarjeta=crédito | fraude=sí | 0.069 % | 28.4 % | 8.06 | 1,007 / 114 | 13.38 |
| 3 | hora=06-11 h · producto=C | fraude=sí | 0.154 % | 24.8 % | 7.04 | 2,570 / 353 | 9.64 |
| 4 | dispositivo=móvil · hora=06-11 h · importe=bajo | fraude=sí | 0.069 % | 24.3 % | 6.90 | 1,169 / 133 | 5.95 |
| 5 | dispositivo=móvil · hora=18-23 h · producto=C · tarjeta=crédito | fraude=sí | 0.136 % | 24.0 % | 6.81 | 2,349 / 466 | 4.28 |
| 6 | importe=alto · producto=H | fraude=sí | 0.170 % | 22.0 % | 6.23 | 3,206 / 289 | 5.28 |
| 7 | dispositivo=móvil · producto=C · tarjeta=crédito | fraude=sí | 0.370 % | 21.3 % | 6.05 | 7,201 / 1,460 | 5.08 |
| 8 | dispositivo=móvil · hora=06-11 h | fraude=sí | 0.122 % | 20.4 % | 5.78 | 2,484 / 288 | 8.65 |
| 9 | hora=00-05 h · importe=medio · producto=C · tarjeta=crédito | fraude=sí | 0.109 % | 19.4 % | 5.51 | 2,331 / 418 | 7.72 |
| 10 | importe=alto · producto=C · tarjeta=crédito | fraude=sí | 0.054 % | 19.2 % | 5.45 | 1,167 / 182 | 8.70 |

: Las 10 reglas de mayor lift que concluyen fraude, con su estabilidad en validación {#tbl-reglas-principales}
