---
arquetipo: "1"
fuentes:
  .github/prompts/document_project.prompt.md: c8d1768fc40b
  scripts/db_trace.py: 4daf87380360
  scripts/doc_trace.py: 1ba810758651
  scripts/exclusions.py: b01405d7cfc6
  scripts/kit.py: ca479cf298ae
  scripts/snapshot_sources.py: de631e0dd279
  tests/test_exclusions.py: 3ebf444ced65
revisado: 2026-11-30
---
# Exclusiones Persistentes de Orígenes

## 1. Objetivo y Descripción

Permite dejar fuera de la documentación una parte de un origen (una carpeta del código, unas
páginas de la wiki, unos ficheros de una carpeta de documentos, unas tablas de la base de
datos) **una sola vez** y que la exclusión se aplique en todas las sesiones siguientes, hasta
que alguien la retire de forma explícita. Antes, estas decisiones vivían como texto libre en el
prompt de instancia («nunca `ROLES.md`», «FASE II excluido») y dependían de que el agente las
recordara; ahora las aplican las herramientas deterministas.

Cada exclusión indica a qué origen afecta (o a todos), qué rutas deja fuera, el motivo y desde
cuándo. Se guarda en el destino, en `.ai/exclusions.toml`, viaja con el resto del estado de la
documentación y aparece en la página [Fuentes y destino](provenance.md) para que quien lea la
documentación sepa qué no está cubierto y por qué.

## 2. Precondiciones

- Una raíz del destino (la carpeta con `mkdocs.yml`).
- El nombre del origen tal como lo usan las herramientas: el de `.ai/sources.json`
  (`snapshot_sources`), el de `--name` en `doc_trace` (por defecto, la carpeta del origen) o el
  de `--name` en `db_trace select`. `*` aplica a todos.
- Un motivo: no se admite una exclusión sin explicar por qué.

## 3. Flujo Principal

```mermaid
sequenceDiagram
    accTitle: Excluir de forma persistente una parte de un origen
    accDescr: El usuario decide excluir rutas de un origen; el agente registra la exclusión con su motivo; en cada sesión siguiente la copia de orígenes, el control de cambios del código y la importación de la base de datos omiten esas rutas, y la página Fuentes y destino las lista.
    actor U as Usuario
    participant A as Agente
    participant E as Exclusiones
    participant H as Herramientas
    participant P as Fuentes y destino
    U->>A: «Excluye Gestión-Usuarios de la wiki, siempre»
    A->>E: Añade origen, patrón, motivo y fecha
    Note over E: .ai/exclusions.toml
    loop Cada sesión siguiente
        H->>E: Lee las exclusiones del origen
        H->>H: Omite las rutas excluidas (copia, cambios, BD)
    end
    A->>P: Regenera la página con las exclusiones activas
    U->>A: «Vuelve a incluir Gestión-Usuarios»
    A->>E: Retira la exclusión
```

El usuario indica qué quiere dejar fuera y por qué. El agente lo registra con
`exclusions.py add`. Desde ese momento:

1. **Copia de orígenes** (`snapshot_sources sync`): los ficheros excluidos de una carpeta no se
   copian a `_staging/`; si ya estaban de una sesión anterior, se dan de baja.
2. **Control de cambios del código** (`doc_trace baseline` y `changes`): los cambios en rutas
   excluidas no cuentan como pendientes ni obligan a revisar páginas.
3. **Base de datos** (`db_trace select`): los objetos excluidos no se importan aunque encajen
   en `--include`.
4. **Inventario del agente**: en la Fase 1 lista las exclusiones activas y no lee ni cita
   rutas excluidas.

La exclusión sigue activa hasta que se retira con `exclusions.py remove`.

## 4. Postcondiciones y Efectos

- `.ai/exclusions.toml` contiene una tabla `[[excluir]]` por exclusión, ordenada por origen y
  patrón, con `origen`, `patron`, `motivo` y `desde`.
- Añadir una exclusión que ya existe (mismo origen y patrón) actualiza su motivo y fecha.
- Las herramientas que leen el destino aplican las exclusiones sin parámetros adicionales.
- La página [Fuentes y destino](provenance.md) lista las exclusiones activas.

## 5. Reglas de Negocio

| Regla | Descripción | Impacto si se viola |
|---|---|---|
| Persistente hasta retirarla | Una exclusión se aplica en todas las sesiones hasta `remove`; no caduca | Se volvería a documentar o copiar lo que el usuario dejó fuera |
| Motivo obligatorio | Toda exclusión lleva motivo y fecha | Nadie sabría por qué falta una parte del sistema |
| Patrón relativo al origen | Rutas POSIX relativas, sin `..` ni rutas absolutas; una carpeta excluye todo lo que contiene | Se podría excluir algo fuera del origen o no excluir nada |
| Mismas reglas en todas las herramientas | `snapshot_sources`, `doc_trace` y `db_trace` leen el mismo fichero | Una herramienta copiaría lo que otra ignora |
| Fichero inválido bloquea | Un `.ai/exclusions.toml` mal formado es un error (resultado 2), nunca «sin exclusiones» | Se copiarían credenciales que el usuario había excluido |
| Lo escribe la herramienta | Se edita con `add`/`remove`, no a mano | Formato inconsistente o reglas duplicadas |
| Visible para quien lee | Las exclusiones activas aparecen en la página de procedencia | El lector daría por cubierto lo que no lo está |

