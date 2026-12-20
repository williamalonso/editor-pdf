# Documentação Técnica e Arquitetural — Editor PDF

Este diretório contém a auditoria arquitetural e a documentação técnica de referência do **Editor PDF** (**versão 1.2.0**), consolidando o estado observado após as seis rodadas incrementais de estabilização (V1–V6, nomenclatura interna das rodadas de correção, distinta da versão pública). O material é voltado para compreensão gerencial e técnica, manutenção segura e planejamento futuro de refatoração modular.

---

## Ordem recomendada de leitura

1. **[PROJECT_OVERVIEW.md](PROJECT_OVERVIEW.md)** — Resumo executivo (30 segundos e 2 minutos), capacidades, limitações reais e perguntas técnicas frequentes.
2. **[ARCHITECTURE.md](ARCHITECTURE.md)** — Visão arquitetural em duas camadas, stack, fronteiras, pipeline compartilhado de edição, transações e metodologia futura de benchmark.
3. **[CODE_MAP.md](CODE_MAP.md)** — Árvore real, métricas de linhas, mapa de símbolos/helpers, estado compartilhado e mapeamento da suíte de testes.
4. **[EXECUTION_FLOWS.md](EXECUTION_FLOWS.md)** — Fluxos funcionais detalhados (edição localizada, parágrafos, seleção explícita, geometria de células, quebra de tokens, validação diferencial, fontes, salvamento, undo e assinaturas) com diagramas Mermaid.
5. **[REFACTORING_PLAN.md](REFACTORING_PLAN.md)** — Proposta futura de modularização incremental e reversível (não implementada nem aprovada para execução imediata).

---

## Resumo de uma página

O **Editor PDF** é uma aplicação desktop local (prioritariamente Windows, com execução via código-fonte também documentada para Linux) construída em **Python 3.12** com **Tkinter/ttk** para interface gráfica, **PyMuPDF (`pymupdf==2.0`, instalada com `--no-deps`)** para leitura, edição, redação e renderização de PDFs, **Pillow (`pillow==13.0.0`)** para tratamento de imagens de assinatura e **PyInstaller (`pyinstaller==6.22.3`)** para empacotamento em executável único (`dist\EditorPDF.exe`).

O código de produção permanece organizado em dois módulos principais:
- [editor_pdf.py](../editor_pdf.py) (**1.109 linhas**): interface gráfica, diálogos (`TextDialog` multilinha, `DrawDialog`, `SignatureChoice`), eventos de mouse/teclado, seleção explícita de linhas, cache de miniaturas (`self.thumbs`, limite `THUMB_CACHE = 30`) e orquestração das ações do usuário.
- [pdf_core.py](../pdf_core.py) (**1.351 linhas**): núcleo de operações em PDF sem dependência de `tkinter` — abertura, manipulação de páginas, detecção conservadora de parágrafos (`>= 2` linhas), reconhecimento de bordas e áreas livres em células, quebra automática de palavras e de sequências longas sem espaços, resolução/validação de fontes, validação diferencial pós-inserção, assinaturas visuais, histórico de desfazer em disco (`MAX_UNDO = 15`) e salvamento seguro via **Salvar como**.

### Suíte de testes automatizados (evidência histórica)
A suíte utiliza `unittest` (stdlib) distribuída em **7 módulos** em `tests/` (`test_core.py`, `test_paragraphs.py`, `test_ui.py`, `test_fixture_integration.py`, `test_real_form_fixture.py`, `test_cell_expansion.py` e `test_extraction_integrity.py`) e **2 fixtures versionadas**: `tests/fixtures/validacao_manual.pdf` (6 páginas sintéticas) e `tests/fixtures/formulario_real_anonimizado.pdf` (14 páginas anonimizadas).
- Última execução conhecida registrada pelo proprietário no Windows: **`Ran 132 tests in 32.245s` — `OK`**.
- Comandos de execução:
  - **Windows (PowerShell):** `.\.venv\Scripts\python.exe -m unittest discover -s tests -v`
  - **Linux:** `.venv/bin/python -m unittest discover -s tests -v`
