# Plano de Refatoração Modular (Proposta Futura) — Editor PDF

> **Importante:** este documento é uma **proposta de arquitetura futura**, não uma implementação em andamento nem uma decisão aprovada. Na **v1.2.0**, a arquitetura em dois módulos (`editor_pdf.py` e `pdf_core.py`) permanece funcional e estável, **não havendo necessidade imediata comprovada** de refatorar. Nenhuma alteração de código foi realizada nesta tarefa.

---

## Estado atual vs. estrutura proposta

- **Estado atual (v1.2.0):**
  - [editor_pdf.py](../editor_pdf.py): **1.109 linhas** (`App`, `TextDialog`, `DrawDialog`, `SignatureChoice`, `main`).
  - [pdf_core.py](../pdf_core.py): **1.351 linhas** (abertura, modelos, extração de texto, reconhecimento/seleção de parágrafos, geometria de células, quebra por clusters/layout, fontes, validação diferencial, assinaturas e `PdfDocument`).
  - Suíte atual: **7 módulos** em `tests/` (**132 métodos** aprovados na última execução conhecida no Windows) + **2 fixtures versionadas**.
- **Quando considerar modularizar:** se o escopo continuar crescendo (ex.: novos tipos de edição, suporte a novos recursos de layout ou eventual troca de toolkit gráfico), fatiar `pdf_core.py` e `editor_pdf.py` reduzirá o acoplamento sem introduzir frameworks pesados ou injeção de dependência complexa.

---

## Estrutura de diretórios proposta (reavaliada para v1.2.0)

Considerando que na v1.2.0 **edição localizada (`replace_run`) e parágrafos (`replace_paragraph`) compartilham layout, quebra por clusters, fontes e validação diferencial (`_draw_paragraph`)**, a divisão proposta separa esses núcleos compartilhados para evitar duplicação e imports circulares:

```text
editor-pdf/
├── editor_pdf.py              # Ponto de entrada compatível (delega para ui/app.py)
├── pdf_core.py                # Fachada de compatibilidade (reexporta símbolos públicos e helpers testados)
├── core/
│   ├── __init__.py
│   ├── models.py              # PasswordRequired, NotAPdf, TextRun, EditResult, Paragraph, PlacedImage, _Unrotated
│   ├── fonts.py               # SYSTEM_FONTS, _family, _fallback_family, _system_font, _embedded_font, _validated_font, _resolve_font
│   ├── geometry.py            # _drawing_rect, _extract_drawing_geometry, _merge_border_segments, _local_area
│   ├── layout.py              # _split_clusters, _fit_cluster_prefix, _wrap_text_rows, layout_paragraph
│   ├── text_extract.py        # text_runs, run_at, display_rect, _same_visual_line, _same_text_style
│   ├── integrity.py           # _word_key, _draw_paragraph (validação diferencial compartilhada)
│   ├── editing.py             # paragraph_at, build_paragraph_from_runs, _looks_like_field, _paragraph_alignment, replace_run, replace_paragraph
│   ├── signatures.py          # prepare_signature, signature_from_strokes, insert_signature, page_images, image_at, remove_image
│   └── document.py            # open_pdf, PdfDocument (snapshot, undo, save_as, operações de páginas e transações)
├── ui/
│   ├── __init__.py
│   ├── app.py                 # Janela principal (App) e coordenação de estado
│   ├── dialogs.py             # TextDialog, DrawDialog, SignatureChoice
│   └── canvas_view.py         # Renderização de página, zoom, miniaturas, seleção explícita e overlay de assinatura
├── gerar_exe.bat              # Ajustado apenas se PyInstaller exigir coleta explícita de core/ e ui/
└── tests/                     # 7 módulos e 2 fixtures preservados via fachada pdf_core.py
```

---

## Direção de dependências (acíclica)

```mermaid
flowchart TD
    ENTRY["editor_pdf.py"] --> UI_APP["ui/app.py"]
    UI_APP --> UI_DLG["ui/dialogs.py"]
    UI_APP --> UI_CANVAS["ui/canvas_view.py"]
    UI_APP --> CORE_DOC["core/document.py"]
    CORE_DOC --> CORE_EDIT["core/editing.py"]
    CORE_DOC --> CORE_SIG["core/signatures.py"]
    CORE_EDIT --> CORE_GEO["core/geometry.py"]
    CORE_EDIT --> CORE_LAY["core/layout.py"]
    CORE_EDIT --> CORE_INT["core/integrity.py"]
    CORE_EDIT --> CORE_FONT["core/fonts.py"]
    CORE_EDIT --> CORE_EXT["core/text_extract.py"]
    CORE_GEO --> CORE_EXT
    CORE_INT --> CORE_MOD["core/models.py"]
    CORE_LAY --> CORE_MOD
    CORE_FONT --> CORE_MOD
    CORE_EXT --> CORE_MOD
    CORE_SIG --> CORE_MOD
```

**Regras de fronteira:**
- `core/*` nunca importa `ui/*` ou `tkinter`.
- `ui/*` não importa `pymupdf` diretamente (renderização de `Pixmap` em zoom/miniatura e `store_shrink` passam por helpers em `core/`).
- `pdf_core.py` atua como fachada estável reexportando tanto a API pública quanto helpers internos usados diretamente por testes e mocks (ex.: `_system_font`, `_embedded_font`, `_resolve_font`, `_local_area`, `_split_clusters`, `_family`, `_fallback_family`, `_validated_font`, `replace_run`, `replace_paragraph`).

---

## Etapas futuras pequenas, reversíveis e critérios de aceite

1. **Etapa 1 — Extrair módulos puros de `pdf_core.py` (`models`, `fonts`, `layout`, `text_extract`, `geometry`, `integrity`):**
   - Manter `pdf_core.py` reexportando todos os símbolos e preservar pontos de `mock.patch` existentes nos testes (atenção especial a `mock.patch.object(pdf_core, "_system_font", ...)` e `mock.patch.object(pdf_core, "replace_run", ...)`).
   - *Critério de aceite:* execução completa da suíte (`.\.venv\Scripts\python.exe -m unittest discover -s tests -v`) com todos os 132 testes aprovados, sem alterar fixtures nem enfraquecer asserções.
2. **Etapa 2 — Extrair `editing.py`, `signatures.py` e `document.py`:**
   - Consolidar `pdf_core.py` como fachada fina.
   - *Critério de aceite:* suíte completa aprovada no Windows, verificando integridade byte a byte das duas fixtures em `tests/fixtures/`.
3. **Etapa 3 — Encapsular `pymupdf.Matrix` / `store_shrink` fora de `editor_pdf.py`:**
   - Remover `import pymupdf` direto de `editor_pdf.py`.
   - *Critério de aceite:* `editor_pdf.py` sem import direto de `pymupdf` e suíte completa aprovada.
4. **Etapa 4 — Extrair `ui/dialogs.py`, `ui/canvas_view.py` e `ui/app.py`:**
   - Manter `editor_pdf.py` compatível como ponto de entrada e para `test_ui.py` (mocks de `editor_pdf.TextDialog`, `editor_pdf.messagebox`, etc.).
   - *Critério de aceite:* suíte completa aprovada, build funcional via `gerar_exe.bat` gerando `dist\EditorPDF.exe` e smoke test manual no Windows (abrir PDF real, editar texto em célula, parágrafo, desfazer, assinar, salvar como e reabrir).

---

## Separação de futura migração de GUI

Esta proposta **não** escolhe nem autoriza outro toolkit gráfico. Apenas após eventual isolamento completo de `core/` e desacoplamento de `pymupdf` na UI seria prudente avaliar uma modernização visual.
