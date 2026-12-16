"""Partición temporal por día relativo.

Los rangos se leen de la sección `particion` de config.yaml, la misma que usa el paso
limpieza para escribir la columna `particion` de analitico_limpio. Este módulo no define
rangos propios: solo los valida y los aplica en Python (modelado, reglas y pruebas).
"""

import numpy as np
import pandas as pd

ORDEN = ("entrenamiento", "validacion", "prueba")


def rangos(cfg: dict) -> list[tuple[str, int, int]]:
    """Rangos (nombre, día inicial, día final) en orden de tiempo.

    Valida que estén los tres conjuntos, que empiecen en el día 1, que sean contiguos
    (sin hueco ni traslape), que vayan en el orden entrenamiento, validación, prueba y que
    terminen en el último día de la fuente (`esperado.ieee_dias_relativos`).
    """
    part = cfg["particion"]
    assert set(part) == set(ORDEN), (
        f"La partición debe tener {ORDEN}; tiene {sorted(part)}"
    )
    bloques = sorted(
        ((n, int(i), int(f)) for n, (i, f) in part.items()), key=lambda b: b[1]
    )
    assert tuple(n for n, _, _ in bloques) == ORDEN, (
        "Los conjuntos no van en orden de tiempo"
    )
    assert bloques[0][1] == 1, "La partición debe empezar en el día 1"
    for n, i, f in bloques:
        assert i <= f, f"El rango de {n} está invertido: {i} > {f}"
    for (_, _, fin), (n, ini, _) in zip(bloques, bloques[1:]):
        assert ini == fin + 1, f"Hueco o traslape antes de {n}"
    dias = int(cfg["esperado"]["ieee_dias_relativos"])
    assert bloques[-1][2] == dias, f"La partición debe terminar en el día {dias}"
    return bloques


def asignar(dias, cfg: dict) -> np.ndarray:
    """Nombre del conjunto de cada día relativo. Falla si un día queda fuera de los rangos."""
    dias = np.asarray(dias)
    salida = np.full(dias.shape, None, dtype=object)
    for n, i, f in rangos(cfg):
        salida[(dias >= i) & (dias <= f)] = n
    fuera = np.unique(dias[pd.isna(salida)])
    assert fuera.size == 0, f"Días fuera de la partición: {fuera[:10].tolist()}"
    return salida


def separar(
    df: pd.DataFrame, cfg: dict, columna_dia: str = "dia_relativo"
) -> dict[str, pd.DataFrame]:
    """Divide un DataFrame en los tres conjuntos según el día relativo de cada fila."""
    etiqueta = asignar(df[columna_dia].to_numpy(), cfg)
    return {n: df[etiqueta == n] for n in ORDEN}


def bloques_validacion(cfg: dict) -> list[tuple[int, int]]:
    """Bloques contiguos e iguales de la validación, para la media ± desviación estándar.

    Con validación 121–150 y bloques de 6 días: (121, 126), (127, 132), ..., (145, 150).
    Falla si el tamaño no divide exactamente los días de validación.
    """
    tam = int(cfg["modelado"]["bloque_validacion_dias"])
    _, ini, fin = next(b for b in rangos(cfg) if b[0] == "validacion")
    dias = fin - ini + 1
    assert tam > 0 and dias % tam == 0, (
        f"Bloques de {tam} días no dividen los {dias} días de validación"
    )
    return [(d, d + tam - 1) for d in range(ini, fin + 1, tam)]