## 6. Límites, Flujos Alternativos y Casos Especiales

### Qué NO hace esta funcionalidad

- No borra nada del origen: solo deja de leerlo.
- No sustituye la regla de no copiar secretos: es una capa más, no la única.
- No excluye un origen entero: para eso se retira el origen de la declaración.
- No reescribe páginas ya generadas: la siguiente sesión deja de citar lo excluido.

### Flujos alternativos

- **Retirar**: `exclusions.py remove <origen> <patrón>` vuelve a incluir esas rutas; la
  siguiente `sync` las copia como altas.
- **Consultar**: `exclusions.py list [--origin <origen>]`.
- **Validar**: `exclusions.py check` (y `kit.py check`, que lo incluye).

### Casos especiales

- **Exclusión en todos los orígenes**: `origen = "*"` (p. ej. `*.tmp`).
- **Base de datos**: el patrón se compara con el nombre del objeto sin distinguir mayúsculas;
  en rutas de ficheros sí se distinguen.
- **Exclusión que choca con `--path`**: manda la exclusión; el cambio no se informa.
- **Sin fichero**: no hay exclusiones; ninguna herramienta falla.

## 7. Criterios de Aceptación

| ID | Dado | Cuando | Entonces | Test |
|---|---|---|---|---|
| AC-01 | Varias rutas y patrones | Se comprueba si están excluidas | Una carpeta excluye su contenido, `*` cruza carpetas y no hay falsos prefijos | `tests/test_exclusions.py::test_is_excluded` |
| AC-02 | Dos exclusiones añadidas | Se lista, se filtra por origen y se retira una | Fichero ordenado, patrón normalizado, filtro por origen y retirada efectiva | `tests/test_exclusions.py::test_add_list_remove_roundtrip` |
| AC-03 | Una exclusión sin motivo, con `..`, absoluta o vacía | Se añade o se lee | Error y resultado 2; no se escribe nada | `tests/test_exclusions.py::test_add_rejects_invalid_rules`, `tests/test_exclusions.py::test_invalid_file_is_reported` |
| AC-04 | Un origen ya copiado y una exclusión nueva | Se sincroniza | Lo excluido se da de baja de `_staging/` y del manifiesto; una segunda sync no cambia nada | `tests/test_exclusions.py::test_snapshot_sync_skips_and_retires_excluded_files` |
| AC-05 | Un cambio en una ruta excluida del código | Se toma el baseline y se piden los cambios | No cuenta como pendiente ni como cambio; un cambio fuera sí | `tests/test_exclusions.py::test_doc_trace_ignores_excluded_paths` |
| AC-06 | Un objeto de BD excluido que encaja en `--include` | Se importa la BD | No se importa | `tests/test_exclusions.py::test_db_select_skips_excluded_objects` |
| AC-07 | Un fichero de exclusiones inválido | Se ejecutan `snapshot_sources sync` o `doc_trace baseline` | Resultado 2 | `tests/test_exclusions.py::test_snapshot_sync_with_invalid_exclusions_fails_that_origin`, `tests/test_exclusions.py::test_doc_trace_with_invalid_exclusions_exit_2` |

Verificación: `python -m pytest tests/test_exclusions.py -q`.

## 8. Glosario de Dominio

| Término | Definición |
|---|---|
| Exclusión | Parte de un origen que no se documenta en ninguna sesión hasta que se retira |
| Patrón | Glob POSIX relativo a la raíz del origen (o nombre de objeto de BD) |
| Origen `*` | Comodín: la exclusión aplica a todos los orígenes |
| Baja | Evento de `.ai/sources.json` cuando un fichero deja de formar parte del origen |

??? note "Evidencia"

    | Elemento | Fuente | Confianza |
    |---|---|---|
    | Formato y validación del fichero | `scripts/exclusions.py::load_rules`, `::validate`, `::render` | ✅ |
    | Coincidencia de patrones | `scripts/exclusions.py::is_excluded` | ✅ |
    | Copia de orígenes | `scripts/snapshot_sources.py::sync_source`, `::resolve_directory` | ✅ |
    | Código: baseline y cambios | `scripts/doc_trace.py::changed_files`, `::take_baseline`, `::_origin_exclusions` | ✅ |
    | Base de datos | `scripts/db_trace.py::import_pages`, `::_cmd_select` | ✅ |
    | Validación en el kit | `scripts/kit.py::check` | ✅ |
    | Inventario del agente | `.github/prompts/document_project.prompt.md` (Fase 1) | ✅ |
    | AC-01 – AC-07 | `tests/test_exclusions.py` | ✅ |
