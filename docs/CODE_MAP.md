# Mapa do Código — Editor PDF

Referência técnica do checkout atual (**v1.2.0**). As referências priorizam **símbolos** (classes e funções) em vez de números de linha frágeis.

---

## Árvore de arquivos relevantes e contagem de linhas

*Método de contagem:* contagem de linhas físicas (`splitlines()`) e métodos `test_*` via AST sobre o checkout atual.

```text
editor-pdf/
├── editor_pdf.py                         # 1.109 linhas — Interface gráfica (Tkinter), diálogos e controle de eventos
├── pdf_core.py                           # 1.351 linhas — Núcleo PDF: páginas, texto, parágrafos, geometria, fontes, integridade e assinaturas
├── gerar_exe.bat                         #    14 linhas — Script de build Windows (.venv + pip + PyInstaller)
├── requirements.txt                      #     5 linhas — Dependências fixas (pillow==13.0.0, pyinstaller==6.22.3)
├── README.md                             #   293 linhas — Documentação principal do usuário e instalação
├── .gitignore                            #    33 linhas — Regras de exclusão (artefatos locais, *.pdf não rastreados, assinaturas, *.diff)
├── docs/                                 # Documentação técnica e arquitetural (6 arquivos Markdown)
└── tests/                                # 7 módulos (132 métodos test_*) + 2 fixtures versionadas
    ├── fixtures/
    │   ├── validacao_manual.pdf          # Fixture sintética de 6 páginas (versionada)
    │   └── formulario_real_anonimizado.pdf # Fixture anonimizada de 14 páginas (versionada)
    ├── test_core.py                      #   838 linhas (50 testes) — Unitários/integração do núcleo (páginas, texto, fontes, rollback, assinaturas)
    ├── test_paragraphs.py                #   463 linhas (24 testes) — Detecção (>=2 linhas), alinhamento, reflow, seleção explícita e estilos mistos
    ├── test_ui.py                        #   428 linhas (21 testes) — Lógica de interface e diálogos Tkinter com mocks de modais
    ├── test_fixture_integration.py       #   327 linhas ( 6 testes) — Integração nas 6 páginas de validacao_manual.pdf
    ├── test_real_form_fixture.py         #   635 linhas (20 testes) — Integração na pág. 1, cobertura das 14 páginas e fluxo transversal
    ├── test_cell_expansion.py            #   277 linhas ( 5 testes) — Regressões sintéticas de bordas preenchidas/compostas e quebra sem espaços
    └── test_extraction_integrity.py      #   300 linhas ( 6 testes) — Regressões sintéticas V5/V6 de validação diferencial e rollback
```

*Nota sobre versionamento:* `.gitignore` ignora `*.pdf` não rastreados e arquivos de assinatura (`assinatura*`, `*assinatura*.png/jpg/jpeg`), mas as duas fixtures sintéticas/anonimizadas em `tests/fixtures/` são rastreadas intencionalmente no repositório.

---

## Principais classes, funções e helpers

### Interface gráfica — [editor_pdf.py](../editor_pdf.py)

| Símbolo | Responsabilidade | Quem chama | O que chama | Estado alterado | Testes relacionados |
|---|---|---|---|---|---|
| `main()` | Ponto de entrada, DPI awareness no Windows, cria `tk.Tk()` e `App`, registra `report_error` e abre arquivo de `sys.argv[1]` | Execução direta / `.exe` | `App(root)`, `root.mainloop()` | `root` | — |
| `App` | Janela principal, toolbar, barra de assinatura (`sign_bar`), barra de seleção explícita (`select_bar`), canvas, miniaturas, zoom, eventos e orquestração | `main()`, testes | `pdf_core.*`, `TextDialog`, `DrawDialog`, `SignatureChoice`, `pymupdf.Matrix` | `self.pdf`, `self.current`, `self.selected`, `self.zoom`, `self.mode`, `self.thumbs`, `self.runs`, `self.images`, `self.selecting_lines`, `self.selected_runs`, `self.placing` | [test_ui.py](../tests/test_ui.py), [test_real_form_fixture.py](../tests/test_real_form_fixture.py), [test_cell_expansion.py](../tests/test_cell_expansion.py) |
| `App._open_text_editor()` | Loop modal de edição de texto com destaque visual (`highlight_selection`), retentativa preservando rascunho em `ValueError`, e atualização da barra de status (sem ramo obsoleto `result.shrunk`) | `App.edit_text_at`, `App.confirm_line_selection` | `TextDialog`, `PdfDocument.replace_text`, `PdfDocument.replace_paragraph`, `App.start_line_selection` | `self.status`, canvas `"selection"` | [test_ui.py](../tests/test_ui.py), [test_real_form_fixture.py](../tests/test_real_form_fixture.py), [test_cell_expansion.py](../tests/test_cell_expansion.py) |
| `App.start_line_selection()` / `toggle_line_selection_at()` / `confirm_line_selection()` / `cancel_line_selection()` | Fluxo de seleção explícita de múltiplas linhas na página quando o agrupamento automático não é confiável | `App._open_text_editor`, `App.on_page_press`, botões de `select_bar` | `pdf_core.run_at`, `pdf_core.build_paragraph_from_runs`, `App._open_text_editor` | `self.selecting_lines`, `self.selected_runs`, canvas `"line_select"` | [test_ui.py](../tests/test_ui.py) |
| `TextDialog` | Diálogo multilinha (`tk.Text` + scrollbar) para edição localizada ou de parágrafo, com escolha de escopo, preservação de rascunho (`set_draft`), atalhos (`Enter`, `Ctrl+Enter`, `Esc`), cores e botão **Selecionar linhas...** | `App._open_text_editor` | `tk.Toplevel`, `tk.Text`, `colorchooser` | `self.result`, `self.color`, `self.paragraph_mode`, `self.select_lines_requested` | [test_ui.py](../tests/test_ui.py) |
| `DrawDialog` | Diálogo para desenhar assinatura com o mouse | `App.signature_dialog` | `tk.Canvas`, `pdf_core.signature_from_strokes` | `self.strokes`, `self.result` | [test_ui.py](../tests/test_ui.py) |
| `SignatureChoice` | Escolha entre reutilizar assinatura, desenhar ou selecionar arquivo de imagem | `App.signature_dialog` | `tk.Toplevel` | `self.choice` | [test_ui.py](../tests/test_ui.py) |

