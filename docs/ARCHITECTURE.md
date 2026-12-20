# Arquitetura Atual e Decisões — Editor PDF

## Visão geral

O **Editor PDF** (**v1.2.0**) é uma aplicação desktop local, sem backend web e sem comunicação de rede. A arquitetura permanece organizada em **duas camadas principais**: interface gráfica em [editor_pdf.py](../editor_pdf.py) (**Tkinter/ttk**) e núcleo de manipulação de PDFs em [pdf_core.py](../pdf_core.py) (**PyMuPDF**, com apoio sob demanda de **Pillow** para assinaturas visuais). Não há migração de GUI nem refatoração estrutural em andamento.

---

## Diagrama de contexto e componentes (estado atual)

```mermaid
flowchart TD
    U["Usuário (Mouse / Teclado)"] --> UI["Interface Gráfica (editor_pdf.py)<br/>App, TextDialog, DrawDialog, SignatureChoice"]
    UI -->|"Chama operações e consulta estado"| CORE["Núcleo PDF (pdf_core.py)<br/>PdfDocument, TextRun, Paragraph, EditResult,<br/>geometria, layout, fontes e integridade"]
    UI -->|"Renderização via tk.PhotoImage (PPM)"| TK["Tkinter / ttk (stdlib Python)"]
    UI -->|"Matrix para zoom/escala de Pixmap"| FITZ["PyMuPDF (pymupdf==2.0, --no-deps)"]
    CORE -->|"Leitura, redação, texto, desenhos, páginas, renderização"| FITZ
    CORE -->|"Importação sob demanda em assinaturas"| PIL["Pillow (pillow==13.0.0)"]
    CORE -->|"Leitura, snapshots temporários e Salvar como"| FS["Sistema de Arquivos Local (.pdf, imagens)"]
    CORE -->|"Leitura de fontes do sistema (WINDIR/Fonts)"| SYSF["Fontes do Sistema (Windows)"]
```

**Legenda:**
- As setas indicam dependência direta observada no código.
- `editor_pdf.py` importa `tkinter`, `pymupdf` (usado diretamente apenas para `pymupdf.Matrix` em `thumb_image` e `draw_page`) e `pdf_core`, além de importar `PIL.Image` / `PIL.ImageTk` sob demanda no posicionamento de assinatura.
- `pdf_core.py` importa `pymupdf` no topo e importa `PIL` (`Pillow`) sob demanda dentro de `prepare_signature()` e `signature_from_strokes()`.

---

## Inicialização, ciclo de eventos e estado

1. **Inicialização (`main()` em [editor_pdf.py](../editor_pdf.py)):** configura DPI awareness no Windows (`ctypes.windll.shcore.SetProcessDpiAwareness(1)`), cria `tk.Tk()`, instancia `App(root)`, maximiza a janela (`root.state("zoomed")`), registra handler global de exceções (`report_error`), agenda abertura opcional de arquivo recebido via `sys.argv[1]` e inicia `root.mainloop()`.
2. **Ciclo de eventos:** orientado a eventos do Tkinter. Cliques, atalhos de teclado, rolagem, redimensionamento (com debounce via `self.resize_job`) e movimento do mouse disparam callbacks em `App`.
3. **Estado do documento:** mantido em `self.pdf` (instância de `PdfDocument` em [pdf_core.py](../pdf_core.py)), que guarda o `pymupdf.Document` ativo (`self.doc`), o caminho original (`self.path`), a senha (`self.password`), a pilha de desfazer em disco (`self._undo`, limite `MAX_UNDO = 15`, gravada em `self._tmp`) e a flag `self.modified`.
4. **Estado da interface:** mantido em `App` (`self.current`, `self.selected`, `self.anchor`, `self.zoom`, `self.fit_width`, `self.mode`, caches por página `self.runs` e `self.images`, cache LRU simples de miniaturas `self.thumbs` com limite `THUMB_CACHE = 30`, estado de seleção explícita `self.selecting_lines` / `self.selected_runs` e estado de assinatura `self.placing`).

---

## Pipeline compartilhado de edição de texto e transações

Tanto a edição localizada (`replace_run()`) quanto a recomposição de blocos (`replace_paragraph()`) compartilham a mesma infraestrutura de layout, fontes, prova prévia e validação de integridade, sempre executadas dentro de uma **transação em cópia** em `PdfDocument`:

