---
arquetipo: "1"
fuentes:
  .github/prompts/document_project.prompt.md: 929ff83e5050
  scripts/doc_trace.py: e15ea8d9ffb0
  scripts/provenance.py: 87b692303ab1
  scripts/redact_secrets.py: 374cea424533
  tests/test_provenance.py: 0c0e4d9a4716
revisado: 2026-11-30
---
# Fuentes y Destino

## 1. Objetivo y Descripción

Genera en cada destino una página de salida, «Fuentes y destino» (`docs/fuentes.md`), que
reúne en un único sitio de dónde sale la documentación: las rutas y URL de los orígenes, el
repositorio y el commit exacto del código documentado, la wiki, los documentos usados con su
versión y huella, las capturas de pantalla, las exclusiones activas y dónde vive el propio
destino. Sirve como referencia permanente para localizar el original de cualquier dato y para
saber qué se dejó fuera.

La página se construye solo con lo que el destino ya registra en `.ai/` (prompt de instancia,
baseline del código, manifiesto de orígenes, capturas y exclusiones): no inventa nada. Las
rutas de red, de OneDrive y locales se publican tal cual, porque son la referencia para llegar
a las fuentes; lo que nunca se publica son credenciales ni tokens de acceso.

## 2. Precondiciones

- Una raíz del destino con `mkdocs.yml`.
- Al menos una de estas fuentes de datos (las que falten salen como «No aplica»):
  `.ai/prompts/documentar.prompt.md` (§2 Orígenes), `.ai/doc_state.json`,
  `.ai/sources.json`, `.ai/captures.json`, `.ai/exclusions.toml`.
- Para enlazar el repositorio: la URL guardada en el baseline (desde 0.14.0) o un worktree
  `_staging/<origen>` con remoto.

## 3. Flujo Principal

```mermaid
flowchart LR
    accTitle: Construcción de la página Fuentes y destino
    accDescr: La herramienta lee el prompt de instancia, el baseline del código, el manifiesto de orígenes, las capturas y las exclusiones del destino, quita credenciales y tokens, y escribe docs/fuentes.md con siete secciones fijas.
    P[".ai/prompts/documentar.prompt.md §2"] --> G[provenance.py]
    S[".ai/doc_state.json"] --> G
    M[".ai/sources.json"] --> G
    C[".ai/captures.json"] --> G
    E[".ai/exclusions.toml"] --> G
    G --> R["Quita credenciales y tokens"] --> F["docs/fuentes.md"]
```

En el CIERRE de cada sesión, después del baseline, el agente ejecuta `provenance.py`. La
página tiene siete secciones fijas:

1. **Destino**: raíz, nombre del sitio, rama y remoto git del propio destino.
2. **Orígenes declarados**: la tabla §2 del prompt de instancia (repositorios, wiki,
   documentos, BD, capturas, con sus rutas y versiones de referencia).
3. **Repositorios de código y wiki**: URL del repositorio, commit documentado con enlace
   (GitLab y GitHub), rama, fecha, alcance, **vigencia** (commits posteriores en el alcance
   según el worktree local) y **usado en** (páginas que lo citan).
4. **Documentos y material**: ubicación de cada origen, ficheros usados con versión, huella
   SHA-256 y tamaño, páginas que lo usan y ubicaciones anteriores (reubicado, sustituido).
5. **Capturas de pantalla**: entorno, versión y número.
6. **Exclusiones activas**: origen, patrón, motivo y fecha.
7. **Cómo se regenera**.

## 4. Postcondiciones y Efectos

- `docs/fuentes.md` (o `<docs_dir>/fuentes.md`) contiene la página; si no está en el nav de
  `mkdocs.yml`, la herramienta avisa para añadirla en la Fase 5.
- La página es determinista: sin fecha de generación; `--check` dice si está al día.
- Las listas largas (15 ficheros o más, alcances) se pliegan.

## 5. Reglas de Negocio

| Regla | Descripción | Impacto si se viola |
|---|---|---|
| Sin inventar | Solo datos de `.ai/`; lo que falta sale como «No aplica» o «No registrado» | La página afirmaría orígenes o versiones que nadie usó |
| Rutas publicadas | Rutas UNC, de OneDrive y locales se publican: son fuente de información | No se podría localizar el original |
| Sin credenciales ni tokens | Se quitan `usuario:clave@` de las URL, parámetros de acceso (`e`, `token`, `sig`…) y secretos de `redact_secrets` | Se publicaría acceso a repositorios o carpetas compartidas |
| Determinista | Mismo estado de `.ai/`, de `docs/` y de los worktrees de `_staging/` → misma página (sin fecha de generación) | `--check` no serviría y habría diffs en cada sesión |
| Usado en = evidencia | Cuentan las citas en `fuentes:` y en el bloque «Evidencia» (`<origen>/…`, `_staging/<origen>/…`, `_fuentes/<origen>/…` o, para código citado sin prefijo, una carpeta de primer nivel que solo tiene ese repositorio), las capturas publicadas (`assets/manual/<origen>/…`) y las páginas de BD importadas de ese origen; una mención en el cuerpo no | Un origen parecería usado sin sostener ningún dato, o al revés |
| Vigencia sin red | Se compara el commit documentado con el HEAD del worktree local, limitado al alcance | Se avisaría de cambios fuera del módulo o se consultaría la red |
| Generada, no editada | Se regenera en cada CIERRE; no se edita a mano | Los cambios manuales se perderían |

## 6. Límites, Flujos Alternativos y Casos Especiales

### Qué NO hace esta funcionalidad

