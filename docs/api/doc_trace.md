---
arquetipo: "2"
fuentes:
  scripts/doc_trace.py: e15ea8d9ffb0
  tests/test_doc_trace.py: 5ab241d5a5e7
revisado: 2026-11-30
---
# doc_trace

Trazabilidad determinista entre la documentación y el código: sella huellas SHA256 de las fuentes en el frontmatter de cada página, detecta páginas desactualizadas (drift), cruza criterios de aceptación con tests reales, genera `llms.txt` desde el `nav` de `mkdocs.yml` y comprueba que las decisiones humanas de los registros de cobertura (Arquetipo 13) se reflejan en la documentación.

## 1. Arquitectura y Diseño

```mermaid
flowchart TD
    accTitle: Subcomandos de doc_trace y sus funciones
    accDescr: main despacha a cuatro subcomandos; drift y stamp comparten la lectura del frontmatter y el cálculo de huellas, matrix cruza criterios con los IDs de test y llms recorre el nav; la lectura YAML es común a frontmatter y llms.
    CLI[main · argparse] --> sdrift & sstamp & smatrix & sllms
    subgraph sdrift[drift]
        DR[check_drift]
    end
    subgraph sstamp[stamp]
        ST[stamp_page] --> FF[format_frontmatter]
    end
    subgraph smatrix[matrix]
        CC[collect_criteria] --> BM[build_matrix]
        CT[collect_test_ids · ast] --> BM
    end
    subgraph sllms[llms]
        BL[build_llms_txt] --> NV[_nav_entries + _page_url]
    end
    DR & ST --> RM[read_page_meta]
    DR & ST --> FP[fingerprint]
    RM & BL --> Y[_load_yaml · PyYAML]
```

Script standalone sin dependencias de otros módulos del proyecto. Cada subcomando es una
función `_cmd_*` que delega en funciones puras sobre `Path`, de modo que los tests las
ejercitan con repositorios temporales sin red; `baseline` y `changes` usan además git local.

### Modo incremental (`baseline` y `changes`)

```mermaid
flowchart TD
    accTitle: Modo incremental de doc_trace
    accDescr: baseline guarda el commit del origen en el estado del destino; changes lo lee, pide a git los ficheros cambiados desde ese commit, descarta los artefactos de la documentación y cruza cada ruta con las citas de las páginas; sin baseline utilizable termina con código 3.
    B[_cmd_baseline] --> TB["take_baseline · git rev-parse"]
    TB --> WB[write_baseline]
    WB --> ST[(".ai/doc_state.json")]
    C[_cmd_changes] --> CC[check_changes]
    ST --> CC
    CC -- "sin baseline utilizable" --> X[código 3 · modo completo]
    CC --> CF["changed_files · git diff -z"]
    CF --> DP[documentation_paths excluye artefactos]
    DP --> PC["pages_citing · cita o mención"]
    PC --> LE[linked_examples]
    LE --> FC[format_changes · código 0 o 1]
```

`baseline` se ejecuta en el CIERRE de `/document-project` y `changes` al empezar la Fase 1.
Las rutas de git y las citas se comparan en POSIX y relativas a la raíz del origen
(`git diff --relative`), aunque el origen sea una subcarpeta de un repositorio.

`--path` (repetible) limita ambos subcomandos a un alcance transversal dentro del origen: los
pathspecs se pasan a `git diff` y `git ls-files` en lugar de `.` (`DEFAULT_PATHS`), tras
normalizarlos con `_normalize_path`: sin espacios ni saltos de línea en los extremos (un `\r`
final de una lista CRLF), `\` → `/`, sin `./` inicial ni `/` final; los valores en blanco se
ignoran. `baseline` los guarda ordenados en `rutas`, solo si difieren de `.` (el formato anterior
sigue siendo válido); sin `--path`, `baseline` conserva las `rutas` ya guardadas del origen
(`stored_paths`) y `--path .` las quita; `changes` normaliza también las rutas guardadas (baselines anteriores a
0.13.1 con `\r`), las reutiliza sin `--path` y, con `--path`, exige que coincidan como conjunto.

### Decisiones de cobertura (`decisions`)

```mermaid
flowchart TD
    accTitle: Subcomando decisions de doc_trace
    accDescr: decisions lee las fichas de los registros docs/decisiones y las líneas de las demás páginas que citan IDs COB fuera de código; valida cada ficha y cruza las decididas con sus filas para producir hallazgos y un informe con código 0 o 1.
    D[_cmd_decisions] --> CD[check_decisions]
    PR["parse_registers · *_decisiones.md"] --> CD
    CR["collect_coverage_rows · IDs COB fuera de código"] --> CD
    CD --> VE["_validate_entry · invalid / incomplete"]
    CD --> RP["_reflection_problem · unreflected"]
    CD --> FD[format_decisions · código 0 o 1]