```mermaid
flowchart LR
    A["PdfDocument.replace_text()<br/>ou replace_paragraph()"] --> B["Cópia isolada<br/>_copy_document()"]
    B --> C["Área e limites<br/>_local_area() ou Paragraph"]
    C --> D["Fonte e glifos<br/>_resolve_font() + _validated_font()"]
    D --> E["Quebra e coordenadas<br/>_wrap_text_rows() + layout_paragraph()"]
    E --> F["Prova em página isolada<br/>_draw_paragraph(probe)"]
    F --> G["Redação real<br/>add_redact_annot() + apply_redactions()"]
    G --> H["Escrita e validação diferencial<br/>_draw_paragraph(page)"]
    H --> I["snapshot() + troca de self.doc<br/>(rollback automático em erro)"]
```

**Garantias e limites reais do pipeline:**
- **Sem redução automática de fonte:** `EditResult.shrunk` permanece `False` apenas por compatibilidade de assinatura; o tamanho da fonte original é preservado e o ramo obsoleto de aviso de redução foi removido de `editor_pdf.py`. Se o texto não couber com segurança, a operação é recusada.
- **Preservação do layout circundante:** o editor nunca move outros textos/elementos nem cria páginas novas para acomodar conteúdo.
- **Geometria de células (V4):** `_local_area()` usa `_extract_drawing_geometry()` e `_merge_border_segments()` para decompor traços, retângulos, quads, caminhos compostos e faixas finas preenchidas (`MAX_BORDER_THICKNESS = 4.0`), separar preenchimentos de fundo, aplicar margens de segurança e recusar trechos cobertos por imagens raster (área de sobreposição `>= 30%` com imagem `< 60%` da página). Trata-se de heurística geométrica conservadora, não de um parser universal de tabelas PDF.
- **Quebra de sequências sem espaços (V4):** `_wrap_text_rows()` divide tokens mais largos que a coluna usando `_split_clusters()` e `_fit_cluster_prefix()`, sem inserir hífens artificiais. A segmentação cobre clusters Unicode básicos (marcas combinantes `Mn`/`Mc`/`Me`, seletores de variação e ZWJ).
- **Validação diferencial pós-inserção (V5):** `_draw_paragraph()` captura `before_words = page.get_text("words", clip=box)` imediatamente antes de `insert_text()` (já após a redação), compara contra `after_words` via `Counter` de `_word_key` (texto + bbox arredondada em 2 casas), recusa se alguma palavra preexistente na região desaparecer/mudar e exige igualdade exata `extracted_tokens == expected_tokens`. Não há fallback permissivo por substring. Essa etapa valida os tokens extraídos na região `box`; a proteção de texto externo ao parágrafo em `replace_paragraph()` é complementada pela assinatura de glifos (`signature()`) antes e depois da redação.
- **Rollback transacional:** qualquer exceção fecha `candidate`, deixando `self.doc`, `self.modified` e `self._undo` inalterados; na interface, `App._open_text_editor()` preserva o rascunho digitado em `TextDialog.set_draft()` para ajuste.

---

## Fronteiras entre interface e núcleo

- **O que está bem isolado:** `pdf_core.py` não importa `tkinter` nem conhece widgets. Toda lógica de negócio de PDF reside em `pdf_core.py`.
- **Pequeno vazamento de fronteira:** `editor_pdf.py` ainda importa `pymupdf` para criar `pymupdf.Matrix` na rasterização da página (`draw_page`) e miniaturas (`thumb_image`), e manipula `Rect` retornado por `pdf_core.display_rect()`.

---

## Execução local, persistência, renderização e distribuição

- **Execução local e persistência:** não há banco de dados nem servidor. `PdfDocument.save_as(path)` recusa sobrescrever o arquivo aberto, gera uma cópia temporária, aplica `subset_fonts()`, salva com `garbage=3, deflate=True` mantendo a criptografia original em arquivo `.tmp` e substitui atomicamente via `os.replace()`.
- **Renderização:** `PyMuPDF` rasteriza página/miniatura para `Pixmap`, convertido em bytes PPM para `tk.PhotoImage` em `photo_from_pixmap()`. Após desenhar a página, `pymupdf.TOOLS.store_shrink(100)` reduz o cache interno de renderização.
- **Distribuição (Windows):** [gerar_exe.bat](../gerar_exe.bat) cria `.venv` com Python 3.12, instala `requirements.txt`, instala `pymupdf==2.0` com `--no-deps` e empacota `dist\EditorPDF.exe` via `PyInstaller --onefile --windowed`.
  - **Atenção operacional:** rodar o código-fonte (`python editor_pdf.py`) **não** atualiza `dist\EditorPDF.exe`. Após alterações aprovadas, é obrigatório fechar instâncias abertas, executar `gerar_exe.bat` e validar o novo executável antes da distribuição. O incidente histórico de redução de fonte reportado antes da V4 ocorreu em um executável compilado em revisão anterior, não no comportamento atual da v1.2.0.

