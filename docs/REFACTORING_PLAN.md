# Plano de Refatoração Modular (Proposta) — Editor PDF

> **Importante:** este documento é uma **proposta de arquitetura**, não uma implementação. Nenhuma alteração de código foi realizada nesta fase.

---

## Avaliação: modularizar vs. manter estrutura atual

- **Manter como está:** funciona bem enquanto o escopo é pequeno, mas `App` (949 linhas em [editor_pdf.py](../editor_pdf.py)) e `pdf_core.py` (866 linhas) concentram responsabilidades demais. Uma futura migração de GUI exigiria reescrever ou desacoplar `App` inteiro de uma só vez.
- **Arquitetura modular em camadas (recomendada):** separar **Núcleo PDF** (por subdomínio), **Adaptador/Controlador de Apresentação** e **Interface Tkinter** (janela, diálogos e componentes). Evitar abstrações pesadas (como injeção de dependência complexa ou frameworks MVC completos) que não agregam valor ao porte do projeto.

---

## Estrutura de diretórios proposta

```text
editor-pdf/
├── editor_pdf.py            # Ponto de entrada compatível (chama ui/app.py)
├── pdf_core.py              # Fachada de compatibilidade (reexporta core/* durante transição)
├── core/
│   ├── __init__.py
│   ├── document.py          # PdfDocument, open_pdf, undo/snapshot, save_as, páginas
│   ├── fonts.py             # _resolve_font, _embedded_font, _system_font, validação de glifos
│   ├── text.py              # TextRun, text_runs, run_at, replace_run
│   ├── paragraphs.py        # Paragraph, paragraph_at, layout_paragraph, replace_paragraph
│   └── signatures.py        # PlacedImage, prepare_signature, signature_from_strokes, insert/remove
├── ui/
│   ├── __init__.py
│   ├── app.py               # Janela principal (App) e coordenação
│   ├── dialogs.py           # TextDialog, DrawDialog, SignatureChoice
│   └── canvas_view.py       # Renderização de página, zoom, miniaturas e overlay de assinatura
├── gerar_exe.bat            # Atualizado se necessário para incluir pacotes core/ e ui/
└── tests/                   # Testes existentes preservados via fachada pdf_core.py
```

---

## Direção de dependências e prevenção de imports circulares

```mermaid
flowchart TD
    ENTRY["editor_pdf.py"] --> UI_APP["ui/app.py"]
    UI_APP --> UI_DLG["ui/dialogs.py"]
    UI_APP --> UI_CANVAS["ui/canvas_view.py"]
    UI_APP --> CORE_DOC["core/document.py"]
    CORE_DOC --> CORE_TEXT["core/text.py"]
    CORE_DOC --> CORE_PARA["core/paragraphs.py"]
    CORE_DOC --> CORE_SIG["core/signatures.py"]
    CORE_TEXT --> CORE_FONTS["core/fonts.py"]
    CORE_PARA --> CORE_FONTS
    CORE_PARA --> CORE_TEXT
```

- **Regra:** `ui/*` nunca importa diretamente `pymupdf` (renderização e conversão de coordenadas passam por `core/`). `core/*` nunca importa `ui/*` ou `tkinter`.
- **Compatibilidade:** `pdf_core.py` pode atuar como fachada temporária reexportando símbolos de `core/*`, mantendo `tests/test_core.py` e `tests/test_paragraphs.py` funcionando sem quebra imediata.

---

## Etapas pequenas e reversíveis

1. **Etapa 1 — Fatiar `pdf_core.py` em `core/`:** extrair `fonts.py`, `text.py`, `paragraphs.py`, `signatures.py` e `document.py`, mantendo `pdf_core.py` como fachada.
   - *Critério de aceite:* `python -m unittest discover tests` passa 100% sem alterar testes.
2. **Etapa 2 — Remover `pymupdf` direto de `editor_pdf.py`:** mover criação de `Matrix`, `Rect` e `Point` para helpers em `core/`.
   - *Critério de aceite:* `editor_pdf.py` não importa `pymupdf`.
3. **Etapa 3 — Extrair diálogos e canvas de `editor_pdf.py` para `ui/`:** mover `TextDialog`, `DrawDialog`, `SignatureChoice` para `ui/dialogs.py` e renderização/miniaturas para `ui/canvas_view.py`.
   - *Critério de aceite:* `test_ui.py` passa e `gerar_exe.bat` gera `dist\EditorPDF.exe` funcional no Windows.

---

## Separação de futura migração de GUI

A refatoração estrutural acima prepara o terreno sem escolher uma nova biblioteca de GUI nesta etapa. Somente após `core/` estar isolado e `ui/` desacoplado de `pymupdf`, será seguro avaliar uma eventual troca de Tkinter por outro toolkit ou design system.