### Núcleo PDF — [pdf_core.py](../pdf_core.py)

| Símbolo | Responsabilidade | Quem chama | O que chama | Estado alterado | Testes relacionados |
|---|---|---|---|---|---|
| `open_pdf()` / `PasswordRequired` / `NotAPdf` | Abre PDF, valida formato e autentica senha quando criptografado | `PdfDocument.__init__`, `PdfDocument.undo`, `App.merge_dialog` | `pymupdf.open` | — | [test_core.py](../tests/test_core.py) |
| `TextRun` / `EditResult` / `Paragraph` / `PlacedImage` / `_Unrotated` | Modelos de dados do núcleo e gerenciador de contexto que zera rotação durante leitura/escrita | Todo `pdf_core.py` e `editor_pdf.py` | `page.set_rotation` (em `_Unrotated`) | Rotação temporária da página (restaurada no `__exit__`) | Todos os módulos de teste |
| `text_runs()` / `run_at()` / `display_rect()` | Extrai runs horizontais homogêneos da página, localiza trecho sob o clique e projeta bbox para coordenadas exibidas | `App.current_runs`, `App.on_page_motion`, `App.edit_text_at`, `paragraph_at`, `_local_area` | `page.get_text("dict")`, `_style`, `_finish_run` | — | [test_core.py](../tests/test_core.py), [test_real_form_fixture.py](../tests/test_real_form_fixture.py) |
| `_same_visual_line()` / `_looks_like_field()` / `_same_text_style()` / `_paragraph_alignment()` | Heurísticas conservadoras: distingue linhas visuais com leve encosto, evita agrupar campos `Rótulo: valor`, compara estilo e infere alinhamento/justificação | `paragraph_at`, `build_paragraph_from_runs`, `_local_area` | `page.get_text("words")`, `_fallback_family` | — | [test_paragraphs.py](../tests/test_paragraphs.py), [test_fixture_integration.py](../tests/test_fixture_integration.py) |
| `paragraph_at()` / `build_paragraph_from_runs()` | Reconhece blocos homogêneos a partir de 2 linhas (sem cruzar estilos mistos, colunas, campos ou obstáculos) ou monta bloco por seleção explícita | `App.edit_text_at`, `App.confirm_line_selection`, `replace_paragraph` | `text_runs`, `_same_visual_line`, `_looks_like_field`, `_paragraph_alignment`, `_drawing_rect` | — | [test_paragraphs.py](../tests/test_paragraphs.py), [test_fixture_integration.py](../tests/test_fixture_integration.py), [test_real_form_fixture.py](../tests/test_real_form_fixture.py) |
| `_split_clusters()` / `_fit_cluster_prefix()` / `_wrap_text_rows()` / `layout_paragraph()` | Quebra texto em linhas respeitando quebras manuais, palavras e divisão segura de tokens longos sem espaços por clusters Unicode básicos (sem hífens artificiais); calcula posições `(palavra, x, y)` e verifica `bottom` | `replace_run`, `replace_paragraph` | `unicodedata.category`, `font.text_length` | — | [test_paragraphs.py](../tests/test_paragraphs.py), [test_cell_expansion.py](../tests/test_cell_expansion.py), [test_real_form_fixture.py](../tests/test_real_form_fixture.py) |
| `_resolve_font()` / `_validated_font()` / `_system_font()` / `_embedded_font()` / `_fallback_family()` | Resolve fonte do sistema (`WINDIR\Fonts` via `SYSTEM_FONTS`), fonte embutida completa (ignorando subsets `^[A-Z]{6}\+`) ou fallback seguro, testando encoding e rasterização em página de prova | `replace_run`, `replace_paragraph` | `pymupdf.Font`, `page.get_fonts`, `doc.extract_font`, `page.get_texttrace`, `page.get_pixmap` | — | [test_core.py](../tests/test_core.py), [test_paragraphs.py](../tests/test_paragraphs.py) |
| `_extract_drawing_geometry()` / `_merge_border_segments()` / `_local_area()` | Extrai bordas horizontais/verticais de traços, retângulos, quads, caminhos compostos e faixas finas preenchidas (`MAX_BORDER_THICKNESS = 4.0`), une segmentos colineares/junções, separa preenchimentos de fundo, recusa sobreposição com imagem raster (`>= 30%` de área com imagem `< 60%` da página) e calcula `(left, right, line_height, bottom, obstacles, bottom_reason)` | `replace_run` | `text_runs`, `page.get_drawings`, `page.get_image_info`, `page.annots`, `_same_visual_line` | — | [test_core.py](../tests/test_core.py), [test_cell_expansion.py](../tests/test_cell_expansion.py), [test_real_form_fixture.py](../tests/test_real_form_fixture.py) |
| `replace_run()` / `replace_paragraph()` / `_word_key()` / `_draw_paragraph()` | Pipeline compartilhado de edição: resolve fonte, calcula layout, prova em página isolada, aplica redação (`apply_redactions`), reinsere texto e executa validação diferencial (`before_words` vs `after_words` via `Counter`) sem reduzir fonte nem usar fallback por substring | `PdfDocument.replace_text`, `PdfDocument.replace_paragraph` | `_resolve_font`, `_local_area`, `_wrap_text_rows`, `layout_paragraph`, `_draw_paragraph`, `page.add_redact_annot`, `page.apply_redactions` | Página da cópia candidata do `pymupdf.Document` | [test_core.py](../tests/test_core.py), [test_paragraphs.py](../tests/test_paragraphs.py), [test_cell_expansion.py](../tests/test_cell_expansion.py), [test_real_form_fixture.py](../tests/test_real_form_fixture.py), [test_extraction_integrity.py](../tests/test_extraction_integrity.py) |
| `prepare_signature()` / `signature_from_strokes()` / `insert_signature()` / `page_images()` / `image_at()` / `remove_image()` / `_forget_image()` | Preparação de PNG transparente (Pillow sob demanda), inserção respeitando rotação e remoção seletiva de imagens `< 60%` da página editando o stream de conteúdo (`doc.update_stream`) e removendo referência XObject | `App.signature_dialog`, `App.current_images`, `PdfDocument.add_signature`, `PdfDocument.remove_image` | `PIL.Image*`, `page.insert_image`, `page.get_images`, `page.get_image_info`, `doc.update_stream`, `doc.xref_set_key` | Stream e recursos da página | [test_core.py](../tests/test_core.py), [test_ui.py](../tests/test_ui.py) |
| `PdfDocument` | Encapsula documento aberto, histórico de undo em disco (`self._undo` / `self._tmp`, limite `MAX_UNDO = 15`), operações de páginas, transações em cópia (`_copy_document`) para texto/parágrafo e `save_as()` atômico com `subset_fonts()` | `App`, testes | `open_pdf`, `replace_run`, `replace_paragraph`, `insert_signature`, `remove_image`, `doc.save`, `os.replace` | `self.doc`, `self._undo`, `self.modified` | Todos os módulos de teste |