---

## Dependências por categoria

| Categoria | Tecnologia | Uso real no projeto | Link oficial |
|---|---|---|---|
| **Runtime** | Python 3.12 | Linguagem e runtime principal (exigido pelo `gerar_exe.bat`) | [python.org](https://www.python.org/) |
| **Runtime** | Tkinter / ttk | Interface gráfica (biblioteca padrão) | [docs.python.org](https://docs.python.org/3/library/tkinter.html) |
| **Runtime** | PyMuPDF (`pymupdf==2.0`) | Leitura, edição, redação, geometria vetorial e renderização (`--no-deps`) | [pymupdf.readthedocs.io](https://pymupdf.readthedocs.io/) |
| **Runtime** | Pillow (`pillow==13.0.0`) | Conversão/transparência de imagens e traços de assinatura | [pillow.readthedocs.io](https://pillow.readthedocs.io/) |
| **Build** | PyInstaller (`pyinstaller==6.22.3`) | Empacotamento em `.exe` único no Windows | [pyinstaller.org](https://pyinstaller.org/) |
| **Testes** | `unittest` | Suíte automatizada (stdlib, 7 módulos) | [docs.python.org](https://docs.python.org/3/library/unittest.html) |
| **Ambiente** | `pip` / `venv` | Gerenciamento de pacotes e ambiente virtual | [packaging.python.org](https://packaging.python.org/) |

---

## Comparação conceitual: MVC Web (Laravel) vs. Desktop Atual

| Conceito MVC | Equivalente aproximado no Editor PDF | Situação atual |
|---|---|---|
| **Model / Services** | `PdfDocument`, `TextRun`, `Paragraph`, `EditResult`, `PlacedImage` e funções de `pdf_core.py` | Isolado da UI, porém concentrando múltiplos subdomínios em um arquivo de 1.351 linhas. |
| **View** | Widgets Tkinter em `App`, `TextDialog`, `DrawDialog`, `SignatureChoice` | Misturada com lógica de controle dentro de `App`. |
| **Controller** | Callbacks e handlers de eventos em `App` (`open_dialog`, `edit_text_at`, `confirm_line_selection`, `undo`, etc.) | Acoplado à View na mesma classe `App`. |

**Conclusão:** o projeto segue uma separação prática em **2 camadas** (Interface + Núcleo), não um MVC completo.

---

## Motivação da stack, trade-offs e metodologia futura de benchmark

- **Intenção de desempenho (não medida):** a escolha por Python + Tkinter + PyMuPDF buscou evitar o peso de empacotar um navegador/runtime web (como Electron), mantendo poucas dependências e inicialização direta.
- **Trade-offs observados no código:**
  - *Vantagens:* simplicidade de empacotamento, sem processo Chromium/Node embarcado, processamento 100% local.
  - *Limitações:* visual nativo mais simples do Tkinter, gerenciamento manual de caches/redesenho e custo de memória nas cópias transacionais (`_copy_document()`) e `Pixmap`s em zoom alto — mitigado parcialmente pelo undo em disco (`self._tmp`) e `store_shrink(100)`.
- **Separação entre intenção e evidência:** **não há benchmark formal medido** para RAM, CPU ou tempo de inicialização do `.exe`. Qualquer afirmação quantitativa de desempenho depende de medição futura.

### Metodologia sugerida para benchmark futuro
1. **Cenários:** estado ocioso (*idle*), abertura, navegação/zoom, edição localizada em célula, recomposição de parágrafo e salvamento com subset de fontes.
2. **Amostras:** PDF pequeno (1–5 páginas, texto simples) e PDF grande (50+ páginas ou com múltiplas imagens).
3. **Métricas:** pico de memória (MB), uso médio de CPU (%), tempo até janela pronta (ms/s) e tamanho final do `EditorPDF.exe` (MB).
