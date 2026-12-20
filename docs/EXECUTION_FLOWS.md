# Fluxos Funcionais — Editor PDF

Este documento detalha os fluxos reais de execução da **v1.2.0**, verificados diretamente em [editor_pdf.py](../editor_pdf.py) e [pdf_core.py](../pdf_core.py).

---

## 1. Inicialização até janela pronta e `mainloop`

**Resumo:** `main()` ativa DPI awareness no Windows, cria `tk.Tk()`, instancia `App(root)`, maximiza a janela (`state("zoomed")`), registra `report_error` em `root.report_callback_exception`, agenda abertura de arquivo se passado em `sys.argv[1]` e inicia `root.mainloop()`.

```mermaid
flowchart TD
    A["main()"] --> B["SetProcessDpiAwareness(1) (Windows)"]
    B --> C["tk.Tk() + App(root)"]
    C --> D["build_ui(): toolbar, miniaturas, canvas, status"]
    D --> E["root.state('zoomed') + report_callback_exception"]
    E --> F["root.mainloop()"]
```

---

## 2. Abrir PDF (inclusive senha), carregar páginas e miniaturas

**Resumo:** `App.open_dialog()` → `open_path(path)` confirma descarte se houver alterações (`confirm_discard`), chama `ask_open(path, pdf_core.PdfDocument)` tratando `PasswordRequired` (via `simpledialog.askstring`) e `NotAPdf` (via `messagebox.showerror`). Ao abrir, redefine `current = 0`, `selected = {0}`, `fit_width = True` e chama `refresh_all()`.

```mermaid
flowchart TD
    A["Botão Abrir / Ctrl+O"] --> B["App.open_dialog() -> open_path(path)"]
    B --> C["App.ask_open() -> PdfDocument(path)"]
    C -->|Sucesso| D["App.refresh_all()"]
    C -->|PasswordRequired| E["simpledialog.askstring (senha)"]
    E -->|Cancelado| F["Aborta abertura"]
    E -->|Senha informada| C
    C -->|NotAPdf / Erro| G["messagebox.showerror"]
    D --> H["draw_thumbs() + draw_page()"]
```

---

## 3. Corrigir texto localizado (células, geometria, quebra sem espaços e validação diferencial)

**Resumo:** No modo `text`, o clique converte `(x, y)` via `to_page()`, localiza o `TextRun` em `run_at()` e chama `paragraph_at(page, run)`. Quando o trecho é tratado como linha localizada (ou o usuário escolhe **Somente trecho clicado** no modal), `App._open_text_editor()` abre `TextDialog` em modo multilinha (`tk.Text`, `Enter` insere quebra manual, `Ctrl+Enter` aplica, `Esc` cancela) e chama `PdfDocument.replace_text()`.

### Ordem exata das etapas em `PdfDocument.replace_text()` → `replace_run()`
1. **Cópia transacional:** `PdfDocument._copy_document()` serializa e abre uma cópia isolada (`candidate`).
2. **Resolução e validação de fonte:** `_resolve_font()` valida todos os caracteres não-espaço do novo texto em página de prova (`_validated_font()`).
3. **Geometria e área livre (`_local_area()`):**
   - `_extract_drawing_geometry()` decompõe desenhos vetoriais (`"l"`, `"re"`, `"qu"`, `"c"`) em segmentos horizontais/verticais, reconhecendo traços (com `width / 2`), retângulos/quads, caminhos compostos e faixas finas preenchidas (`MAX_BORDER_THICKNESS = 4.0 pt`); retângulos preenchidos maiores que `4,0 pt` que contêm `run_center` são classificados como fundo (não borda).
   - `_merge_border_segments()` une segmentos colineares/junções (tolerância de eixo `1,5 pt`, lacuna `<= 2,5 pt`).
   - Aplica margens de segurança (`border_pad_x = max(2.0, size * 0.25)`, `border_pad_y = max(2.0, size * 0.2)`), respeita textos adjacentes na mesma linha (`next_x`, `_same_visual_line`), anotações, obstáculos gráficos e imagens.
   - **Proteção contra imagem sobreposta:** se uma imagem não-fundo (`area < 60%` da página) cobre `>= 30%` da área do `run`, lança `ValueError` antes de alterar o documento.
4. **Quebra de linhas (`_wrap_text_rows()`):**
   - Quebra entre palavras dentro de `right - left`.
   - Para sequências contínuas sem espaços maiores que a largura disponível, divide por clusters Unicode básicos (`_split_clusters()` + `_fit_cluster_prefix()`), sem perda, duplicação ou hífens artificiais. Se nem um cluster couber, recusa com `ValueError`.
5. **Layout e prova isolada (`layout_paragraph()` + `_draw_paragraph(probe)`):**
   - Calcula coordenadas `(palavra, x, y)` preservando o tamanho original da fonte (sem redução automática) e valida limite vertical `bottom`.
   - Desenha e valida em um `probe` em branco (glifos, limites, obstáculos, extração diferencial e rasterização) antes de redigir a página real.
