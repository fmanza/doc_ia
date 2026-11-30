---
arquetipo: "2"
fuentes:
  scripts/doc_trace.py: e15ea8d9ffb0
  scripts/provenance.py: 87b692303ab1
  tests/test_provenance.py: 0c0e4d9a4716
revisado: 2026-11-30
---
# provenance

Página «Fuentes y destino» de un destino (`<docs_dir>/fuentes.md`), construida de forma
determinista a partir de `.ai/` (prompt de instancia, `doc_state.json`, `sources.json`,
`captures.json`, `exclusions.toml`). Sin red.

## 1. Arquitectura y Diseño

```mermaid
flowchart TD
    accTitle: Secciones de provenance y sus fuentes
    accDescr: main llama a build_page, que concatena siete secciones; cada sección lee un fichero de .ai y pasa los valores por code o cell, que aplican sanitize antes de escribir; la sección de código usa web_url, commit_url y el remoto de doc_trace.
    CLI["main · --output / --check"] --> BP[build_page]
    AI[(".ai/ · prompt, doc_state, sources, captures, exclusions")] --> SEC
    BP --> SEC["destination … regenerate_section (7)"]
    SEC --> WU["web_url · commit_url · doc_trace.remote_url"]
    SEC --> SZ["sanitize · code / cell"]
    SZ --> RS["redact_secrets.redact"]
```

Script standalone que reutiliza `doc_trace` (`read_state`, `stored_paths`, `remote_url`,
`public_url`), `exclusions` (`load_rules`) y `redact_secrets` (`redact`), importados como
paquete o por ruta. Cada valor que acaba en la página pasa por `code` (código inline) o `cell`
(texto), que aplican `sanitize` y escapan `|` para no romper las tablas.

`sanitize` recorre las URL del texto: quita `usuario:clave@` y los parámetros de la query que
dan acceso (`e`, `token`, `access_token`, `private_token`, `sig`, `sv`, `se`, `sp`, `st`,
`code`) reconstruyendo la query con `urllib.parse`; después aplica `redact_secrets.redact`.

## 2. Modelo de Datos / Contratos

### API pública

| Función/Clase | Firma simplificada | Descripción | Retorna |
|---|---|---|---|
| `ProvenanceError` | `Exception` | JSON de estado ilegible o exclusiones inválidas | — |
| `build_page` | `build_page(root) -> str` | Página completa | Markdown |
| `sanitize` | `sanitize(text) -> str` | Sin credenciales, parámetros de acceso ni secretos | Texto |
| `web_url` | `web_url(url) -> str \| None` | URL navegable de un remoto (https o `git@host:ruta`), sin `.git` | URL o `None` |
| `commit_url` | `commit_url(web, commit) -> str \| None` | Enlace al commit en GitLab (`/-/commit/`) o GitHub (`/commit/`) | URL o `None` |
| `pages_using` | `pages_using(docs_dir, names, root=None) -> dict[str, tuple[str, ...]]` | Páginas (POSIX, relativas a `docs/`) que usan cada origen: zona de citas con `<n>/`, `_staging/<n>/`, `_fuentes/<n>/` o una carpeta de primer nivel exclusiva de `_staging/<n>` (`_top_dirs`); capturas `assets/manual/<n>/`; páginas cuyo final de ruta coincide con un `path` de `_fuentes/<n>/catalog.json` (`_imported_db_pages`). Excluye `fuentes.md` | Mapa |
| `code_locations` | `code_locations(root) -> dict[str, Path]` | Clon de cada origen con baseline (`doc_trace.origin_location`) | Mapa |
| `freshness` | `freshness(worktree, commit, paths) -> str` | `git rev-list --count <commit>..HEAD -- <alcance>` en el clon del origen: «✅ Al día», «⚠️ N commit(s) posteriores en el alcance» o «—» | Texto |
| `default_output` | `default_output(root) -> Path` | `<docs_dir>/fuentes.md` (`docs_dir` de `mkdocs.yml`) | Ruta |
| `main` | `main(argv=None) -> int` | CLI | Código de salida |

### Contrato de entrada