- A suíte combina testes unitários, de integração sobre PDFs temporários/fixtures e de lógica de interface com mocks de diálogos Tkinter; não constitui teste E2E desktop do `.exe` nem garante cobertura de 100%.

---

## Glossário básico

| Termo | Significado no contexto do Editor PDF | Analogia aproximada (React / Laravel) |
|---|---|---|
| **Event loop** | Loop principal do Tkinter (`root.mainloop()`) que aguarda cliques, teclas e redesenhos da janela. | Ciclo de eventos do navegador / DOM. |
| **Callback** | Função associada a um botão, atalho ou evento (`command=...`, `.bind(...)`) executada quando o usuário age. | Handler `onClick` / `onChange` no React. |
| **Widget** | Elemento visual da interface (botão, `Canvas`, `Toplevel`, `tk.Text`, barra de rolagem). | Componente de UI / elemento HTML. |
| **Documento** | Instância aberta de um PDF (`pymupdf.Document`, encapsulada em `PdfDocument`). | Entidade/Model principal carregada em memória. |
| **Página** | Uma folha do PDF (`pymupdf.Page`), com dimensões, rotação e conteúdo vetorial/textual/raster próprio. | Item de uma coleção dentro do documento. |
| **Span / TextRun** | `Span` é o menor trecho contínuo retornado pelo PDF com mesmo estilo; `TextRun` agrupa spans contíguos de mesmo estilo na mesma linha horizontal. | Nó de texto estilizado (`<span>`). |
| **Glifo** | Representação visual de um caractere dentro de uma fonte. Se ausente ou com mapeamento inválido, a edição é recusada ou usa fonte alternativa validada. | Caractere suportado por uma `@font-face`. |
| **Fonte incorporada (subset)** | Fonte embutida no PDF frequentemente contendo apenas os glifos originais. Subsets (`^[A-Z]{6}\+`) são ignorados na reutilização direta para evitar perda de cmap ou largura de espaço. | Subconjunto de fonte empacotado no asset. |
| **Geometria de célula** | Extração de segmentos horizontais/verticais a partir de traços vetoriais, retângulos, quads, caminhos compostos e faixas finas preenchidas (`<= 4,0 pt`), distinguindo bordas de preenchimentos de fundo. | Cálculo de `bounding box` / limites de célula de tabela. |
| **Reflow** | Recomposição automática das quebras de linha (entre palavras e, quando necessário, entre clusters de sequências longas sem espaços) preservando o tamanho original da fonte dentro dos limites seguros. | Quebra automática de bloco CSS (`overflow-wrap: anywhere` + `text-align`). |
| **Validação diferencial** | Comparação em `_draw_paragraph()` entre palavras extraídas em `clip=box` antes (pós-redação) e depois de `insert_text()`, isolando palavras vizinhas preexistentes via `Counter` e conferindo igualdade exata dos tokens inseridos. | Snapshot diff restrito ao trecho inserido antes do commit. |
| **Transação e rollback** | Padrão em `PdfDocument.replace_text()` e `replace_paragraph()`: a edição executa sobre uma cópia completa (`_copy_document()`); qualquer `Exception` fecha e descarta a cópia sem tocar `self.doc`, `self.modified` ou `self._undo`. | `DB::transaction()` com rollback automático em falha. |
| **Undo (Desfazer)** | Pilha de snapshots em disco (`self._undo`, até `MAX_UNDO = 15` estados em `self._tmp`) para reverter alterações sem sobrecarregar a RAM. | Histórico de estado (pilha de snapshots). |
| **Empacotamento** | Geração de `dist\EditorPDF.exe` via PyInstaller (`gerar_exe.bat`). Alterações no código-fonte não atualizam o `.exe` automaticamente; é necessário regenerá-lo antes de distribuir. | Build de produção (`vite build`) incluindo o runtime Python. |