---

## Concentrações de responsabilidade e fronteiras para extração

1. **`App` em [editor_pdf.py](../editor_pdf.py) (~860 linhas dentro da classe):** concentra construção de layout (`build_ui`), miniaturas e drag-and-drop (`draw_thumbs`, `on_thumb_*`), renderização e zoom (`draw_page`, `change_zoom`), edição de texto e seleção explícita (`edit_text_at`, `_open_text_editor`, `*_line_selection*`), assinaturas (`start_placing`, `on_page_press/drag`, `apply_signature`) e ações de arquivo (`open_dialog`, `save_dialog`, `merge_dialog`).
2. **Acoplamento residual de `pymupdf` na UI:** `editor_pdf.py` usa `pymupdf.Matrix` em `thumb_image()` e `draw_page()`, além de chamar `pymupdf.TOOLS.store_shrink(100)` após renderizar a página.
3. **`pdf_core.py` (1.351 linhas):** embora totalmente isolado de `tkinter`, agrupa 7 subdomínios coesos: (a) abertura/exceções e modelos, (b) extração de texto e runs, (c) detecção e seleção explícita de parágrafos, (d) geometria vetorial de células e áreas livres, (e) quebra de linhas/clusters e layout, (f) resolução/validação de fontes e integridade diferencial pós-inserção, (g) assinaturas/imagens e `PdfDocument`.
4. **Estado compartilhado na UI:** `self.runs` e `self.images` são caches por página invalidados via `forget_page_items()`; `self.thumbs` é um dicionário LRU simples limitado a `THUMB_CACHE = 30`.
