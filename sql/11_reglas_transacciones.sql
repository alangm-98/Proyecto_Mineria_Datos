-- Tabla base de las reglas de asociación: una fila por compra del DW, con los
-- atributos que se vuelven ítems. Lee solo del esquema estrella de E1.
--   dia:  día relativo de IEEE-CIS, DIV(segundo_relativo, 86400), igual que en la limpieza
--   hora: hora del día, residuo de segundo_relativo entre 86,400 (no depende del
--         supuesto de fecha, pero la referencia de la fuente no se publica)
-- ${dia_inicio} y ${dia_fin} vienen de la sección particion de config.yaml.
SELECT
    h.transaccion_id,
    DIV(h.segundo_relativo, 86400) AS dia,
    DIV(MOD(h.segundo_relativo, 86400), 3600) AS hora,
    p.producto_cd,
    h.tipo_tarjeta_key,
    h.dispositivo_key,
    c.es_gratuito,
    h.monto_usd,
    h.es_fraude
FROM `${proyecto}.${dw}.hechos_transaccion` AS h
JOIN `${proyecto}.${dw}.dim_producto` AS p ON p.producto_key = h.producto_key
JOIN `${proyecto}.${dw}.dim_dominio_correo` AS c ON c.dominio_correo_key = h.dominio_correo_key
WHERE DIV(h.segundo_relativo, 86400) BETWEEN ${dia_inicio} AND ${dia_fin}
ORDER BY h.transaccion_id