6. **Redação e escrita real (`apply_redactions()` + `_draw_paragraph(page)`):**
   - Remove apenas a faixa estreita do `run` original (`PDF_REDACT_IMAGE_NONE`, `PDF_REDACT_LINE_ART_NONE`, `PDF_REDACT_TEXT_REMOVE`).
   - Em `_draw_paragraph(page)`: captura `before_words = page.get_text("words", clip=box)` (já pós-redação), executa `insert_text()`, valida `traces` (glifos, bbox, obstáculos), captura `after_words`, subtrai `before_words` via `Counter(_word_key)` e exige: (a) nenhuma palavra preexistente desapareceu/mudou e (b) `extracted_tokens == expected_tokens`.
7. **Commit ou rollback:** no sucesso, grava `snapshot()`, troca `self.doc = candidate`, marca `modified = True` e atualiza a barra de status (sem mensagem de redução de fonte). Em qualquer `ValueError`, fecha `candidate`, preserva `self.doc`, `modified` e `self._undo`, exibe erro e reabre `TextDialog` com `set_draft()` mantendo o texto digitado.

```mermaid
flowchart TD
    A["Clique em modo text -> edit_text_at(x, y)"] --> B["run_at() -> paragraph_at()"]
    B --> C["TextDialog multilinha (Enter / Ctrl+Enter / Esc)"]
    C -->|Cancelar| Z["Mantém documento intacto"]
    C -->|Substituir trecho| D["PdfDocument.replace_text() -> _copy_document()"]
    D --> E["_resolve_font() + _local_area()<br/>(bordas, fundos, imagens)"]
    E --> F["_wrap_text_rows() + layout_paragraph()<br/>(palavras + clusters sem hífens)"]
    F --> G["_draw_paragraph(probe): prova isolada"]
    G --> H["apply_redactions() + _draw_paragraph(page)<br/>(validação diferencial before_words vs after_words)"]
    H -->|Sucesso| I["snapshot() + commit + refresh_all()"]
    E & F & G & H -->|ValueError / Erro| J["Rollback: fecha cópia, preserva PDF e undo,<br/>reabre TextDialog com rascunho"]
```

---

## 4. Corrigir bloco/parágrafo (detecção `>= 2` linhas e seleção explícita)

**Resumo:** `paragraph_at(page, run)` reconhece blocos homogêneos a partir de **2 linhas** (incluindo blocos curtos, negrito uniforme e regiões próximas às margens), usando `_same_visual_line()` para tolerar leve encosto entre linhas consecutivas e `_looks_like_field()` para não agrupar campos `Rótulo: valor`. Estilos mistos, colunas paralelas, tabelas, gráficos sobrepostos, hifenização ou alinhamento incerto mantêm a edição localizada com aviso e oferecem **Selecionar linhas...** (`App.start_line_selection()` → `toggle_line_selection_at()` → `confirm_line_selection()` → `build_paragraph_from_runs()`).

### Ordem exata em `PdfDocument.replace_paragraph()` → `replace_paragraph()`
1. Cria cópia transacional (`_copy_document()`).
2. Revalida que o parágrafo não mudou (`build_paragraph_from_runs()` se `manual=True`, senão `paragraph_at()`) e que não há anotações de redação pendentes.
3. Resolve fonte (`_resolve_font()`), calcula layout (`layout_paragraph()`, incluindo justificação quando aplicável) e executa prova isolada em `_draw_paragraph(probe)`.
4. Registra assinatura de glifos externos (`signature(..., exclude=True)`), aplica redação em cada `run` do parágrafo e confirma que `signature(page.get_texttrace()) == outside` (garantindo que nenhum texto fora do parágrafo foi atingido).
5. Insere o texto recomposto e executa a mesma validação diferencial `before_words` vs `after_words` em `_draw_paragraph(page)`.
6. Grava `snapshot()` e promove `candidate` para `self.doc`; em erro, descarta `candidate` e preserva rascunho no modal.

```mermaid
flowchart TD
    A["edit_text_at(x, y)"] --> B["paragraph_at(page, run)"]
    B -->|Bloco >= 2 linhas elegível| C["TextDialog: Parágrafo completo / Somente trecho"]
    B -->|Não elegível| D["TextDialog localizado + botão Selecionar linhas..."]
    D -->|Selecionar linhas...| S["Seleção explícita -> build_paragraph_from_runs()"]
    S -->|Válido| C
    S -->|Estilos mistos / colisão| W["messagebox.showwarning (mantém seleção)"]
    C -->|Parágrafo completo| E["PdfDocument.replace_paragraph()"]
    E --> F["Revalida seleção + _resolve_font() + layout_paragraph() + prova"]
    F --> G["Assinatura externa + apply_redactions() + _draw_paragraph(page)"]
    G -->|Sucesso| H["snapshot() + commit + refresh_all()"]
    F & G -->|ValueError| I["Rollback integral + reabre TextDialog com rascunho"]
```

