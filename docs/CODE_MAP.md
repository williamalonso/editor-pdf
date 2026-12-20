# Mapa do Código — Editor PDF

## Árvore de arquivos relevantes e contagem de linhas

*Método de contagem:* `(Get-Content <arquivo>).Count` em PowerShell (linhas físicas totais).

```text
editor-pdf/
├── editor_pdf.py        # 949 linhas — Interface gráfica (Tkinter), diálogos e controle de eventos
├── pdf_core.py          # 866 linhas — Núcleo de manipulação de PDF, texto, parágrafos, fontes e assinaturas
├── gerar_exe.bat        # 14 linhas  — Script de build Windows (.venv + pip + PyInstaller)
├── requirements.txt     # 5 linhas   — Dependências fixas (pillow, pyinstaller)
└── tests/
    ├── test_core.py       # 587 linhas — Testes unitários do núcleo (abertura, páginas, texto, assinatura, undo)
    ├── test_paragraphs.py # 272 linhas — Testes de detecção, layout, justificação e recomposição de parágrafos
    └── test_ui.py         # 295 linhas — Testes da interface gráfica e diálogos Tkinter
```

---

## Principais classes e funções

| Arquivo | Símbolo | Responsabilidade | Quem chama | O que chama | Estado alterado | Testes relacionados |
|---|---|---|---|---|---|---|
| [editor_pdf.py](../editor_pdf.py) | `main()` | Ponto de entrada, DPI awareness, cria `Tk` e `App` | Execução direta / `.exe` | `App(root)`, `root.mainloop()` | `root` | — |
| [editor_pdf.py](../editor_pdf.py) | `App` (L196–929) | Janela principal, toolbar, canvas, miniaturas, eventos e estado da UI | `main()`, testes | `pdf_core.*`, diálogos | `self.pdf`, `self.current`, `self.zoom`, `self.mode`, caches | [test_ui.py](../tests/test_ui.py) |
| [editor_pdf.py](../editor_pdf.py) | `TextDialog` | Diálogo multilinha (`tk.Text` + rolagem) para edição localizada ou de bloco completo, com atalho para seleção explícita | `App._open_text_editor` | `tk.Toplevel`, `tk.Text`, `colorchooser` | `self.result`, `self.select_lines_requested` | [test_ui.py](../tests/test_ui.py) |
| [editor_pdf.py](../editor_pdf.py) | `DrawDialog` | Diálogo para desenhar assinatura com o mouse | `App.signature_dialog` | `tk.Canvas` | `self.strokes`, `self.result` | [test_ui.py](../tests/test_ui.py) |
| [editor_pdf.py](../editor_pdf.py) | `SignatureChoice` | Escolha entre desenhar, imagem ou reutilizar assinatura | `App.signature_dialog` | `tk.Toplevel` | `self.result` | [test_ui.py](../tests/test_ui.py) |
| [pdf_core.py](../pdf_core.py) | `PdfDocument` (L735–866) | Estado do documento aberto, histórico de undo e operações transacionais | `App` | `open_pdf`, `replace_*`, `insert_signature`, `remove_image` | `self.doc`, `self._undo`, `self.modified` | [test_core.py](../tests/test_core.py) |
| [pdf_core.py](../pdf_core.py) | `open_pdf()` | Abre PDF, valida formato e solicita senha quando criptografado | `PdfDocument.__init__`, `App.merge_dialog` | `pymupdf.open` | — | [test_core.py](../tests/test_core.py) |
| [pdf_core.py](../pdf_core.py) | `text_runs()` / `run_at()` | Extrai runs de texto da página e localiza trecho sob o clique | `App.current_runs`, `App.on_page_motion`, `App.edit_text_at` | `page.get_text("dict")` | — | [test_core.py](../tests/test_core.py) |
| [pdf_core.py](../pdf_core.py) | `paragraph_at()` / `build_paragraph_from_runs()` / `layout_paragraph()` | Detecta blocos homogêneos (>=2 linhas, inclusive negrito uniforme e bordas), monta blocos por seleção explícita e calcula reflow/justificação | `App.edit_text_at`, `App.confirm_line_selection`, `replace_paragraph`, `replace_run` | `_same_text_style`, `_looks_like_field`, `_paragraph_alignment`, `_wrap_text_rows` | — | [test_paragraphs.py](../tests/test_paragraphs.py) |
| [pdf_core.py](../pdf_core.py) | `_resolve_font()` / `_validated_font()` | Resolve fonte incorporada ou do sistema e valida glifos | `replace_run`, `replace_paragraph` | `_embedded_font`, `_system_font`, `_has_all_glyphs` | — | [test_core.py](../tests/test_core.py) |
| [pdf_core.py](../pdf_core.py) | `_local_area()` / `replace_run()` / `replace_paragraph()` | Calcula limites seguros, valida layout em página de prova, remove o texto antigo e insere texto multilinha validado sem reduzir fonte | `PdfDocument.replace_text`, `PdfDocument.replace_paragraph` | `layout_paragraph`, `_draw_paragraph`, `page.add_redact_annot`, `page.apply_redactions` | Página do `pymupdf.Document` | [test_core.py](../tests/test_core.py), [test_paragraphs.py](../tests/test_paragraphs.py) |
| [pdf_core.py](../pdf_core.py) | `prepare_signature()` / `signature_from_strokes()` | Prepara PNG transparente de imagem ou traços | `App.signature_dialog` | `PIL.Image`, `PIL.ImageOps`, `PIL.ImageDraw` | — | [test_core.py](../tests/test_core.py) |
| [pdf_core.py](../pdf_core.py) | `insert_signature()` / `remove_image()` | Insere assinatura na página ou remove imagem (<60% da página) | `PdfDocument.add_signature`, `PdfDocument.remove_image` | `page.insert_image`, `page.delete_image` | Página do `pymupdf.Document` | [test_core.py](../tests/test_core.py) |

---

## Concentrações de responsabilidade e fronteiras para extração

1. **`App` em [editor_pdf.py](../editor_pdf.py) (~733 linhas):** concentra construção de layout (`build_ui`), gerenciamento de miniaturas e drag-and-drop (`draw_thumbs`, `on_thumb_*`), renderização e zoom (`draw_page`, `change_zoom`), edição de texto (`edit_text_at`), assinaturas (`start_placing`, `on_page_press/drag`, `apply_signature`) e ações de arquivo (`open_dialog`, `save_dialog`, `merge_dialog`).
2. **Dependência direta de `pymupdf` na UI:** `editor_pdf.py` cria objetos `pymupdf.Matrix`, `pymupdf.Rect` e `pymupdf.Point` diretamente, em vez de delegar renderização e conversão de coordenadas ao núcleo.
3. **`pdf_core.py` (~866 linhas):** embora bem isolado da UI, agrupa 6 subdomínios distintos: (a) abertura/exceções, (b) extração de texto e runs, (c) detecção e recomposição de parágrafos, (d) resolução e validação de fontes, (e) assinaturas e imagens, e (f) `PdfDocument` (transações, histórico e páginas).
4. **Estado compartilhado na UI:** `self.runs` e `self.images` são caches por página invalidados manualmente via `forget_page_items()`; `self.thumb_cache` é um dicionário limitado a `THUMB_CACHE = 30`.
