<!-- Generado por el pipeline (src/tablas.py) a partir de pipeline/salidas: no editar a mano -->

| Dato | Valor |
| :--- | :--- |
| Transacciones (compras de entrenamiento, días 1 a 120) | 414,542 |
| Compras de validación para medir estabilidad (días 121 a 150) | 83,571 |
| Ítems distintos | 26 |
| Tasa de fraude en entrenamiento / validación | 3.52 % / 3.41 % |
| Cortes del importe (USD): atípico bajo, Q1, Q3, atípico alto | 8.65, 42.95, 125.00, 620.63 |
| Reglas con la combinación elegida → concluyen fraude → antecedente ≥ mínimo → no redundantes | 28,049 → 340 → 327 → 49 |
| Reglas principales estables en validación | 10 de 10 |

: Datos de la tabla transaccional y de los filtros {#tbl-reglas-datos}
