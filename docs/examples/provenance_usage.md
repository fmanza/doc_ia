# Ejemplo: Fuentes y destino

## 1. Contexto del Ejemplo

Un destino documenta un módulo a partir de un repositorio GitLab, un análisis en SharePoint
(declarado con su enlace compartido) y un manual versionado en una carpeta de red, y ha
excluido una carpeta del código. Este ejemplo genera su página «Fuentes y destino» y muestra
las líneas principales: el enlace al commit documentado, la ruta del manual y la exclusión, y
que el parámetro de acceso `?e=` del enlace de SharePoint no se publica.

## 2. Implementación de Referencia

```python
--8<-- "examples/provenance_usage.py"
```

## 3. Explicación del Código

- El destino temporal tiene `mkdocs.yml`, el prompt de instancia con su §2, un baseline con
  URL, un manifiesto con un manual versionado y una exclusión.
- `build_page` devuelve la página completa; el ejemplo imprime solo encabezados y filas
  relevantes.
- En §2 el enlace de SharePoint pierde `?e=bTrM1g`; en §3 el commit enlaza a
  `…/-/commit/<sha>` porque el servidor es GitLab. «Vigencia» sale «—» (no hay worktree
  `_staging/socyalpro`) y «Usado en», «Ninguna página» (el destino de ejemplo no tiene páginas).

## 4. Ejecución y Pruebas

```bash
python docs/examples/provenance_usage.py
```

Salida:

```text
## 1. Destino
## 2. Orígenes declarados
| socyalpro | CÓDIGO | `https://gitlab.example.com/productos/socyalpro.git` |
| analisis_mvg | ESPECIFICACIÓN | `https://tenant.sharepoint.com/:f:/s/Equipo/IgCk` |
## 3. Repositorios de código y wiki
| `socyalpro` | [https://gitlab.example.com/productos/socyalpro](https://gitlab.example.com/productos/socyalpro) | [`a9b04d59d82a`](https://gitlab.example.com/productos/socyalpro/-/commit/a9b04d59d82a45fabeb93845df9591e912e0db21) | `origin/dev` | 2026-11-07 | Repositorio completo | — | Ninguna página |
## 4. Documentos y material
| Ubicación | `\\NEXUS\JAVA\SocyalPRO\Manuales\JAVA 11\Manual_VG_v{ver}.docx` |
| `Manual_VG.docx` | 1.2.50 | `3f3f3f3f3f3f` | 1.8 MB |
## 5. Capturas de pantalla
## 6. Exclusiones activas
| `socyalpro` | `gui/fase2` | FASE II fuera de alcance | 2026-11-30 |
## 7. Cómo se regenera
```

En un destino real:

```bash
python .doc_ia/scripts/provenance.py --root .            # escribe docs/fuentes.md
python .doc_ia/scripts/provenance.py --root . --check    # 0 al día · 1 desactualizada
```

Ver los demás casos en
[Errores y casos especiales](../api/provenance.md#errores-y-casos-especiales).

## 5. Referencias Relacionadas

- Documentación funcional: [Fuentes y Destino](../functional/provenance.md)
- Referencia técnica: [provenance](../api/provenance.md)
- Ejemplos relacionados: [Exclusiones Persistentes](exclusions_usage.md),
  [Trazabilidad docs ↔ código](doc_trace_usage.md)
