# Resumo para Apresentação — Editor PDF

## Explicação de 30 segundos

O **Editor PDF** (**v1.2.0**) é um aplicativo desktop gratuito e de código aberto para Windows que permite editar PDFs localmente — corrigir textos com quebra automática em células, recompor parágrafos, juntar ou reorganizar páginas e inserir assinaturas visuais — sem enviar documentos para a internet e sem exigir assinatura paga. Foi construído em **Python 3.12** com **Tkinter** e **PyMuPDF**, e distribuído como um único executável (`EditorPDF.exe`) que funciona sem instalação.

---

## Explicação de 2 minutos

- **Problema:** muitas pessoas precisam fazer ajustes pontuais em PDFs (corrigir um campo de formulário, atualizar um parágrafo, remover ou girar páginas, assinar um documento), mas acabam recorrendo a sites online (expondo documentos sensíveis) ou softwares pagos pesados.
- **Solução:** um editor desktop 100% local, focado em segurança e integridade do documento: o arquivo original nunca é sobrescrito (sempre **Salvar como**), há histórico de **Desfazer** (`Ctrl+Z`, até 15 passos em disco), suporte a PDFs protegidos por senha e validação transacional que recusa alterações inseguras antes de modificar o documento.
- **Evolução na v1.2.0:**
  - Edição localizada multilinha com quebra automática entre palavras e também para sequências longas sem espaços, respeitando bordas de células (inclusive tabelas formadas por faixas finas preenchidas ou segmentos independentes) sem reduzir automaticamente a fonte.
  - Reconhecimento conservador de blocos a partir de **duas linhas** (incluindo blocos curtos, negrito uniforme e regiões próximas às margens), com opção de **Selecionar linhas...** quando o agrupamento automático não é confiável.
  - Validação diferencial pós-inserção que protege textos vizinhos e confere a extração exata dos tokens inseridos, preservando o rascunho no modal caso a edição seja recusada.
- **Arquitetura:** separação prática em duas camadas — interface gráfica em [editor_pdf.py](../editor_pdf.py) (Tkinter/ttk) e núcleo de processamento em [pdf_core.py](../pdf_core.py) (PyMuPDF + Pillow sob demanda). O empacotamento via **PyInstaller** gera `dist\EditorPDF.exe` para Windows.
- **Qualidade e validação:** a última execução conhecida da suíte automatizada pelo proprietário no Windows registrou **132 testes aprovados** (`Ran 132 tests in 32.245s` — `OK`), cobrindo testes unitários, regressões sintéticas, mocks de interface e duas fixtures versionadas (6 páginas sintéticas e 14 páginas de formulário anonimizado). A quebra de linha em célula foi confirmada manualmente no PDF real; demais cenários de uso real e o novo executável dependem da validação final do usuário.
- **Trade-offs e limites:** a escolha por Python + Tkinter priorizou simplicidade e ausência de navegador embarcado. O editor não promete compatibilidade universal com qualquer PDF: textos rasterizados/digitalizados não são editáveis (não há OCR), trechos sobrepostos a imagens são recusados por segurança, a detecção de tabelas/bordas é conservadora e a edição localizada não garante recomposição centralizada ou alinhada à direita. Ainda não há benchmark formal medido de RAM/CPU.

---

## Perguntas técnicas prováveis e respostas verificáveis

1. **Por que Python e Tkinter em vez de Electron/React?**
   - Para evitar empacotar um navegador inteiro e manter o código enxuto em dois módulos principais. *Nota:* a intenção foi baixo consumo de CPU/RAM, mas ainda não há benchmark comparativo medido.
2. **Por que não há backend?**
   - Todo o processamento ocorre localmente na máquina do usuário via PyMuPDF e sistema de arquivos, garantindo privacidade sem tráfego de rede.
3. **Como funciona a edição de texto no PDF?**
   - O programa não "pinta um quadrado branco" por cima: ele valida o layout em página de prova, aplica redação real (`add_redact_annot` + `apply_redactions`) para remover o texto antigo, insere o novo texto com `insert_text` e executa validação diferencial das palavras extraídas antes de confirmar a transação.
4. **Como o programa lida com fontes e bugs de glifos?**
   - Tenta primeiro a fonte equivalente da mesma família no sistema (`WINDIR\Fonts`), validando todos os glifos em uma página de prova (`_validated_font`). Se não encontrar ou faltar algum glifo, tenta a fonte incorporada completa no PDF (ignorando subsets parciais) ou recorre a uma alternativa segura, sinalizando `EditResult.similar_font` para avisar o usuário. Se nenhuma fonte suportar os caracteres, recusa a alteração.
5. **Como funciona a recomposição de parágrafos (reflow) e a expansão em células?**
   - Quando detecta prosa homogênea com **duas ou mais linhas** (estilo uniforme, alinhamento confiável e sem colisão com colunas, tabelas, campos independentes ou elementos gráficos), permite editar o bloco inteiro ou apenas o trecho clicado; se não houver confiança, oferece seleção explícita de linhas (`build_paragraph_from_runs()`).
   - Na edição localizada, `_local_area()` identifica limites úteis da célula/página (incluindo bordas vetoriais e faixas finas preenchidas) e quebra o texto automaticamente em múltiplas linhas — inclusive sequências longas sem espaços — mantendo o tamanho original da fonte. Se não houver espaço seguro, recusa a alteração preservando documento, histórico e rascunho; não reduz a fonte nem move outros elementos.
6. **A assinatura tem validade jurídica de certificado digital?**
   - Não. Trata-se de uma assinatura visual (imagem PNG transparente inserida na página), diferente de assinatura digital criptográfica com certificado (e-CPF, gov.br).
7. **Como o projeto se compara ao MVC (Laravel)?**
   - `pdf_core.py` atua próximo à camada de Model/Serviços, enquanto `editor_pdf.py` mistura View e Controller. Uma proposta de refatoração modular está documentada em [REFACTORING_PLAN.md](REFACTORING_PLAN.md), sem execução imediata prevista.
