---
arquetipo: "2"
fuentes:
  scripts/exclusions.py: b01405d7cfc6
  tests/test_exclusions.py: 3ebf444ced65
revisado: 2026-11-30
---
# exclusions

Exclusiones persistentes de los orígenes de un destino (`<destino>/.ai/exclusions.toml`): las
lee `snapshot_sources`, `doc_trace` y `db_trace`, y se gestionan con los subcomandos `add`,
`remove`, `list` y `check`. Sin red.

## 1. Arquitectura y Diseño

```mermaid
flowchart TD
    accTitle: Módulo exclusions y sus consumidores
    accDescr: El fichero .ai/exclusions.toml lo leen load_rules y lo escriben write_rules; patterns_for filtra por origen e is_excluded decide por ruta; snapshot_sources, doc_trace y db_trace importan esas funciones; la CLI ofrece add, remove, list y check.
    F[(".ai/exclusions.toml")] --> LR[load_rules · validate]
    WR[write_rules · render] --> F
    CLI["main · add / remove / list / check"] --> LR & WR
    LR --> PF[patterns_for / rules_for]
    PF --> IE[is_excluded]
    IE --> SS["snapshot_sources · sync_source"]
    IE --> DT["doc_trace · changed_files"]
    IE --> DB["db_trace · import_pages"]
```

Módulo standalone (solo stdlib: `tomllib`, `fnmatch`). Lo importan los otros scripts como
`scripts.exclusions` (tests, paquete) o, ejecutados como script, como `exclusions` añadiendo su
carpeta a `sys.path` (también con `python -I`). El fichero se escribe sin dependencias: las
cadenas se serializan con `json.dumps`, cuya sintaxis es una cadena básica TOML válida.

`is_excluded` normaliza la ruta a POSIX y prueba con `fnmatch.fnmatchcase` la ruta y cada una
de sus carpetas antecesoras: así un patrón de carpeta excluye todo su contenido sin exigir `/**`.

## 2. Modelo de Datos / Contratos

### API pública

| Función/Clase | Firma simplificada | Descripción | Retorna |
|---|---|---|---|
| `ExclusionError` | `Exception` | Fichero inválido o regla mal formada | — |
| `Rule` | `dataclass(frozen)`: `origin`, `pattern`, `reason`, `since` | Una exclusión | — |
| `normalize` | `normalize(path) -> str` | POSIX, sin `./` inicial ni `/` final | Ruta |
| `validate` | `validate(rule) -> Rule` | Normaliza y valida; `ExclusionError` si falta algo o sale del origen | Regla |
| `load_rules` | `load_rules(root) -> tuple[Rule, ...]` | Lee `.ai/exclusions.toml`; `()` si no existe | Reglas |
| `rules_for` / `patterns_for` | `(rules, origin) -> tuple` | Reglas o patrones del origen y de `*` | Tupla |
| `is_excluded` | `is_excluded(path, patterns, ignore_case=False) -> bool` | La ruta o una carpeta antecesora encaja | `bool` |
| `render` / `write_rules` | `render(rules) -> str`, `write_rules(root, rules) -> Path` | TOML determinista ordenado por origen y patrón | Texto / ruta |
| `add_rule` | `add_rule(rules, rule) -> (rules, nueva)` | Añade o actualiza (mismo origen y patrón) | Tupla |
| `remove_rule` | `remove_rule(rules, origin, pattern) -> rules` | `ExclusionError` si no existe | Reglas |
| `format_rules` | `format_rules(rules) -> str` | Texto `[exclusions] …` para consola | Texto |
| `main` | `main(argv=None) -> int` | CLI | Código de salida |

### Contrato de entrada

| Parámetro | Tipo | Descripción | Restricciones |
|---|---|---|---|
| `--root` | `Path` | Raíz del destino | Obligatorio |
| `add <origen> <patrón> --reason` | subcomando | Añade o actualiza | Motivo obligatorio; `--date` opcional (`YYYY-MM-DD`) |
| `remove <origen> <patrón>` | subcomando | Retira | La exclusión debe existir |
| `list [--origin]` | subcomando | Muestra | — |
| `check` | subcomando | Valida | — |

### Contrato de salida

```toml
[[excluir]]
origen = "kuniv_wiki"
patron = "Gestión-Usuarios/**"
motivo = "Credenciales de usuarios"
desde = "2026-11-30"
```

Códigos: `0` correcto (o fichero inexistente en `check`), `2` error (`[exclusions] ERROR: …`
por stderr).

### Errores y casos especiales

| Caso | Comportamiento |
|---|---|
| TOML inválido o `excluir` que no es lista de tablas | `ExclusionError`; resultado 2 |
| Regla sin `origen`, `patron`, `motivo` o con `desde` mal formado | `ExclusionError` |
| Patrón vacío, `.`, absoluto (`/x`, `C:/x`) o con `..` | `ExclusionError` |
| Regla repetida (mismo origen y patrón) en el fichero | `ExclusionError` |
| `remove` de una regla inexistente | `ExclusionError`; resultado 2 |
| Fichero inexistente | Sin exclusiones; `check` devuelve 0 |
| Consumidores con fichero inválido | `snapshot_sources`: error en ese origen (2); `doc_trace baseline/changes` y `db_trace select`: 2 |

## 3. Componentes y Clases

| Componente | Responsabilidad |
|---|---|
| `FILE`, `ALL_ORIGINS`, `HEADER` | Ruta `.ai/exclusions.toml`, comodín `*` y cabecera del fichero |
| `_cmd_add`, `_cmd_remove`, `_cmd_list`, `_cmd_check`, `_parser` | Capa CLI |

## 4. Dependencias y Requisitos

| Dependencia | Propósito | Requerida | Comportamiento sin ella |
|---|---|---|---|
| Python ≥ 3.11 (`tomllib`) | Leer el TOML | Sí | No arranca |

## 5. Ejemplos Relacionados

- [Ejemplo: Exclusiones Persistentes](../examples/exclusions_usage.md) — excluir credenciales y
  adjuntos de una wiki y ver cómo `snapshot_sources sync` los da de baja.

## 6. Verificación y Tests

| Test | Qué verifica | Tipo |
|---|---|---|
| `test_is_excluded` | Carpetas, comodines, separador Windows, mayúsculas | unitario |
| `test_add_list_remove_roundtrip` | Escritura ordenada, normalización, filtro y retirada | integración |
| `test_add_rejects_invalid_rules`, `test_invalid_file_is_reported` | Validación | unitario |
| `test_snapshot_sync_skips_and_retires_excluded_files` | Aplicación en `snapshot_sources` | integración |
| `test_doc_trace_ignores_excluded_paths` | Aplicación en `doc_trace` (y URL sin credenciales) | integración |
| `test_db_select_skips_excluded_objects` | Aplicación en `db_trace` | integración |

??? note "Evidencia"

    | Elemento | Fuente | Confianza |
    |---|---|---|
    | API y formato | `scripts/exclusions.py` | ✅ |
    | Consumidores | `scripts/snapshot_sources.py::sync_source`, `scripts/doc_trace.py::changed_files`, `scripts/db_trace.py::import_pages`, `scripts/kit.py::check` | ✅ |
    | Tests | `tests/test_exclusions.py` | ✅ |
