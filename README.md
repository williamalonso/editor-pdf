<h1 align="center">Editor PDF</h1>

<p align="center">Editor de PDF gratuito, de código aberto e com processamento local.</p>

<p align="center">Versão 1.2.0</p>

---

## 🤔 Sobre o projeto

O **Editor PDF** é um aplicativo gratuito e de código aberto para qualquer pessoa que precise editar documentos PDF, seja para uso pessoal, acadêmico ou profissional.

O projeto surgiu da necessidade de realizar ajustes em documentos de forma prática, sem depender de plataformas online ou contratar assinaturas de serviços pagos. Com ele, é possível corrigir textos, reorganizar páginas, reunir documentos e inserir assinaturas visuais diretamente no computador.

O aplicativo tem como plataforma principal o **Windows** e pode ser utilizado sem conhecimentos de programação ou instalação de Python. O código-fonte também está disponível para quem deseja estudar, adaptar ou contribuir com o projeto.

Todos os documentos são processados localmente, sem necessidade de enviá-los para servidores externos. A execução pelo código-fonte no Linux também é documentada, embora a distribuição oficial seja voltada ao Windows.

---

## 🚀 Tecnologias

O projeto utiliza as seguintes tecnologias, com links para suas páginas e documentações oficiais:

### Aplicativo e processamento de PDFs
- [Python](https://www.python.org/) — Linguagem principal do projeto (Python 3.12 exigido pelo script de build no Windows).
- [Tkinter](https://docs.python.org/3/library/tkinter.html) — Biblioteca padrão do Python usada para construir a interface gráfica.
- [PyMuPDF](https://pymupdf.readthedocs.io/) (`pymupdf==2.0`) — Motor de leitura, renderização, edição de texto, manipulação de páginas e inserção/remoção de imagens em PDF.
- [Pillow](https://pillow.readthedocs.io/) (`pillow==13.0.0`) — Biblioteca de processamento de imagens usada no suporte a assinaturas e renderização.

### Empacotamento e distribuição
- [PyInstaller](https://pyinstaller.org/) (`pyinstaller==6.22.3`) — Empacota o aplicativo e suas dependências em um único executável (`EditorPDF.exe`) para Windows.

---

## ✨ Funcionalidades

- **Operações de páginas:**
  - Juntar múltiplos PDFs em um único documento.
  - Remover, girar ou reordenar páginas, inclusive arrastando as miniaturas na barra lateral.
- **Correção de texto:**
  - **Edição localizada com quebra automática:** clique em um trecho do PDF, digite ou cole textos maiores (inclusive com quebras manuais) ou troque a cor; o texto antigo é removido de verdade e o novo conteúdo quebra automaticamente em múltiplas linhas preservando o tamanho original da fonte, desde que haja espaço seguro sem invadir outros elementos.
  - **Recomposição de blocos e parágrafos:** ao reconhecer blocos homogêneos com duas ou mais linhas (incluindo blocos curtos, negrito uniforme e regiões próximas ao topo ou rodapé), estilo uniforme e alinhamento confiável, permite editar o bloco completo ou apenas o trecho clicado, redistribuindo palavras entre linhas. Quando o agrupamento automático não for confiável, oferece seleção explícita de linhas.
  - **Preservação de fontes:** tenta reutilizar a fonte original quando compatível ou utiliza uma alternativa visualmente próxima, exibindo aviso quando há substituição.
- **Assinaturas:**
  - Desenhar assinatura com o mouse ou escolher uma imagem (`.png`, `.jpg`, `.jpeg`, `.bmp`, `.webp`), posicionar e ajustar o tamanho.
  - Remover assinatura (ou imagem que ocupe menos de 60% da página), inclusive de PDFs já salvos, mediante confirmação.
  - *Nota:* a assinatura aplicada é uma imagem inserida na página; **não** equivale a uma assinatura digital criptográfica com certificado nem oferece, por si só, as mesmas garantias de autenticidade e integridade.
- **PDFs protegidos:** solicita a senha ao abrir documentos criptografados.
- **Desfazer e segurança:** histórico de desfazer (`Ctrl+Z`) e salvamento sempre em novo arquivo (**Salvar como**), preservando o documento original.

### Atalhos de teclado

| Tecla | Ação |
|---|---|
| `Ctrl+O` | Abrir PDF |
| `Ctrl+S` | Salvar como |
| `Ctrl+Z` | Desfazer |
| `Delete` | Remover páginas selecionadas |
| `Page Up` / `Page Down` | Trocar de página |
| `Ctrl` + roda do mouse | Zoom |
| `Enter` *(no diálogo de correção de texto)* | Inserir quebra de linha manual |
| `Ctrl+Enter` *(no diálogo de correção de texto)* | Aplicar correção |
| `Esc` *(no diálogo ou na seleção de linhas)* | Cancelar |

---

## 📥 Download e uso (Windows)

Esta é a forma recomendada para quem quer apenas usar o programa, sem instalar Python ou ferramentas de desenvolvimento.

### Como baixar

[**Baixar EditorPDF.exe — versão mais recente**](https://github.com/williamalonso/editor-pdf/releases/latest/download/EditorPDF.exe)

Se preferir consultar as novidades e versões anteriores, siga os passos abaixo.

1. Acesse a página de lançamentos: [releases/latest](https://github.com/williamalonso/editor-pdf/releases/latest).
2. Role até a seção **Assets** e clique em **`EditorPDF.exe`** para baixar.
3. Salve o arquivo em uma pasta de sua preferência (por exemplo, `Documentos` ou `Área de Trabalho`).
4. **Atualizando uma versão anterior:** feche o Editor PDF caso esteja aberto e substitua o `EditorPDF.exe` antigo pelo novo. Mantenha sempre uma cópia de segurança dos seus PDFs originais.

### Como usar
1. Dê um duplo clique em **`EditorPDF.exe`** para abrir o programa (não é necessário instalar Python).
2. Clique em **Abrir** (`Ctrl+O`) e selecione o arquivo PDF desejado.
3. **Para corrigir texto:** ative o modo **Corrigir texto** e clique sobre o trecho que deseja alterar. Quando o programa reconhecer um parágrafo completo, você poderá escolher entre editar o parágrafo todo ou apenas o trecho clicado.
4. **Para assinar:** clique em **Assinatura**, desenhe ou selecione uma imagem, posicione na página e clique em **Aplicar assinatura**.
5. **Para remover assinatura:** ative **Remover assinatura**, clique sobre a assinatura e confirme a remoção.
6. Clique em **Salvar como** (`Ctrl+S`) para gravar o resultado em um **novo arquivo**.
7. Abra o PDF salvo em um leitor externo (como navegador, Adobe Reader ou outro visualizador) para conferir o resultado final.

### Limitações importantes
- **Blocos e parágrafos:** a detecção é conservadora para preservar o documento. Estilos mistos, campos independentes (`Rótulo: valor`), colunas paralelas, tabelas, gráficos sobrepostos, hifenização no fim da linha ou alinhamento incerto mantêm a edição localizada, com explicação. Quando desejar unir linhas que não foram agrupadas automaticamente, utilize **Selecionar linhas...** no modal.
- **Espaço disponível:** tanto a recomposição de blocos quanto a edição localizada com quebra automática utilizam apenas o espaço livre antes do próximo elemento (textos, imagens, gráficos, tabelas ou anotações). Sequências longas sem espaços podem ser divididas entre linhas, respeitando os limites disponíveis. Se o conteúdo não couber com segurança, a alteração é recusada preservando o documento, o histórico de desfazer e o texto digitado para ajuste; outros elementos não são movidos e a fonte não é reduzida automaticamente.
- **Fontes:** quando a fonte original não puder ser reutilizada com segurança, é usada uma alternativa compatível, com aviso.
- **PDFs digitalizados:** textos que fazem parte de imagens não podem ser corrigidos. Em documentos híbridos, trechos de texto selecionáveis podem ser editados quando não houver sobreposição impeditiva com imagens.
- **Tabelas e alinhamento:** a identificação de bordas e áreas livres é conservadora e depende da geometria do PDF. A edição localizada parte da posição original do trecho e não garante a recomposição centralizada ou alinhada à direita. Sequências Unicode complexas podem ter limitações na quebra de linha.
- **Remoção de assinatura:** aceita imagens que ocupem menos de 60% da página. Imagens maiores são tratadas como digitalização e não podem ser removidas; assinaturas que já fazem parte de uma imagem digitalizada também não saem separadamente.

---

## 🙅 Instalação e uso pelo código-fonte

> Esta seção é **opcional** e destinada a desenvolvedores ou pessoas que desejam rodar ou modificar o código-fonte diretamente.

### Pré-requisitos
- [Git](https://git-scm.com/downloads) (opcional se optar por baixar o ZIP).
- [Python 3.12](https://www.python.org/downloads/) (versão exigida pelo `gerar_exe.bat` no Windows; no Linux, recomenda-se Python 3.12+).

### 1. Obter o código-fonte

**Opção A — Via Git (HTTPS, sem necessidade de chave SSH):**
No Windows, abra o PowerShell pelo menu Iniciar. No Linux, abra o Terminal. Navegue até a pasta onde deseja guardar o projeto (por exemplo, usando `cd` seguido do caminho da pasta) e execute os comandos abaixo, um de cada vez:

```bash
git clone https://github.com/williamalonso/editor-pdf.git
cd editor-pdf
```

**Opção B — Via Download ZIP:**
1. Na página do repositório no GitHub, clique em **Code** > **Download ZIP**.
2. Extraia o arquivo `.zip` em uma pasta.
3. Abra o terminal/PowerShell dentro da pasta extraída (`editor-pdf`).

### 2. Configurar ambiente e executar

Execute os comandos dentro da pasta do projeto, onde estão `editor_pdf.py` e `requirements.txt`. O ambiente virtual (`.venv`) mantém as dependências do aplicativo separadas das demais instalações de Python do computador.

#### Windows (PowerShell)

1. Verifique se o Python 3.12 está instalado:
```powershell
py -3.12 --version
```
Se o comando falhar, instale o Python 3.12 pelo [site oficial](https://www.python.org/downloads/). Se estiver usando o gerenciador de instalação do Python para Windows, também pode executar `py install 3.12`. Depois, repita a verificação.

2. Crie e ative o ambiente virtual:
```powershell
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
```

3. Instale as dependências (a `pymupdf==2.0` é instalada com `--no-deps` para evitar pacotes de IA pesados que o programa não utiliza):
```powershell
python -m pip install -r requirements.txt
python -m pip install --no-deps pymupdf==2.0
```

4. Execute o programa:
```powershell
python editor_pdf.py
```
*(Ou diretamente sem ativar o ambiente: `.venv\Scripts\python.exe editor_pdf.py`.)*

#### Linux (Ubuntu / Debian / Linux Mint)

> **Nota:** o projeto é desenvolvido e empacotado prioritariamente para Windows. As instruções abaixo permitem executar o código-fonte no Linux, mas não representam suporte oficial equivalente ao executável Windows. O arquivo `.exe` da página de Releases não é um executável nativo de Linux.

1. Confira a versão do Python com `python3 --version`. Recomenda-se Python 3.12 ou superior. Instale os componentes de ambiente virtual e interface gráfica disponíveis na sua distribuição:
```bash
sudo apt update
sudo apt install python3 python3-venv python3-tk
```

2. Crie e ative o ambiente virtual:
```bash
python3 -m venv .venv
source .venv/bin/activate
```

3. Instale as dependências (a `pymupdf==2.0` vai com `--no-deps`):
```bash
python -m pip install -r requirements.txt
python -m pip install --no-deps pymupdf==2.0
```

4. Execute o programa:
```bash
python editor_pdf.py
```

### 3. Executar novamente após a instalação

Nas próximas utilizações, não é necessário reinstalar as dependências. Abra o terminal na pasta do projeto e execute:

**Windows (PowerShell):**

```powershell
.\.venv\Scripts\python.exe editor_pdf.py
```

**Linux:**

```bash
.venv/bin/python editor_pdf.py
```

---

## 📦 Gerar executável (Windows)

Para gerar o arquivo distribuível `dist\EditorPDF.exe` a partir do código-fonte:

- **Pré-requisito:** Python 3.12 instalado no Windows (acessível via `py -3.12`).
- **Diferença:** executar `python editor_pdf.py` roda o programa em modo de desenvolvimento; executar `gerar_exe.bat` cria o ambiente virtual `.venv` (se ainda não existir), instala as dependências e empacota tudo em um único `.exe` com PyInstaller.

No PowerShell, dentro da pasta `editor-pdf`, execute:

```powershell
.\gerar_exe.bat
```

Ao final, o executável estará disponível em `dist\EditorPDF.exe`.

> **Importante:** alterações no código-fonte não atualizam automaticamente o executável. Após aprovar os testes, feche instâncias abertas do editor, execute novamente `gerar_exe.bat`, confira a data de modificação do arquivo e valide o novo executável antes de distribuí-lo.

---

## 🧪 Testes

Os testes automatizados utilizam o módulo `unittest` da biblioteca padrão do Python. A versão 1.2.0 teve **132 testes aprovados no Windows**, incluindo testes unitários, de integração, de regressão e da lógica da interface.

A suíte utiliza PDFs gerados em pastas temporárias e duas fixtures versionadas: `validacao_manual.pdf` (documento sintético de 6 páginas) e `formulario_real_anonimizado.pdf` (formulário anonimizado de 14 páginas). A cobertura inclui reconhecimento de parágrafos, quebra de linhas, expansão em células, preservação de fontes e elementos vizinhos, integridade textual, rollback, desfazer, salvamento e reabertura.

Os testes de interface não substituem uma validação manual do executável distribuído. As fixtures originais devem permanecer intactas durante os testes.

**Windows (PowerShell):**
```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

**Linux:**
```bash
.venv/bin/python -m unittest discover -s tests -v
```

---

## 📁 Estrutura do projeto

```text
editor-pdf/
├── editor_pdf.py        # Interface gráfica (Tkinter) e ponto de entrada
├── pdf_core.py          # Núcleo de operações em PDF (páginas, texto, assinaturas, desfazer)
├── gerar_exe.bat        # Script Windows para criar .venv, instalar dependências e gerar .exe
├── requirements.txt     # Dependências fixas (pillow, pyinstaller; pymupdf instalada via --no-deps)
├── LICENSE              # Licença GNU Affero General Public License v3.0 (AGPL-3.0)
├── README.md            # Documentação do projeto
├── .gitignore           # Regras para ignorar artefatos locais e arquivos sensíveis
└── tests/               # Suíte de testes automatizados
    ├── fixtures/
    │   ├── validacao_manual.pdf
    │   └── formulario_real_anonimizado.pdf
    ├── test_cell_expansion.py
    ├── test_core.py
    ├── test_extraction_integrity.py
    ├── test_fixture_integration.py
    ├── test_paragraphs.py
    ├── test_real_form_fixture.py
    └── test_ui.py
```

*Artefatos gerados localmente (não versionados):* `.venv/` (ambiente virtual), `dist/` (onde fica `EditorPDF.exe`), `build/` e `__pycache__/`.

---

## 🔒 Privacidade e segurança

- **Processamento local:** seus PDFs e assinaturas são processados apenas na sua máquina.
- **Preserve os originais:** o programa salva sempre via **Salvar como** em um novo arquivo; mantenha cópias de segurança dos documentos importantes.
- **Não versione documentos reais:** o arquivo `.gitignore` ignora arquivos não rastreados que correspondam a `*.pdf` e arquivos de assinatura (`assinatura*`, `*assinatura*.png`, `*assinatura*.jpg`, `*assinatura*.jpeg`), mas isso **não substitui** a conferência manual antes de um `git add` ou `git commit`. Nunca envie documentos reais em issues ou pull requests.
- **Fixtures de testes:** utilize somente documentos sintéticos ou previamente anonimizados e revisados para distribuição. Nunca versione o documento real original, dados pessoais ou informações confidenciais.
- **Conferência final:** após editar e salvar, abra o PDF resultante em um visualizador externo para confirmar que o conteúdo e a formatação estão corretos antes de enviá-lo ou descartá-lo.

---

## ⚠️ Solução de problemas

- **Python 3.12 ausente no Windows:** se `py -3.12 --version` ou `gerar_exe.bat` falhar, instale o Python 3.12 pelo [site oficial](https://www.python.org/downloads/) e certifique-se de incluir o `py` launcher.
- **Erro ao instalar dependências / pacotes de IA pesados:** instale sempre `requirements.txt` primeiro e depois `pip install --no-deps pymupdf==2.0`, exatamente como faz o `gerar_exe.bat`.
- **Executável não gerado em `dist\EditorPDF.exe`:** verifique se o Python 3.12 está acessível via `py -3.12`, se há conexão com a internet para baixar os pacotes na primeira execução e se não há instância antiga do `EditorPDF.exe` aberta bloqueando a gravação.
- **Fonte alterada após correção:** quando a fonte original do PDF não pode ser reutilizada com segurança, o programa utiliza uma alternativa compatível e exibe um aviso.
- **Parágrafo não reconhecido (apenas edição localizada):** ocorre quando há estilos mistos, campos independentes, hifenização, colunas, tabelas ou alinhamento incerto. Nesses casos, você pode usar a edição localizada (que já suporta quebra automática de linhas) ou clicar em **Selecionar linhas...** para escolher manualmente as linhas desejadas.

---

## 📄 Licença

Este projeto está licenciado sob a **GNU Affero General Public License v3.0 (AGPL-3.0)** — consulte o arquivo [LICENSE](LICENSE) para mais detalhes (mesma licença utilizada pela biblioteca [PyMuPDF](https://github.com/pymupdf/PyMuPDF)).

---

<h3 align="center">William Alonso</h3>