- No consulta la red ni los repositorios remotos: usa la URL ya registrada o el remoto local.
- No añade la página al nav: lo hace la Fase 5.
- No sustituye la evidencia de cada página: la procedencia es global, la evidencia es por dato.

### Flujos alternativos

- **Comprobar**: `--check` devuelve 1 si la página está desactualizada.
- **Otra salida**: `--output <ruta>`.

### Casos especiales

- **Baseline anterior a 0.14.0** (sin URL): se usa el remoto del worktree `_staging/<origen>`;
  si no hay, «No registrado».
- **Remoto `git@host:grupo/proyecto.git`**: se enlaza como `https://host/grupo/proyecto`.
- **Servidor git distinto de GitLab/GitHub**: se enlaza el repositorio, no el commit.
- **Wiki**: con `baseline` en el CIERRE aparece en §3 como un repositorio más; sin él, solo en §2.
- **Origen sin páginas que lo citen**: «Ninguna página»; el RESUMEN lo menciona (fuente
  declarada que no sostiene nada, o citas que faltan).
- **Clon con otro nombre** (APDI: `_staging/apdi_src` para el origen `apdi`): se localiza por la
  `ruta` del baseline o por la URL del remoto.
- **Sin clon localizable**: vigencia «—».

## 7. Criterios de Aceptación

| ID | Dado | Cuando | Entonces | Test |
|---|---|---|---|---|
| AC-01 | Un destino con todo el estado | Se genera la página | Siete secciones; §2 copia solo la tabla de orígenes del prompt | `tests/test_provenance.py::test_page_contains_every_section` |
| AC-02 | Un origen con URL `git@…` y otro sin URL | Se genera | Enlace al repositorio y al commit; «No registrado» y aviso de cambios sin confirmar | `tests/test_provenance.py::test_code_origins_link_repository_and_commit` |
| AC-03 | Un origen reubicado en OneDrive | Se genera | Ruta publicada, ubicación anterior y ficheros con versión, huella y tamaño | `tests/test_provenance.py::test_material_publishes_paths_and_history` |
| AC-04 | Una lista de 40 ficheros | Se genera | Se pliega en un bloque `??? note` | `tests/test_provenance.py::test_long_file_lists_are_folded` |
| AC-05 | Un token de GitLab en una URL y un enlace de SharePoint con `?e=` | Se genera | Ni el token ni el parámetro aparecen; la URL base sí | `tests/test_provenance.py::test_secrets_and_access_tokens_are_removed` |
| AC-06 | Una exclusión activa | Se genera | Aparece con origen, patrón, motivo y fecha | `tests/test_provenance.py::test_exclusions_are_listed` |
| AC-07 | Un destino sin estado | Se genera | Cuatro secciones «No aplica» y «Ninguna» exclusión | `tests/test_provenance.py::test_empty_destination_says_not_applicable` |
| AC-09 | Páginas que citan un origen en `fuentes:` o en «Evidencia», y otra que solo lo menciona | Se genera | «Usado en» cuenta solo las citas y lista las páginas plegadas | `tests/test_provenance.py::test_usage_counts_pages_citing_each_origin` |
| AC-10 | Un worktree `_staging/<origen>` en el commit documentado, después con un commit fuera del alcance y otro dentro | Se genera | «✅ Al día», «✅ Al día» y «⚠️ 1 commit(s) posteriores en el alcance» | `tests/test_provenance.py::test_freshness_compares_baseline_with_staging_worktree` |
| AC-11 | Código citado sin prefijo (carpeta exclusiva y carpeta compartida), una captura publicada y una tabla importada por `db_trace` | Se genera | Cuenta la carpeta exclusiva, no la compartida; la captura y la tabla cuentan para su origen | `tests/test_provenance.py::test_usage_detects_unprefixed_code_captures_and_imported_db_pages` |
| AC-08 | Una página generada | Se comprueba con `--check` antes y después de cambiar el estado | 1, 0 y 1 | `tests/test_provenance.py::test_cli_writes_and_checks` |

Verificación: `python -m pytest tests/test_provenance.py -q`.

## 8. Glosario de Dominio

| Término | Definición |
|---|---|
| Procedencia | De dónde sale cada fuente de la documentación y en qué versión |
| Baseline | Commit del código documentado en la última sesión (`.ai/doc_state.json`) |
| Huella | SHA-256 del fichero exacto usado |
| Parámetro de acceso | Parte de un enlace compartido que da permiso (p. ej. `?e=` de SharePoint) |

??? note "Evidencia"

    | Elemento | Fuente | Confianza |
    |---|---|---|
    | Secciones de la página | `scripts/provenance.py::build_page` | ✅ |
    | Tabla §2 del prompt | `scripts/provenance.py::declared_section` | ✅ |
    | URL y commit | `scripts/provenance.py::code_section`, `::web_url`, `::commit_url`, `scripts/doc_trace.py::remote_url` | ✅ |
    | Material e historial | `scripts/provenance.py::material_section`, `::_history_lines` | ✅ |
    | Credenciales y tokens | `scripts/provenance.py::sanitize`, `scripts/redact_secrets.py::redact` | ✅ |
    | Regeneración en el CIERRE | `.github/prompts/document_project.prompt.md` (CIERRE) | ✅ |
    | Usado en y vigencia | `scripts/provenance.py::pages_using`, `::_top_dirs`, `::_imported_db_pages`, `::freshness`, `scripts/doc_trace.py::split_citations` | ✅ |
    | AC-01 – AC-11 | `tests/test_provenance.py` | ✅ |
