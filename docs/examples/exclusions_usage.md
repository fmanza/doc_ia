# Ejemplo: Exclusiones Persistentes

## 1. Contexto del Ejemplo

La wiki de un proyecto tiene páginas útiles para la documentación y otras que nunca deben
copiarse: una página con usuarios y claves y una carpeta de adjuntos con certificados. El
usuario pide excluirlas «siempre, hasta que se diga lo contrario». Este ejemplo declara la
wiki como origen, la copia, registra las dos exclusiones y comprueba que la siguiente
sincronización da de baja lo excluido.

## 2. Implementación de Referencia

```python
--8<-- "examples/exclusions_usage.py"
```

## 3. Explicación del Código

- El `sys.path.insert` apunta a `scripts/`: los scripts se importan por ruta.
- Paso 1: `snapshot_sources` copia los tres ficheros de la wiki a `_staging/kuniv_wiki/`.
- Paso 2: `add_rule` y `write_rules` registran las dos exclusiones con motivo y fecha en
  `.ai/exclusions.toml` (desde la CLI: `exclusions.py add`).
- Paso 3: la siguiente `sync` da de **baja** los dos ficheros excluidos; en `_staging/` solo
  queda la página funcional.
- Paso 4: `is_excluded` es la misma comprobación que usan `doc_trace` y `db_trace`.

## 4. Ejecución y Pruebas

```bash
python docs/examples/exclusions_usage.py
```

Salida (las rutas temporales varían):

```text
[snapshot] kuniv_wiki: 3 cambio(s)
  ALTA       kuniv_wiki/Gestión-Usuarios/ROLES.md
  ALTA       kuniv_wiki/Temas-Funcionales.md
  ALTA       kuniv_wiki/uploads/certificado.pfx
[exclusions] 2 exclusión(es) activa(s):
  kuniv_wiki · Gestión-Usuarios/** — Credenciales de usuarios (desde 2026-11-30)
  kuniv_wiki · uploads — Adjuntos con claves y certificados (desde 2026-11-30)
[snapshot] kuniv_wiki: 2 cambio(s)
  BAJA       kuniv_wiki/Gestión-Usuarios/ROLES.md
  BAJA       kuniv_wiki/uploads/certificado.pfx
Ficheros en _staging/: ['_staging/kuniv_wiki/Temas-Funcionales.md']
¿ROLES.md excluido? True
```

Desde la CLI, en un destino real:

```bash
python .doc_ia/scripts/exclusions.py --root . add kuniv_wiki "Gestión-Usuarios/**" --reason "Credenciales de usuarios"
python .doc_ia/scripts/exclusions.py --root . list
python .doc_ia/scripts/exclusions.py --root . remove kuniv_wiki "Gestión-Usuarios/**"
```

Ver los demás casos en
[Errores y casos especiales](../api/exclusions.md#errores-y-casos-especiales).

## 5. Referencias Relacionadas

- Documentación funcional: [Exclusiones Persistentes de Orígenes](../functional/exclusions.md)
- Referencia técnica: [exclusions](../api/exclusions.md)
- Ejemplos relacionados: [Adquirir Orígenes Documentales](snapshot_sources_usage.md),
  [Fuentes y destino](provenance_usage.md)
