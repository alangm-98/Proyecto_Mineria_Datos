## Qué cambia

<!-- Una o dos frases: qué hace este PR y por qué. Lista de archivos o módulos que toca. -->

## Cómo se probó

<!-- Comando exacto y resultado observado (conteos, pruebas en verde, tiempo). -->

```
comando
```

Resultado:

## Uso de IA

<!-- Qué generó o editó una herramienta de IA (herramienta y modelo), y qué verificó el autor:
     se ejecutó, se compararon cifras, se revisaron supuestos. Si no se usó, decirlo. -->

- Herramienta y modelo:
- Qué generó:
- Qué se verificó y cómo:

## Qué debe revisar el revisor

<!-- Puntos concretos: lógica, supuestos, fuga de información (¿algo se ajusta fuera de
     entrenamiento?), casos límite, cifras que deben coincidir con E2. -->

-

## Lista de comprobación

- [ ] La rama está al día con `main` (`git fetch origin` y `git merge origin/main`)
- [ ] No hay credenciales, llaves ni datos reales de IEEE-CIS en el diff
- [ ] No incluye `docs/` (el sitio se recompila en un PR aparte)
- [ ] Los parámetros nuevos están en `config.yaml`, no escritos en el código
- [ ] Comentarios y README documentan el código y los datos, no la conversación
- [ ] Las salidas en `pipeline/salidas/` son solo las que genera este paso