| Parámetro | Tipo | Descripción | Restricciones |
|---|---|---|---|
| `--root` | `Path` | Raíz del destino | Obligatorio |
| `--output` | `Path` | Salida | Por defecto `<docs_dir>/fuentes.md` |
| `--check` | flag | Solo compara con la página existente | — |

### Contrato de salida

- Página con `<!-- Generado por doc_ia scripts/provenance.py … -->`, título
  `# Fuentes y destino` y las secciones `## 1.` a `## 7.`.
- Códigos: `0` generada o al día, `1` desactualizada (`--check`), `2` error.
- Aviso `añade «fuentes.md» al nav de mkdocs.yml (Fase 5)` si la página no está en el nav.

### Errores y casos especiales

| Caso | Comportamiento |
|---|---|
| `sources.json` o `captures.json` con JSON inválido | `ProvenanceError`; resultado 2 |
| `exclusions.toml` inválido | `ProvenanceError`; resultado 2 |
| Prompt de instancia sin «## 2. Orígenes» | §2 «No aplica» |
| Origen de código sin `url` | Remoto de `_staging/<origen>` o «No registrado» |
| Baseline con `sucio: true` | «(con cambios sin confirmar)» junto al commit |
| Sin clon localizable (`ruta`, `_staging/<origen>` ni remoto igual a `url`) o commit desconocido en él | Vigencia «—» |
| Origen sin citas | «Ninguna página» y sin lista plegada |
| 15 ficheros o más en un origen | Tabla plegada en `??? note "Ficheros (N)"` |

## 3. Componentes y Clases

| Componente | Responsabilidad |
|---|---|
| `destination_section` … `regenerate_section` | Una sección cada una |
| `code`, `cell`, `human_size`, `_fold`, `_indent` | Formato de celdas, tamaños y plegado |
| `SECTION_RE`, `URL_RE`, `ACCESS_PARAMS`, `SCP_URL_RE` | Localizar §2, URL y parámetros de acceso |

## 4. Dependencias y Requisitos

| Dependencia | Propósito | Requerida | Comportamiento sin ella |
|---|---|---|---|
| `doc_trace.py`, `exclusions.py`, `redact_secrets.py` | Estado, exclusiones y secretos | Sí (mismo `scripts/`) | No arranca |
| git | Rama y remoto del destino y de `_staging/<origen>` | No | «Sin git», «Sin remoto», «No registrado» |
| `pymdownx.details` | Bloques plegables `???` | Sí en el sitio | Se ven como texto |

## 5. Ejemplos Relacionados

- [Ejemplo: Fuentes y destino](../examples/provenance_usage.md) — página de un destino con
  repositorio, enlace compartido de SharePoint, manual versionado y una exclusión.

## 6. Verificación y Tests

| Test | Qué verifica | Tipo |
|---|---|---|
| `test_page_contains_every_section` | Siete secciones; §2 acotada | integración |
| `test_code_origins_link_repository_and_commit` | Enlaces y «No registrado» | integración |
| `test_material_publishes_paths_and_history` | Rutas, historial y ficheros | integración |
| `test_long_file_lists_are_folded` | Plegado | integración |
| `test_secrets_and_access_tokens_are_removed` | Credenciales y `?e=` | integración |
| `test_cli_writes_and_checks` | `--check` determinista | integración |
| `test_usage_counts_pages_citing_each_origin` | «Usado en»: citas sí, menciones no | integración |
| `test_usage_detects_unprefixed_code_captures_and_imported_db_pages` | Código sin prefijo (exclusivo/compartido), capturas y tablas importadas | integración |
| `test_freshness_compares_baseline_with_staging_worktree` | Vigencia limitada al alcance | integración (git local) |
| `test_web_url`, `test_commit_url_by_host`, `test_sanitize_keeps_plain_paths` | Utilidades | unitario |

??? note "Evidencia"

    | Elemento | Fuente | Confianza |
    |---|---|---|
    | API y secciones | `scripts/provenance.py` | ✅ |
    | URL del remoto en el baseline | `scripts/doc_trace.py::remote_url`, `::public_url`, `::write_baseline` | ✅ |
    | Tests | `tests/test_provenance.py` | ✅ |