---

## 5. Resolução de fontes, glifos e prevenção de corrupção

- **Causa raiz histórica:** PDFs frequentemente embutem fontes como **subconjuntos** (`^[A-Z]{6}\+`) contendo apenas os glifos originais ou sem métricas confiáveis para espaços não desenhados.
- **Ordem real em `_resolve_font()` e `_validated_font()` (`pdf_core.py`):**
  1. Tenta fonte equivalente da mesma família no sistema (`_system_font()` em `WINDIR\Fonts` via `SYSTEM_FONTS`) e valida em uma página de prova (`_validated_font()`), conferindo `has_glyph`, `get_texttrace()` (codepoints e glyph IDs) e rasterização não-branca em `get_pixmap()`.
  2. Se indisponível ou reprovada, tenta extrair fonte incorporada **completa** do PDF (`_embedded_font()`, pulando subsets `^[A-Z]{6}\+`) e valida com `_validated_font()`.
  3. Se ainda falhar, tenta família alternativa do sistema (`_fallback_family()`) ou fonte Base14 como CID (`font.buffer`), marcando `EditResult.similar_font = True` para aviso na barra de status.
  4. Se nenhuma candidata representar todos os caracteres, lança `ValueError` antes de qualquer redação.

---

## 6. Salvar como, fechar e reabrir

- **Proteção do original:** `PdfDocument.save_as(path)` rejeita sobrescrever o arquivo aberto (`os.path.samefile` / caminho real normalizado), trabalha sobre uma cópia (`_copy_document()`), aplica `output.subset_fonts()` apenas na saída (sem alterar glyph IDs do documento vivo), grava em `path + ".tmp"` com `garbage=3, deflate=True, encryption=PDF_ENCRYPT_KEEP` e promove atomicamente via `os.replace()`.
- **Ao fechar:** `App.on_close()` chama `confirm_discard()` quando `self.pdf.modified` é `True`.

---

## 7. Desfazer (`Ctrl+Z`) e histórico

- Antes de cada alteração confirmada (`merge`, `delete_pages`, `rotate_pages`, `reorder`, `replace_text`, `replace_paragraph`, `add_signature`, `remove_image`), `PdfDocument.snapshot()` grava o estado atual em arquivo temporário dentro de `self._tmp` (mantendo criptografia e `no_new_id=True`) e empilha `(path, self.modified)` em `self._undo` até `MAX_UNDO = 15`.
- Em `replace_text()` e `replace_paragraph()`, `snapshot()` só é chamado **após** a cópia `candidate` passar por todas as validações — falhas não consomem nem expulsam entradas do histórico.
- `App.undo()` chama `PdfDocument.undo()`, reabrindo o snapshot anterior e restaurando `self.modified`.

---

## 8. Operações de páginas (juntar, remover, girar, reordenar)

- **Juntar:** `App.merge_dialog()` abre múltiplos PDFs via `ask_open(..., pdf_core.open_pdf)` e chama `PdfDocument.merge()`.
- **Remover / Girar:** `delete_selected()` (impedindo remover todas as páginas) e `rotate_selected()` operam sobre `selected_pages()`.
- **Reordenar:** `shift_selected()` ou arrastar miniaturas (`on_thumb_press/drag/release`) chama `move_pages()` → `PdfDocument.reorder()`.

---

## 9. Assinatura visual (inserir e remover)

- **Escopo:** a assinatura é uma **imagem PNG transparente** inserida na página; **não** é assinatura digital criptográfica com certificado.
- **Inserção:** `signature_dialog()` permite reutilizar a última assinatura, desenhar (`DrawDialog` → `signature_from_strokes()`) ou escolher imagem (`prepare_signature()`), entra em modo de posicionamento (`start_placing()`), permite mover/redimensionar no canvas e grava com `PdfDocument.add_signature()` respeitando a rotação da página.
- **Remoção:** no modo `erase`, `remove_image_at()` localiza a imagem via `image_at()`. Imagens com área `>= 60%` da página (`MAX_REMOVABLE_IMAGE_SHARE = 0.6`) são excluídas de `page_images()` por serem tratadas como digitalização; menores pedem confirmação e são removidas do stream em `remove_image()` (`doc.update_stream()` + `_forget_image()`).

---

## 10. Zoom e navegação

- `change_zoom()`, `zoom_fit()` e `on_zoom_wheel()` (`Ctrl` + roda do mouse) ajustam `self.zoom` entre `MIN_ZOOM = 0.25` e `MAX_ZOOM = 4.0` e chamam `draw_page()`.
- `Page Up` / `Page Down`, rolagem nos limites da página e cliques nas miniaturas chamam `go_to(index)`.
