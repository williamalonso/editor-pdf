# Fluxos Funcionais — Editor PDF

Este documento detalha os principais fluxos de execução da aplicação, com base na inspeção direta de [editor_pdf.py](../editor_pdf.py) e [pdf_core.py](../pdf_core.py).

---

## 1. Inicialização até janela pronta e `mainloop`

**Resumo:** `main()` ativa o suporte a DPI no Windows, cria a janela raiz `tk.Tk()`, instancia `App(root)`, configura o tratamento global de erros e inicia o loop de eventos.

```mermaid
flowchart TD
    A["main()"] --> B["SetProcessDpiAwareness(1) (Windows)"]
    B --> C["tk.Tk() + App(root)"]
    C --> D["build_ui(): toolbar, miniaturas, canvas, status"]
    D --> E["root.mainloop()"]
```

| Evento / Ação | Arquivo | Classe / Função | Próxima chamada | Resultado / Estado |
|---|---|---|---|---|
| Execução do script/exe | `editor_pdf.py` | `main()` | `App(root)` | Janela criada e maximizada (`state("zoomed")`) |
| Construção da UI | `editor_pdf.py` | `App.build_ui()` | `update_controls()`, `update_status()` | Botões desabilitados até abrir PDF |

---

## 2. Abrir PDF (inclusive senha), carregar páginas e miniaturas

**Resumo:** O usuário escolhe um arquivo; `ask_open()` tenta `PdfDocument(path)`. Se `PasswordRequired` for lançada, solicita senha via `simpledialog.askstring`. Ao abrir, `refresh_all()` redesenha miniaturas e a primeira página.

```mermaid
flowchart TD
    A["Botão Abrir / Ctrl+O"] --> B["App.open_dialog() -> open_path(path)"]
    B --> C["App.ask_open() -> PdfDocument(path)"]
    C -->|Sucesso| D["App.refresh_all()"]
    C -->|PasswordRequired| E["simpledialog.askstring (senha)"]
    E -->|Cancelado| F["Aborta abertura"]
    E -->|Senha informada| C
    C -->|NotAPdf / Erro| G["messagebox.showerror"]
    D --> H["draw_thumbs() + go_to(0) -> draw_page()"]
```

---

## 3. Corrigir texto localizado (com quebra automática)

**Resumo:** No modo `text`, o clique converte coordenadas da tela para o PDF (`to_page`), localiza o `TextRun` via `run_at()`, destaca o escopo na página e abre `TextDialog` em modo multilinha (`tk.Text` com rolagem). Ao confirmar (`Ctrl+Enter` ou botão **Substituir**), `PdfDocument.replace_text()` resolve a fonte, calcula limites seguros em `_local_area()`, recompõe o texto com `layout_paragraph()` preservando o tamanho original da fonte, valida em página de prova antes de redigir e aplica a alteração de forma transacional. Se o texto não couber ou invadir obstáculos, a alteração é recusada preservando o documento e reabrindo o modal com o rascunho digitado.

| Passo | Arquivo | Classe / Função | Próxima chamada | Resultado / Estado |
|---|---|---|---|---|
| Clique no canvas | `editor_pdf.py` | `App.on_page_press()` | `App.edit_text_at(x, y)` | Converte `(x, y)` para coordenadas da página |
| Localizar trecho | `pdf_core.py` | `run_at(page, runs, x, y)` | `App._open_text_editor()` -> `TextDialog(...)` | Destaca a seleção; se não houver texto, exibe aviso de digitalização |
| Confirmar edição | `editor_pdf.py` | `TextDialog.accept()` | `PdfDocument.replace_text()` | Retorna novo texto (inclusive multilinha) e cor |
| Aplicar no PDF | `pdf_core.py` | `PdfDocument.replace_text()` / `replace_run()` | `_resolve_font()`, `_local_area()`, `layout_paragraph()`, `_draw_paragraph()`, `apply_redactions()` | Valida layout e glifos em cópia/prova antes de remover; descarta cópia em erro e grava snapshot no sucesso |

---

## 4. Corrigir bloco/parágrafo (detecção, seleção explícita e recomposição)

**Resumo:** Antes de abrir `TextDialog`, `edit_text_at()` chama `paragraph_at(page, run)`. Se reconhecer um bloco homogêneo com duas ou mais linhas (inclusive negrito uniforme e regiões próximas ao topo/rodapé), estilo uniforme e alinhamento confiável, o diálogo abre com o bloco completo e permite alternar entre **Parágrafo completo** e **Somente trecho clicado**. Quando o agrupamento automático não é confiável, o modal mantém a edição localizada multilinha com explicação e oferece **Selecionar linhas...** para seleção explícita com destaque visual (`build_paragraph_from_runs()`).