```

`decisions` aplica la regla del Arquetipo 13 (`DOCUMENTATION_STANDARD.md` §3.18). Lee solo
Markdown: ignora los bloques de código y el código en línea (`_code_free_lines`), así que la
documentación puede mostrar el formato sin generar hallazgos. Nunca escribe en los registros.

## 2. Modelo de Datos / Contratos

### API pública

| Función/Clase | Firma simplificada | Descripción | Retorna |
|---|---|---|---|
| `PageMeta` | `dataclass(frozen)`: `page`, `archetype`, `sources: dict[str, str]`, `reviewed`, `registers: dict[str, str]` | Frontmatter de trazabilidad; `registers` = registros de decisiones enlazados (ruta relativa a la página → huella) | — |
| `DriftFinding` | `dataclass(frozen)`: `page`, `source`, `status` | Fuente o registro desactualizado; `status` ∈ `stale` \| `missing` \| `outside_repo` \| `unsealed` (registro enlazado sin sellar) | — |
| `CriterionRow` | `dataclass(frozen)`: `page`, `criterion`, `tests: tuple[str, ...]` | Fila `AC-xx` de una página funcional | — |
| `fingerprint` | `fingerprint(path) -> str` | SHA256 truncado a `HASH_LENGTH` (12) con CRLF→LF; en `.md` excluye el frontmatter | Huella hex |
| `read_page_meta` | `read_page_meta(page) -> PageMeta \| None` | Lee el frontmatter; `None` si no hay o no declara `fuentes` ni `decisiones` | `PageMeta` o `None` |
| `linked_registers` | `linked_registers(page) -> list[str]` | Registros que la página enlaza desde IDs `COB-…` fuera de código, con la ruta del enlace normalizada | Rutas relativas a la página |
| `format_frontmatter` | `format_frontmatter(meta, extra=None) -> str` | Serializa el frontmatter con fuentes y registros ordenados (omite la clave vacía); `extra`, líneas de otras claves tras `arquetipo` | Bloque `---…---\n` |
| `stamp_page` | `stamp_page(page, repo_root, *, sources=None, archetype=None, reviewed=None) -> PageMeta` | Recalcula huellas de fuentes y de registros enlazados y reescribe el frontmatter conservando el cuerpo y las claves que no gestiona (`ambito`, metadatos MADR…) con su arquetipo; sin `--source` basta con que enlace un registro | `PageMeta` escrito |
| `check_drift` | `check_drift(docs_dir, repo_root) -> list[DriftFinding]` | Recorre `docs_dir/**/*.md`: compara huellas de fuentes (desde `repo_root`) y de registros (desde la página) y detecta registros enlazados sin sellar | Hallazgos en orden estable |
| `collect_test_ids` | `collect_test_ids(tests_dir, repo_root) -> set[str]` | Ids `tests/x.py::test_y` y `::Clase::test_y` vía `ast` (sin importar los tests) | Conjunto de ids |
| `collect_criteria` | `collect_criteria(functional_dir) -> list[CriterionRow]` | Filas `\| AC-xx \|` de `functional_dir/*.md`; tests de la última celda si la fila tiene ≥5 celdas | Filas |
| `build_matrix` | `build_matrix(criteria, test_ids, repo_root) -> tuple[str, list[str]]` | Matriz Markdown por página, totales, tests inexistentes y tests sin criterio | `(markdown, inexistentes)` |
| `build_llms_txt` | `build_llms_txt(mkdocs_yml, site_url=None) -> str` | `llms.txt` con `site_name`, `site_description` y una sección `##` por grupo del `nav` | Contenido |
| `OriginChange` | `dataclass(frozen)`: `kind`, `path`, `old_path` | Fichero cambiado; `kind` ∈ `A` \| `M` \| `D` \| `R` (`old_path` solo en `R`; las copias cuentan como `A`) | — |
| `OriginBaseline` | `dataclass(frozen)`: `commit`, `branch`, `dirty`, `date`, `paths: tuple[str, ...] = (".",)` | Estado del origen al cerrar la sesión; `commit=None` si no hay git; `paths` = alcance ordenado | — |
| `ChangeReport` | `dataclass(frozen)`: `status`, `reason`, `base`, `changes`, `pages`, `mentions`, `examples` | Resultado de `changes`; `status` ∈ `ok` \| `fallback` | — |
| `take_baseline` | `take_baseline(origin, excluded=(), today=None, paths=DEFAULT_PATHS) -> OriginBaseline` | `HEAD`, rama (con HEAD desacoplado, la única rama local o remota que apunta a él — `_detached_ref`; si no es única, `HEAD`) y cambios pendientes dentro de `paths` y fuera de `excluded`. `baseline --ref` sobrescribe la rama | `OriginBaseline` |
| `write_baseline` | `write_baseline(state_path, name, baseline) -> None` | Escribe la entrada del origen (con `rutas` si `paths` no es `(".",)`) y la versión de doc_ia; conserva los demás orígenes | — |
| `stored_paths` | `stored_paths(entry) -> tuple[str, ...]` | `rutas` de la entrada de un origen, normalizadas y ordenadas | `()` si no hay alcance |
| `origin_location` | `origin_location(root, name, entry) -> Path \| None` | Clon de un origen en el destino: `ruta` del baseline, `_staging/<nombre>` o el repositorio de `_staging/` cuyo remoto coincide con `url` | Ruta o `None` |
| `origin_dirs` | `origin_dirs(root) -> tuple[Path, ...]` | Clones de todos los orígenes de `.ai/doc_state.json`; `drift` y `stamp` buscan en ellos las fuentes que no están bajo `--root` | Tupla |
| `read_state` | `read_state(state_path) -> dict[str, Any]` | Lee `.ai/doc_state.json` | `{}` si no existe |
| `changed_files` | `changed_files(origin, base, excluded=(), paths=DEFAULT_PATHS) -> list[OriginChange] \| None` | `git diff --name-status -z -M --relative <base> -- <paths>` + ficheros sin seguimiento en `paths` | Cambios ordenados o `None` si git falla |
| `documentation_paths` | `documentation_paths(origin, docs_dir) -> tuple[str, ...]` | Artefactos de la documentación dentro del origen (`docs/`, `DOC_ARTIFACTS`) | Rutas POSIX relativas al origen |
| `pages_citing` | `pages_citing(docs_dir, paths, name) -> tuple[dict, dict]` | Por ruta: páginas que la citan (frontmatter o bloque «Evidencia») y páginas que solo la mencionan | `(citas, menciones)` |
| `linked_examples` | `linked_examples(pages, docs_dir) -> tuple[Path, ...]` | Ejemplos enlazados desde las páginas de `api/` afectadas | Rutas de ejemplos |
| `check_changes` | `check_changes(origin, docs_dir, state_path, name, scope=None) -> ChangeReport` | Valida el baseline (y que `scope`, si se da, coincida con sus `rutas`) y compone el informe | `ChangeReport` |
| `format_changes` | `format_changes(report, name, root) -> str` | Informe Markdown para el INVENTARIO | Markdown |
| `DecisionEntry` | `dataclass(frozen)`: `register`, `cid`, `line`, `fields: dict[str, str]`; propiedades `decision`, `pending`, `detected`, `result` | Ficha `COB-<ÁMBITO>-<NNN>`; campos por nombre normalizado (minúsculas, sin `*`); sin decisión cuenta como `Pendiente` | — |
| `CoverageRow` | `dataclass(frozen)`: `page`, `cid`, `line`, `text`, `symbol`; propiedad `is_coverage` | Línea que cita un ID fuera de código; `is_coverage` si es fila de tabla con símbolo o «No aplica» | — |
| `DecisionFinding` | `dataclass(frozen)`: `kind`, `cid`, `path`, `line`, `detail` | `kind` ∈ `duplicate` \| `orphan_ref` \| `orphan_entry` \| `invalid` \| `incomplete` \| `unreflected` \| `mismatch` | — |
| `DecisionReport` | `dataclass(frozen)`: `entries`, `findings` | Fichas únicas y hallazgos ordenados por ruta y línea | — |
| `parse_registers` | `parse_registers(decisions_dir) -> list[DecisionEntry]` | Fichas de `*_decisiones.md` (encabezado `##`–`####` con el ID y tabla Campo/Valor) | Fichas; `[]` si no hay carpeta |
| `collect_coverage_rows` | `collect_coverage_rows(docs_dir, decisions_dir) -> list[CoverageRow]` | Líneas de `docs_dir/**/*.md` (sin `decisions_dir`) con IDs `COB-…` | Filas en orden estable |
| `check_decisions` | `check_decisions(docs_dir, decisions_dir) -> DecisionReport` | Valida fichas y cruza las decididas con sus filas | `DecisionReport` |
| `format_decisions` | `format_decisions(report, root) -> str` | Resumen por registro, pendientes y tabla de hallazgos | Markdown |
| `main` | `main(argv=None) -> int` | CLI con subcomandos `drift`, `stamp`, `matrix`, `llms`, `decisions`, `baseline`, `changes` | Código de salida |

### Contrato de entrada

| Parámetro | Tipo | Descripción | Restricciones |
|---|---|---|---|
| `--root` | `Path` | Raíz del repositorio (opción global, antes del subcomando) | Por defecto, el padre de `scripts/` |
| `drift --docs` | `Path` | Carpeta de documentación | Por defecto `<--root>/docs` |
| `stamp pages` | `Path` (1..n) | Páginas a sellar | Deben existir |
| `stamp --source` | `str` (repetible) | Fuente relativa a `--root` | Dentro del repositorio y existente; si se omite, se reutilizan las del frontmatter; si se indica, sustituye la lista completa (no añade) |
| `stamp --archetype` / `--date` | `str` | Arquetipo y fecha `YYYY-MM-DD` | Por defecto, el arquetipo actual y la fecha del día |
| `matrix --docs` / `--tests` / `--output` | `Path` | Carpetas de docs y tests; fichero de salida opcional | Por defecto `<--root>/docs` y `<--root>/tests`; lee `--docs/functional/*.md` (no recursivo) |
| `llms --config` / `--output` / `--site-url` / `--check` | `Path` / `str` / flag | Configuración MkDocs, destino, URL base, modo comprobación | Por defecto `<root>/mkdocs.yml`, `<docs_dir>/llms.txt` de ese config y `site_url` del config |
| `baseline` / `changes --origin` | `Path` | Raíz del origen documentado | Obligatorio; puede ser una subcarpeta de un repositorio |
| `baseline` / `changes --name` | `str` | Clave del origen en el estado | Por defecto, el nombre de la carpeta del origen (regla de `_fuentes/`) |
| `baseline` / `changes --docs` / `--state` | `Path` | Docs y estado del destino | Por defecto `<--root>/docs` y `<--root>/.ai/doc_state.json` |
| `baseline` / `changes --path` | `str` (repetible) | Pathspec de git relativo al origen: alcance transversal Por defecto, las `rutas` guardadas (o `.` si no hay) en `baseline` y en `changes`; `--path .` quita el alcance en `baseline`; en `changes`, debe coincidir con las guardadas |
| `changes --output` | `Path` | Fichero Markdown del informe | Por defecto, stdout |
| `decisions --docs` / `--output` | `Path` | Docs del destino y fichero Markdown del informe | Por defecto `<--root>/docs` (registros en `<docs>/decisiones/`) y stdout |

### Contrato de salida

- Frontmatter escrito por `stamp`: `arquetipo` entre comillas, `fuentes` ordenadas
  alfabéticamente, `revisado`, saltos de línea LF.
- `baseline` y `changes` aplican las exclusiones persistentes del origen (`.ai/exclusions.toml`
  de `--root`, por `--name`): los cambios en rutas excluidas no cuentan como pendientes ni como
  cambios; las exclusiones activas se listan por stderr; un fichero inválido → código `2`.
- `drift`: una línea `[doc_trace] <status> <página> ← <fuente>` por hallazgo.
- `matrix`: Markdown a stdout o a `--output` (crea el directorio padre).
- `baseline`: `.ai/doc_state.json` con `{"doc_ia": <versión>, "origenes": {<nombre>: {"commit",
  "rama", "sucio", "fecha"}}}`, `"url"` (desde 0.14.0: remoto `origin` sin credenciales, si lo
  hay), `"ruta"` (desde 0.14.1: carpeta del clon relativa a `--root`, si está dentro) y, solo con `--path`, `"rutas": [<pathspecs ordenados>]`;
  orígenes ordenados, UTF-8 y LF; código `0` (también sin git, con `commit: null`). Con
  `--path` imprime además `[doc_trace] <nombre>: alcance <rutas>`.
- `changes`: tabla `| Cambio | Fichero | Lo citan (Evidencia) | Lo mencionan |` y listas de
  páginas a revisar, páginas que solo lo mencionan, ejemplos enlazados y ficheros sin página;
  código `0` sin cambios, `1` con cambios, `3` sin baseline utilizable.
- `decisions`: tabla `| Registro | Fichas | Pendientes | Decididas |`, lista de pendientes y
  tabla `| Tipo | ID | Ubicación | Detalle |`; código `0` sin hallazgos (las pendientes no
  cuentan) y `1` con hallazgos (resumen por stderr). Sin registros ni IDs, código `0`.
- `llms`: URLs absolutas con `site_url`; con `use_directory_urls: true`, `x.md` → `x/` e
  `index.md` → raíz de su carpeta; sin `site_url`, rutas relativas. Las entradas del `nav`
  que no son `.md` se omiten y las páginas de primer nivel van a "Páginas principales".

### Errores y casos especiales

| Caso | Comportamiento |
|---|---|
| Fuente con `../` fuera de `--root` | `drift`: hallazgo `outside_repo` sin leer el fichero; `stamp`: `ValueError` → código `1` |
| `stamp` sin `--source` ni fuentes previas | `ValueError("sin fuentes")` → código `1` |
| Fuente inexistente al sellar | `ValueError` → código `1` |
| Página inexistente al sellar | `OSError` capturado en `_cmd_stamp` → `[doc_trace] ERROR:` y código `1` |
| Etiquetas `!!python/name:` o `!ENV` en `mkdocs.yml` | Se ignoran (`_load_yaml` con `SafeLoader` derivado) |
| `mkdocs.yml` sin `nav` | `ValueError` capturado en `_cmd_llms` → `[doc_trace] ERROR:` y código `1` |
| Consola no UTF-8 (cp1252) | Solo al ejecutarse como script, stdout/stderr se reconfiguran a UTF-8 |
| `changes`: sin entrada, `commit: null`, commit fuera del historial o versión menor de doc_ia distinta | `ChangeReport("fallback", motivo)` → motivo por stderr y código `3` |
| `changes --path` distinto de las `rutas` del baseline (o de `.` si no hay), tras normalizar `\` → `/`, `./` inicial y `/` final | `ChangeReport("fallback", "alcance --path distinto del baseline (<rutas>)")` → código `3` |
| Destino dentro del origen | `docs/`, `.ai/`, `_fuentes/`, `mkdocs.yml`, `VER_DOCUMENTACION.md` y `VIEW_DOCS.md` no cuentan como cambios ni como cambios pendientes |
| Rutas con caracteres no ASCII | `git … -z` evita el entrecomillado de `core.quotepath` |
| git ausente o con error | `_git` devuelve `None` (sin excepción); `baseline` guarda `commit: null` |
| `decisions`: ficha inválida o incompleta | Se informa y **no** se comprueba su reflejo (evita hallazgos encadenados) |
| `decisions`: `⚠` sin U+FE0F | Se normaliza al leer (`_last_symbol`); en `🔍 → ✅` cuenta el último símbolo de la fila |
| `decisions`: ID repetido en una página sin ficha | Un único `orphan_ref` por página e ID |

## 3. Componentes y Clases

| Componente | Responsabilidad |
|---|---|
| `PageMeta`, `DriftFinding`, `CriterionRow` | Dataclasses inmutables de transporte entre funciones |
| `_load_yaml` | Único punto de importación de PyYAML (import diferido, sin stubs) |
| `_resolve_source` | Guarda de seguridad: resuelve la ruta y exige `is_relative_to(repo_root)` |
| `_nav_entries`, `_page_url` | Aplanado del `nav` («Grupo › Página») y cálculo de URLs publicadas |
| `_cmd_drift`, `_cmd_stamp`, `_cmd_matrix`, `_cmd_llms`, `_cmd_baseline`, `_cmd_changes`, `_parser` | Capa CLI: argumentos, mensajes `[doc_trace]` y códigos de salida |
| `_git` | Único punto de llamada a git: lista de argumentos sin shell, `-C <origen>`, timeout `GIT_TIMEOUT` (60 s) |
| `split_citations` (pública: la usa `provenance`), `_citation_re` | Zona de citas (frontmatter + bloque «Evidencia») y regex de ruta completa (no sufijo), con o sin prefijo de origen |
| `DecisionEntry`, `CoverageRow`, `DecisionFinding`, `DecisionReport` | Transporte inmutable del subcomando `decisions` |
| `DECISIONS_BY_STATE`, `_validate_entry`, `_reflection_problem` | Vocabulario cerrado por estado, validación de una ficha y comprobación de su reflejo en una fila |
| `_code_free_lines`, `_last_symbol`, `_clean_value` | Líneas sin código, último símbolo de la leyenda y valor vacío (`—`, comentarios HTML) |

## 4. Dependencias y Requisitos

| Dependencia | Propósito | Requerida | Comportamiento sin ella |
|---|---|---|---|
| PyYAML (instalada con `mkdocs`) | Leer frontmatter y `mkdocs.yml` | Para `drift`, `stamp` y `llms` | `ImportError` al ejecutarlos; `matrix` funciona sin ella |
| `ast`, `hashlib`, `re`, `argparse`, `pathlib`, `dataclasses`, `datetime`, `json`, `subprocess`, `tomllib` (stdlib) | Tests vía AST, huellas, regex, CLI, estado y git | Sí | — (siempre disponibles) |
| git (binario) | Historial del origen para `baseline` y `changes` | Solo modo incremental | `baseline` guarda `commit: null`; `changes` → código `3` (modo completo) |

## 5. Ejemplos Relacionados

- [Ejemplo: Auditar la Trazabilidad](../examples/doc_trace_usage.md) — uso de `check_drift`
  y `build_matrix` desde código propio, de los subcomandos con su salida real y de un registro
  de decisiones de cobertura comprobado con `decisions`.

## 6. Verificación y Tests

| Test | Qué verifica | Tipo |
|---|---|---|
| `test_fingerprint_*` (2) | Huella independiente de CRLF/LF y del frontmatter en `.md` | unitario |
| `test_read_page_meta_*` (3) | Sin frontmatter, sin `fuentes` y lectura de los tres campos | unitario |
| `test_stamp_then_no_drift`, `test_stamp_preserves_existing_sources_and_archetype` (2) | Sellado, conservación del cuerpo y reutilización de fuentes/arquetipo | unitario |
| `test_drift_*` (4) | Hallazgos `stale`, `missing` y `outside_repo`; páginas sin sellar ignoradas | unitario |
| `test_stamp_seals_linked_register_and_drift_detects_its_edit`, `test_drift_reports_unsealed_register_link`, `test_stamp_page_that_only_links_registers`, `test_drift_seals_registers_of_external_destination`, `test_register_links_inside_code_are_not_sealed` (5) | Sellado de registros en `decisiones:`, `stale` al editar un registro, `unsealed`, página solo con registros, destino en otro repositorio y enlaces en código ignorados | unitario |
| `test_stamp_rejects_source_outside_repo`, `test_stamp_requires_sources` (2) | Errores de `stamp_page` | unitario |
| `test_stamp_keeps_unmanaged_keys_and_archetype` | Claves propias y arquetipo conservados; idempotente | unitario |
| `test_collect_test_ids_includes_class_methods`, `test_matrix_reports_unknown_and_uncited` (2) | Ids de tests (incluidos métodos de clase), inexistentes y sin citar | unitario |
| `test_main_matrix_exit_code_on_unknown_test` (1) | `matrix` devuelve `1` con un test inexistente | integración (CLI) |
| `test_build_llms_txt_tolerates_python_tags` (1) | Etiquetas `!!python/name:`, URLs con `site_url` y omisión de enlaces externos | unitario |
| `test_main_llms_check_detects_outdated` (1) | `llms --check` antes y después de generar | integración (CLI) |
| `test_main_drift_defaults_follow_root`, `test_main_matrix_defaults_follow_root` (2) | Sin `--docs` ni `--tests`: `drift` y `matrix` usan las carpetas de `--root` | integración (CLI) |
| `test_main_llms_defaults_follow_root` (1) | Sin `--config` ni `--output`: lee `<root>/mkdocs.yml` y escribe en su `docs_dir` | integración (CLI) |
| `test_main_llms_without_nav_returns_error`, `test_main_stamp_missing_page_returns_error` (2) | Errores controlados de la CLI con código `1` | integración (CLI) |
| `test_main_requires_subcommand` (1) | Sin subcomando → `SystemExit(2)` | integración (CLI) |
| `test_baseline_records_clean_head`, `test_write_baseline_keeps_other_origins` (2) | Estado escrito: commit, rama, pendiente, versión; conserva otros orígenes | integración (git local) / unitario |
| `test_changes_*` (4 funciones, 7 casos) | Sin cambios (0), citas/menciones/renombrados/ñ/ejemplos (1), prefijo multiorigen y los cuatro motivos de modo completo (3) | integración (git local) |
| `test_baseline_without_git_then_changes_is_full_mode` (1) | Origen sin git → `commit: null` y `changes` con código 3 | integración (CLI) |
| `test_destination_inside_origin_ignores_its_own_artifacts`, `test_origin_in_subfolder_of_repository_uses_origin_relative_paths` (2) | Artefactos propios excluidos; origen en subcarpeta | integración (git local) |
| `test_changed_files_limited_to_paths`, `test_baseline_with_paths_is_reused_by_changes`, `test_changes_with_different_paths_falls_back`, `test_baseline_without_paths_keeps_legacy_format`, `test_paths_with_carriage_return_are_stripped`, `test_stored_paths_with_carriage_return_still_detect_changes`, `test_baseline_without_paths_reuses_stored_paths`, `test_baseline_path_dot_resets_to_whole_repo` (8) | Alcance `--path`: diff limitado, `rutas` guardadas y reutilizadas (también al repetir `baseline` sin `--path`; `--path .` las quita), alcance distinto → `3`, formato sin `rutas`, `\r` final quitado al guardar y al leer | integración (git local / CLI) |
| `test_decisions_without_registers_is_clean`, `test_pending_card_is_not_a_finding`, `test_decided_*` (4) | Sin registros (0), pendientes sin hallazgo, decisión reflejada, sin reflejar (símbolo o enlace) e incompleta | unitario / integración (CLI) |
| `test_decision_not_allowed_for_state_is_invalid`, `test_bad_date_and_scope_are_invalid`, `test_not_applicable_must_match_and_be_written_in_page` (3) | Hallazgos `invalid` y «No aplica» | unitario |
| `test_duplicate_orphan_entry_and_orphan_ref`, `test_pending_card_with_different_page_symbol_is_mismatch` (2) | `duplicate`, `orphan_entry`, `orphan_ref`, `mismatch` | unitario |
| `test_ids_in_code_are_ignored_and_admonition_rows_are_read`, `test_warning_symbol_without_variation_selector` (2) | Código ignorado, tablas sangradas de admonición y `⚠` sin U+FE0F | unitario |
| `test_main_decisions_exit_1_and_writes_report` (1) | Código `1` e informe en `--output` | integración (CLI) |

Sin cubrir: los mensajes de `drift` y `stamp` por la CLI, `llms` sin `site_url` y la
reconfiguración UTF-8 de la consola.

```bash
python -m pytest tests/test_doc_trace.py -q
```

??? note "Evidencia"

    | Elemento | Fuente | Confianza |
    |---|---|---|
    | `PageMeta`, `DriftFinding`, `CriterionRow` | `scripts/doc_trace.py::PageMeta`, `::DriftFinding`, `::CriterionRow` | ✅ |
    | Huella de 12 hex, CRLF→LF y sin frontmatter en `.md` | `scripts/doc_trace.py::fingerprint`, `::HASH_LENGTH` | ✅ |
    | Lectura del frontmatter | `scripts/doc_trace.py::read_page_meta`, `::FRONTMATTER_RE` | ✅ |
    | Serialización ordenada | `scripts/doc_trace.py::format_frontmatter` | ✅ |
    | Claves propias conservadas | `scripts/doc_trace.py::_unmanaged_frontmatter`, `::STAMP_KEYS` | ✅ |
    | `stamp_page` y sus errores | `scripts/doc_trace.py::stamp_page` | ✅ |
    | Guarda fuera del repositorio | `scripts/doc_trace.py::_resolve_source` | ✅ |
    | `check_drift` y orden estable | `scripts/doc_trace.py::check_drift` | ✅ |
    | Ids de tests vía AST | `scripts/doc_trace.py::collect_test_ids` | ✅ |
    | Filas AC y ≥5 celdas | `scripts/doc_trace.py::collect_criteria`, `::AC_ROW_RE`, `::TEST_ID_RE` | ✅ |
    | Matriz y listas | `scripts/doc_trace.py::build_matrix` | ✅ |
    | `llms.txt`, URLs y omisión de no-`.md` | `scripts/doc_trace.py::build_llms_txt`, `::_page_url`, `::_nav_entries` | ✅ |
    | Etiquetas ignoradas en YAML | `scripts/doc_trace.py::_load_yaml` | ✅ |
    | Errores de `stamp` y `llms` capturados en la CLI | `scripts/doc_trace.py::_cmd_stamp`, `::_cmd_llms`; `tests/test_doc_trace.py::test_main_stamp_missing_page_returns_error`, `::test_main_llms_without_nav_returns_error` | ✅ |
    | Códigos de salida de la CLI | `scripts/doc_trace.py::main`, `::_cmd_drift`, `::_cmd_stamp`, `::_cmd_matrix`, `::_cmd_llms` | ✅ |
    | `matrix` sin PyYAML | `scripts/doc_trace.py::_cmd_matrix` (no llama a `_load_yaml`) | ✅ |
    | Reconfiguración UTF-8 solo en `__main__` | `scripts/doc_trace.py` (bloque `if __name__ == "__main__"`) | ✅ |
    | Modo incremental: estado, diff y cruce con citas | `scripts/doc_trace.py::take_baseline`, `::write_baseline`, `::changed_files`, `::pages_citing`, `::check_changes`, `::format_changes` | ✅ |
    | Exclusión de artefactos de la documentación | `scripts/doc_trace.py::documentation_paths`, `::DOC_ARTIFACTS` | ✅ |
    | Llamada a git sin shell y con timeout | `scripts/doc_trace.py::_git`, `::GIT_TIMEOUT` | ✅ |
    | Código 3 en `changes` | `scripts/doc_trace.py::_cmd_changes` | ✅ |
    | Alcance `--path` | `scripts/doc_trace.py::DEFAULT_PATHS`, `::_normalize_path`, `::_paths_arg`, `::stored_paths`, `::_add_origin_args`, `::take_baseline`, `::write_baseline`, `::changed_files`, `::check_changes`, `::_cmd_baseline` | ✅ |
    | Subcomando `decisions`: tipos, lectura, validación y reflejo | `scripts/doc_trace.py::DecisionEntry`, `::CoverageRow`, `::DecisionFinding`, `::DecisionReport`, `::parse_registers`, `::collect_coverage_rows`, `::check_decisions`, `::_validate_entry`, `::_reflection_problem` | ✅ |
    | Informe y códigos de `decisions` | `scripts/doc_trace.py::format_decisions`, `::_cmd_decisions` | ✅ |
    | Tests del §6 | `tests/test_doc_trace.py` | ✅ |