```mermaid
flowchart TD
    A["edit_text_at(x, y)"] --> B["paragraph_at(page, run)"]
    B -->|Elegível| C["TextDialog com opção Parágrafo / Trecho"]
    B -->|Não elegível| D["TextDialog localizado multilinha + Selecionar linhas..."]
    D -->|Selecionar linhas...| S["Modo seleção explícita -> build_paragraph_from_runs()"]
    S -->|Válido| C
    C -->|Usuário escolhe Parágrafo| E["PdfDocument.replace_paragraph()"]
    E --> F["layout_paragraph(): quebra linhas + justificação"]
    F -->|Cabe no espaço livre| G["_draw_paragraph() + snapshot"]
    F -->|Não cabe| H["Recusa alteração, preserva PDF, undo e rascunho"]
```

---

## 5. Por que bugs de glifos e fontes ocorriam e como foram evitados

- **Causa raiz:** PDFs frequentemente incorporam fontes como **subconjuntos** (contendo apenas os glifos usados originalmente) ou usam nomes de fontes que não existem no sistema. Ao inserir caracteres novos (como acentos ou letras ausentes no subconjunto), o texto falhava ou saía com glifos corrompidos.
- **Solução atual (`_resolve_font` e `_validated_font` em `pdf_core.py`):**
  1. Busca primeiro a fonte equivalente da mesma família no sistema (`_system_font` em `WINDIR\Fonts` via `SYSTEM_FONTS`) e valida se todos os glifos do novo texto existem nela (`_validated_font`).
  2. Se não encontrar ou faltar algum glifo, tenta extrair a fonte incorporada no PDF (`_embedded_font`) e valida novamente.
  3. Se ainda assim falhar, recorre a uma fonte alternativa do sistema ou padrão segura (`helv`, `times`, `cour`) e sinaliza a substituição em `EditResult.similar_font` para a interface avisar o usuário; se todas as candidatas falharem na validação, lança `ValueError` e recusa a edição.

---

## 6. Salvar como, fechar e reabrir

- **Proteção do original:** `App.save_dialog()` usa `filedialog.asksaveasfilename` e chama `PdfDocument.save_as(path)` (`doc.save(path, garbage=3, deflate=True)`). O arquivo original não é sobrescrito automaticamente.
- **Ao fechar:** `App.on_close()` verifica `confirm_discard()` caso `self.pdf.modified` seja verdadeiro.

---

## 7. Desfazer (`Ctrl+Z`) e histórico

- Antes de cada alteração bem-sucedida (`merge`, `delete_pages`, `rotate_pages`, `reorder`, `replace_text`, `replace_paragraph`, `add_signature`, `remove_image`), `PdfDocument.snapshot()` salva o PDF em arquivo temporário no disco (`self._tmp`) e registra o caminho e `self.modified` em `self._undo` (até `MAX_UNDO = 15`).
- `App.undo()` chama `PdfDocument.undo()`, que restaura o último snapshot da pilha e atualiza a visualização.

---

## 8. Operações de páginas (juntar, remover, girar, reordenar)

- **Juntar:** `App.merge_dialog()` abre múltiplos PDFs via `ask_open()` e chama `PdfDocument.merge()`.
- **Remover / Girar:** `delete_selected()` e `rotate_selected()` operam sobre `selected_pages()` e chamam `PdfDocument.delete_pages()` / `rotate_pages()`.
- **Reordenar:** `shift_selected()` ou arrastar miniaturas (`on_thumb_press/drag/release`) chama `move_pages()` -> `PdfDocument.reorder()`.

---

## 9. Assinatura visual (inserir e remover)

- **Diferença jurídica:** a assinatura inserida é uma **imagem PNG transparente** posicionada na página; **não** é uma assinatura digital criptográfica com certificado (e-CPF, gov.br).
- **Inserção:** `signature_dialog()` permite desenhar (`DrawDialog` -> `signature_from_strokes`) ou escolher imagem (`prepare_signature`), entra em modo de posicionamento (`start_placing`), permite arrastar/redimensionar no canvas e grava com `PdfDocument.add_signature()`.
- **Remoção:** no modo `erase`, `remove_image_at()` localiza a imagem via `image_at()`. Imagens que ocupam >= 60% da página (`MAX_REMOVABLE_IMAGE_SHARE = 0.6`) são bloqueadas por serem tratadas como digitalização; menores pedem confirmação e são removidas com `PdfDocument.remove_image()`.

---

## 10. Zoom e navegação

- `change_zoom()`, `zoom_fit()`, `on_zoom_wheel()` (`Ctrl` + roda do mouse) ajustam `self.zoom` entre `MIN_ZOOM = 0.25` e `MAX_ZOOM = 4.0` e chamam `draw_page()`.
- `Page Up` / `Page Down` e cliques nas miniaturas chamam `go_to(index)`.
