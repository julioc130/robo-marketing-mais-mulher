# Robô de Prospecção e Marketing — Mais Mulher

## Status

Primeira versão em desenvolvimento desde 21/11/2026. A base Django/MySQL, o painel, a importação CSV/XLSX e as campanhas estão implementados. O envio pela API oficial está desligado por padrão. Não houve coleta na internet, importação de dados reais nem envio de mensagens. As seções de planejamento abaixo continuam registrando o escopo desejado; consulte a seção de implementação para distinguir o que já existe.

## Implementação inicial — 21/11/2026

### Demonstração local

Com a pasta do projeto aberta no VS Code, execute `./start` no terminal Git Bash. Abra o **Estúdio de Campanhas** em `http://127.0.0.1:8769/painel/` e entre com o usuário `demo` e a senha `MaisMulher123`. Essa conta é exclusiva da demonstração local. Encerre com **Ctrl+C**.

Em uma instalação nova no Windows, prepare o ambiente uma vez:

```bash
py -3.12 -m venv .venv
./.venv/Scripts/python.exe -m pip install --require-hashes -r requirements-demo.txt
```

No macOS ou Linux, use `python3.12 -m venv .venv` e `./.venv/bin/python -m pip install --require-hashes -r requirements-demo.txt`. Também é possível executar diretamente pelo Python com `py start.py` no Windows ou `python3 start.py` no macOS ou Linux.

A demonstração usa um banco temporário com salões fictícios, recria a fila a cada execução e mantém o envio de campanhas desativado. Para usar outra porta, execute `./start --port 8770`.

Em **Testar WhatsApp**, informe o destino, escreva a mensagem e selecione um PDF ou uma imagem JPG, PNG ou WebP de até 32 MB se quiser. Confira a prévia e clique em **Enviar pelo WhatsApp**. O painel abre o Chrome, envia para esse número e mostra o resultado na tela. Na primeira vez, vincule a conta remetente pelo QR Code e aguarde o envio. O Chrome precisa estar instalado, e a sessão vinculada fica no perfil separado `.local/whatsapp-chrome` neste computador. O fluxo usa o WhatsApp Web com Playwright e funciona no painel local iniciado com `./start`. Em instalações existentes, rode o comando de instalação das dependências acima para incluir o Playwright.

O teste pela API, com o modelo `hello_world`, fica em **Configurar WhatsApp → Integração pela API da Meta** na demonstração. A apresentação do token temporário e a verificação do destinatário ocorrem nesse fluxo.

A prévia local de PDF usa [PDF.js 6.5.438](https://github.com/mozilla/pdf.js/releases/tag/v6.5.438). Os arquivos estáticos em `crm/static/crm/vendor/pdfjs/6.5.438/` vêm do pacote oficial `pdfjs-dist` e incluem as licenças da distribuição.

### O que já existe

- Projeto Django com MySQL, InnoDB, Unicode completo (`utf8mb4`) e modo estrito.
- Painel interno em português, protegido pela autenticação e pelas permissões do Django.
- Cadastros de clientes, evidências, permissões, campanhas e envios.
- Importação CSV/XLSX com prévia obrigatória no painel, confirmação vinculada ao arquivo e ao usuário, validação e preservação de divergências.
- Filtros por UF, cidade, relacionamento e serviços; simulação com motivo de inclusão ou bloqueio.
- Preparação idempotente de mensagens, com links da loja e do Instagram. Preparar não envia.
- Cliente da API oficial do WhatsApp e webhook assinado; envio real desabilitado por padrão.

### Banco local preparado neste computador

O ambiente Python, o `.env` privado e um banco MySQL exclusivo do projeto já foram preparados neste computador. O MySQL está acessível somente pelo socket `.local/mysql.sock`, sem porta de rede. Não há clientes, campanhas ou usuários de painel cadastrados, e os envios estão desligados. Preserve o `.env` existente; ele contém as credenciais locais e não deve ser enviado a outras pessoas.

Para abrir o painel, entre nesta pasta e execute:

```bash
. .venv/bin/activate
set -a
. ./.env
set +a
python manage.py createsuperuser
python manage.py runserver 127.0.0.1:8000
```

Depois acesse `http://127.0.0.1:8000/admin/`. O MySQL local foi deixado em execução. Após reiniciar o computador, inicie-o em outro terminal, a partir da pasta do projeto, usando o binário existente neste Mac:

```bash
/opt/homebrew/bin/mysqld --no-defaults \
  --datadir="$PWD/.local/mysql" \
  --socket="$PWD/.local/mysql.sock" \
  --pid-file="$PWD/.local/mysql.pid" \
  --log-error="$PWD/.local/mysql.log" \
  --skip-networking --mysqlx=OFF
```

Essa instância é apenas de desenvolvimento e não substitui a configuração de produção. Não execute inicialização novamente sobre o diretório de dados existente. As instruções a seguir servem para instalar em um ambiente novo.

### Requisitos e instalação local

Use Python 3.12 e uma versão do MySQL suportada pelo Django 5.2. A validação desta versão utilizou MySQL 9.7.1 em uma instância temporária isolada. Não foi utilizado SQLite como substituto do MySQL.

```bash
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install --require-hashes -r requirements.txt
cp -n .env.example .env
```

No macOS, `mysqlclient` precisa das bibliotecas de desenvolvimento do MySQL e de `pkg-config` disponíveis no ambiente. Não é necessário reinstalar o servidor se já existir uma instalação compatível. Se o Python não encontrar certificados confiáveis, configure os certificados da instalação; não desative a validação TLS. Uma instalação macOS pode usar `SSL_CERT_FILE=/etc/ssl/cert.pem` se esse for o arquivo confiável do sistema.

Crie um banco novo e um usuário exclusivo para o projeto usando seu cliente administrativo MySQL. Não utilize a conta administrativa na aplicação. O banco deve ser criado com `CHARACTER SET utf8mb4`, e o usuário deve ter os privilégios necessários somente nesse banco. Para executar testes, conceda também acesso ao banco separado `test_mais_mulher`, se o banco principal se chamar `mais_mulher`.

Preencha `.env` com o nome do banco, usuário e senha. Gere uma chave própria para `DJANGO_SECRET_KEY`, por exemplo com `python -c 'import secrets; print(secrets.token_urlsafe(64))'`. A chave deve ter ao menos 50 caracteres. O arquivo `.env` fica fora do versionamento e não deve ser compartilhado.

Carregue as variáveis antes de executar os comandos — o projeto utiliza o ambiente do processo e não carrega `.env` automaticamente:

```bash
set -a
. ./.env
set +a
python manage.py check --database default
python manage.py migrate --plan
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver 127.0.0.1:8000
```

Abra `http://127.0.0.1:8000/admin/`. A conta é criada pelo operador; não existe usuário ou senha padrão. `DJANGO_DEBUG=1` é somente para desenvolvimento. Em produção, mantenha debug desligado, HTTPS e cookies seguros, e configure `DJANGO_ALLOWED_HOSTS`. Este projeto ainda não foi implantado.

As migrações iniciais criam tabelas novas. Em um banco que já contenha dados, faça backup, revise `migrate --plan` e valide a restauração antes de aplicar alterações. Para desfazer esta base em um banco de desenvolvimento vazio, revise primeiro `python manage.py migrate crm zero --plan`; o comando correspondente remove as tabelas e os dados do CRM e só deve ser executado após confirmação do responsável.

### Importar a carteira existente

Para uma exportação de respostas, marque **Arquivo de respostas do Google Forms** em **Clientes → Importar planilha**. Se o arquivo não tiver uma coluna de UF, informe a UF das respostas somente quando ela for conhecida. A prévia lista o estado de validação do WhatsApp e as pendências por linha original do arquivo. Linhas sem nome do estúdio, cidade, UF ou WhatsApp em formato válido, e linhas com telefone ou CNPJ repetido no arquivo, ficam fora da confirmação.

O campo misto CPF/CNPJ aproveita apenas valores no formato de CNPJ. Um CNPJ ausente ou duvidoso fica sinalizado e permite importar o cadastro sem documento quando os demais campos estão aptos. A situação cadastral, o CNAE e a autorização para campanhas são conferidos separadamente. O importador ignora o nome pessoal do respondente, a data de nascimento e o endereço do formulário.

No painel, acesse **Clientes → Importar planilha**, escolha o arquivo e gere a prévia. Para confirmar, selecione novamente o mesmo arquivo e marque a confirmação. O token da prévia expira em 30 minutos e só funciona para o mesmo arquivo e usuário. A importação confere novamente os dados atuais do banco ao gravar.

O exemplo `examples/clientes.csv` contém somente dados sintéticos. Cabeçalhos principais: `nome`, `cidade`, `uf`, `telefone`, `cnpj`, `email`, `instagram`, `site`, `servicos`, `relacionamento`. Valores de relacionamento: `prospect`, `current`, `former` ou os equivalentes `novo`, `atual`, `antigo`.

Limites: 5 MB, 2.000 registros e 30 colunas. CSV deve estar em UTF-8, com vírgula ou ponto e vírgula. XLSX usa somente a primeira aba; macros e fórmulas são rejeitadas. Arquivos `.xls` devem ser convertidos para CSV UTF-8 ou XLSX com valores fixos. Colunas desconhecidas são ignoradas; campos protegidos de identidade, identificadores internos do WhatsApp e autorização não são importados.

A conferência usa CNPJ exato ou nome/cidade/UF acompanhados por telefone ou e-mail correspondente. Um telefone compartilhado, sozinho, não identifica um negócio. Cadastros sem CNPJ e sem contato ficam não verificados; para esses casos, a idempotência de reimportação depende dos mesmos dados e nome de arquivo de origem. Nomes e cidades são comparados sem diferença de acentos e espaços, preservando a grafia informada no cadastro.

Divergências ficam como evidências para conferência e não sobrescrevem o cadastro; a linha inteira fica pendente quando houver conflito. Os números mostrados na prévia correspondem à posição lógica dos registros após ignorar vazios. CNPJ tem validação de formato, inclusive alfanumérico; não há consulta à Receita nem verificação de dígitos ou situação cadastral nesta etapa.

Também há importação pela linha de comando, com simulação como padrão:

```bash
python manage.py import_customers examples/clientes.csv
# Somente após conferir a simulação:
python manage.py import_customers examples/clientes.csv --apply
```

### Simular e preparar campanhas

1. Cadastre ou importe clientes.
2. Confira a identidade profissional e os contatos. Um CNPJ preenchido não confirma automaticamente o negócio.
3. Registre em **Permissões de contato** a autorização, o destino, a origem e o escopo. Importar ou comprar anteriormente não concede essa autorização.
4. Crie uma campanha com filtros e texto. Variáveis aceitas: `{nome}`, `{cidade}`, `{loja}` e `{instagram}`.
5. Abra o **Estúdio de campanhas** em `/painel/`, selecione a campanha e clique em **Rodar robô**. O painel mostra o público analisado, os motivos de bloqueio, as mensagens personalizadas e quantas estão na fila.
6. Confira o resultado. A fila recebe contatos conferidos, com autorização vigente, sem bloqueio e com telefone exclusivo. Use o procedimento abaixo para o disparo real.

É possível editar e preparar novamente registros que ainda não tiveram tentativa. Registros enviados, em processamento ou incertos não são reaproveitados para outro envio. Para uma nova abordagem comercial, crie outra campanha respeitando a autorização e a frequência acordadas.

### Integração do WhatsApp: desligada por padrão

A primeira versão suporta modelos de texto com parâmetros do corpo na ordem configurada. O texto da simulação deve corresponder ao modelo aprovado na Meta; o sistema não consulta a aprovação automaticamente. Modelos com mídia, cabeçalho dinâmico ou botões não são enviados por esta versão.

O comando abaixo apenas informa quantidades e não chama a API:

```bash
python manage.py send_campaign 1
```

Envio real exige, conjuntamente, `WHATSAPP_ENABLE_SEND=1`, credenciais próprias no ambiente, campanha ativa, modelo aprovado conferido pela equipe, destinatário elegível e `--execute`. Nenhuma dessas condições foi ativada na implementação ou nos testes. Antes de habilitar, valide a conta, o modelo, o opt-in, as cobranças e o webhook com os recursos de teste da Meta.

O endpoint é `/webhooks/whatsapp/`: a verificação GET exige `WHATSAPP_VERIFY_TOKEN`; POST exige HMAC-SHA256 com `WHATSAPP_APP_SECRET` e o identificador de número configurado. O webhook trata confirmação de envio/entrega/leitura e interrupção por `SAIR`, `PARAR`, `CANCELAR` ou `STOP`, em texto ou botão. Pedidos em outras frases e canais precisam ser registrados pela equipe no campo **Não contatar** e na permissão correspondente.

Não há resposta automática a conversas, leitura de áudio, fechamento de pedido ou armazenamento do texto recebido. Confirmações que chegam antes da resposta da API são guardadas como estado normalizado e conciliadas posteriormente, sem armazenar o payload bruto. Identificadores do WhatsApp (BSUID) são vinculados a telefones somente a partir de eventos assinados. Um pedido de interrupção por BSUID ainda não identificado pausa todos os novos envios até que um evento confiável permita identificar e bloquear o contato. Essas pendências não expiram automaticamente. Resultados incertos após falha de rede não são reenviados automaticamente. Há uma janela inevitável entre a última verificação de autorização e a aceitação pelo provedor; mantenha lotes pequenos e atendimento humano disponível.

### O que permanece pendente

- Fonte de pesquisa de novos negócios e enriquecimento na internet, com licença e acesso definidos.
- Integração de catálogo, preço, estoque e pedidos da Bagy.
- Integração de conteúdo ou métricas do Instagram; os links comerciais já estão presentes.
- Definição e ativação de campanhas reais, automação por agendamento e rotina de atendimento.
- Recursos adicionais sugeridos na conversa, como recompra e orçamento, que ainda não foram escolhidos para implementação.
- Infraestrutura definitiva, backups operacionais e validação da conta Meta.

### Verificação

```bash
python manage.py check --database default
python manage.py makemigrations --check --dry-run
python manage.py test crm --noinput --keepdb
python -m pip check
```

Validação realizada em 21/11/2026: 76 testes passaram em MySQL 9.7.1, a verificação do Django não apontou problemas, não há migrações pendentes de gerar e `pip check` não encontrou dependências quebradas.

Os testes criam um banco MySQL separado e usam arquivos e clientes sintéticos. Chamadas à API de mensagens são simuladas. Eles cobrem validação, importação, divergências, autorização do painel, CSRF, simulação, idempotência, elegibilidade, assinatura do webhook, interrupção e falhas de rede. Não equivalem a um envio real ou a um teste de produção.

## Objetivo

Criar um sistema para ajudar a Mais Mulher a encontrar e atender possíveis clientes profissionais, principalmente salões e cabeleireiras, começando por **todo o estado de Alagoas**.

O sistema deverá pesquisar negócios, reunir informações comerciais úteis, filtrar oportunidades e realizar envios automáticos aos contatos elegíveis para o canal escolhido. Também deverá aproveitar planilhas de clientes antigos e atuais que o responsável pela Mais Mulher já possui.

## O que o usuário quer

- Informar ao sistema o público, a região, os produtos e as condições de uma campanha.
- Buscar possíveis clientes automaticamente.
- Reunir o máximo de informações comerciais úteis e verificáveis sobre cada negócio.
- Cruzar informações de fontes diferentes e completar cadastros.
- Filtrar os resultados conforme as regras da Mais Mulher.
- Preparar e enviar mensagens automaticamente, sem depender da aprovação individual de cada contato quando todas as condições estiverem atendidas.
- Acompanhar respostas e resultados comerciais.

Exemplo de orientação, apenas ilustrativo:

> Busque salões de Alagoas que divulguem serviços de coloração e mechas, complete os dados comerciais e selecione oportunidades para apresentar nossa linha de tratamento.

## Informações desejadas por cliente

Os campos serão preenchidos conforme disponibilidade, necessidade comercial e permissão de acesso e uso da fonte.

| Grupo | Exemplos de informações |
| --- | --- |
| Identificação | Nome comercial, razão social, CNPJ, situação cadastral e data de abertura. |
| Localização | Cidade, bairro, endereço comercial e unidades. |
| Contatos comerciais | Telefone, WhatsApp divulgado pelo negócio, e-mail, site, Instagram e outras redes comerciais. |
| Perfil profissional | Serviços oferecidos, especialidades e marcas ou produtos que o negócio divulga usar ou vender. |
| Atividade comercial | Ofertas publicadas, serviços em destaque e sinais recentes de funcionamento. |
| Responsável comercial | Nome e função, quando divulgados para contato profissional. |
| Origem e qualidade | Fonte, link, data da consulta, informações ausentes e divergências. |
| Relacionamento com a Mais Mulher | Compras registradas, interesses declarados, contatos realizados, autorização para campanhas e pedidos de interrupção. |

As informações de relacionamento virão das planilhas, dos atendimentos ou de integrações autorizadas. Não serão presumidas a partir de uma busca na internet.

## Como funcionaria

1. **Configuração da campanha:** definir região, perfil desejado, produtos, preços, condições, canal e regras de envio.
2. **Importação da carteira existente:** ler as planilhas em uma cópia de trabalho, preservando os arquivos originais.
3. **Descoberta:** consultar bases empresariais, APIs e fontes comerciais cujo acesso e uso sejam permitidos.
4. **Enriquecimento:** buscar informações complementares sobre cada negócio, registrando as fontes.
5. **Conferência:** cruzar nome, cidade, endereço e contatos antes de associar dados de fontes diferentes.
6. **Deduplicação e seleção:** identificar registros repetidos e aplicar os critérios da campanha.
7. **Preparação da mensagem:** usar a oferta cadastrada e fatos encontrados para montar a abordagem.
8. **Verificação antes do envio:** conferir autorização, regras do canal, recusas anteriores e histórico da campanha.
9. **Envio e acompanhamento:** registrar tentativas, identificadores do provedor, entrega, falhas e respostas; acompanhar vendas quando informadas ou integradas.

Se houver dúvida sobre a identidade do negócio ou sobre as condições de envio, o registro deverá ficar pendente de conferência.

## Uso das planilhas existentes

O responsável informou que possui planilhas de clientes antigos e atuais. Os arquivos e suas colunas ainda não foram analisados.

| Grupo | Uso planejado |
| --- | --- |
| Clientes atuais | Relacionamento e oportunidades de recompra, conforme o histórico disponível. |
| Clientes antigos | Atualização cadastral e campanhas de retorno, respeitando as condições de contato. |
| Novos possíveis clientes | Pesquisa, enriquecimento e seleção para abordagem. |

A importação deverá padronizar dados, sinalizar duplicidades e evitar que um cliente conhecido seja abordado como se fosse novo. Informações divergentes não deverão substituir automaticamente dados existentes.

## Recomendação técnica inicial

| Componente | Tecnologia sugerida | Responsabilidade |
| --- | --- | --- |
| Lógica do robô | Python | Consultar fontes, tratar dados, cruzar cadastros e aplicar filtros. |
| Sistema e painel interno | Django + Django Admin | Gerenciar contatos, regras, campanhas e histórico. |
| Banco de dados | MySQL | Armazenar cadastros, origens, permissões e resultados. |
| Execução periódica | Comandos Django com agendamento no servidor | Executar pesquisas e processar pequenos lotes. |
| Mensagens por WhatsApp | WhatsApp Cloud API oficial, caso esse canal seja confirmado | Enviar mensagens e receber eventos de entrega e respostas. |
| Interpretação e redação | IA de linguagem, opcional | Interpretar orientações, resumir informações e sugerir abordagens. |

A escolha aproveita a familiaridade do responsável com Python e Django. O [Django Admin](https://docs.djangoproject.com/en/5.2/ref/contrib/admin/) atende ao primeiro painel interno, e os [comandos de gerenciamento](https://docs.djangoproject.com/en/5.2/howto/custom-management-commands/) podem ser executados por agendamento.

O **n8n** foi discutido como alternativa para um fluxo visual com menos código e possui [integração com WhatsApp Business Cloud](https://docs.n8n.io/integrations/builtin/app-nodes/n8n-nodes-base.whatsapp/). Ele também depende das fontes de dados, das credenciais e das permissões necessárias. Não foi escolhido como requisito.

React, Celery e Redis não foram definidos como necessários para a primeira versão. Volume e duração das tarefas orientarão essa decisão.

## Fontes de pesquisa e qualidade dos dados

- Avaliar dados abertos de CNPJ, fornecedores licenciados e sites comerciais com acesso e reutilização permitidos.
- Definir como complementar telefone e Instagram; não existe garantia de encontrar todos os campos para todos os negócios.
- Registrar o que a fonte informa e manter divergências visíveis.
- Não associar CNPJ, telefone e perfil social apenas pela semelhança do nome.
- Manter dados encontrados separados das inferências da IA.
- Não presumir faturamento, volume de compras, necessidade ou interesse do cliente.
- Tratar a seleção comercial como uma etapa diferente da verificação profissional exigida pela Mais Mulher para comprar.

O Google Places foi considerado uma possível consulta complementar, mas suas [restrições de armazenamento e reutilização](https://developers.google.com/maps/documentation/places/web-service/policies) precisam ser avaliadas antes de utilizá-lo nesse fluxo.

## Número dedicado e mensagens

O responsável está considerando comprar um número dedicado à Mais Mulher. Nenhuma compra ou configuração foi realizada nesta conversa.

Para desenvolver, é possível começar pelos [recursos e número de teste da Meta](https://developers.facebook.com/documentation/business-messaging/whatsapp/about-the-platform). Para uma linha própria, será necessário manter seu controle e atender aos requisitos de cadastro e verificação da integração escolhida.

Na operação, o robô rodaria em um servidor e utilizaria o número comercial pela API. A integração oficial está documentada na [WhatsApp Business Platform](https://developers.facebook.com/documentation/business-messaging/whatsapp/overview/).

Um telefone publicado, uma compra anterior ou a aquisição de um número novo não substituem a autorização exigida para campanhas. A [política do WhatsApp](https://business.whatsapp.com/policy) exige permissão dos destinatários, respeito aos pedidos de interrupção e, na plataforma, modelos de mensagem aprovados quando aplicável.

O sistema deverá registrar a origem e o escopo da autorização, bloquear novos envios após recusa e controlar duplicidades por contato e campanha. Falhas sem confirmação não deverão provocar reenvios automáticos sem conferência do estado disponível no provedor.

Dados pessoais, inclusive os publicamente acessíveis, continuam sujeitos às regras de proteção de dados. A coleta deverá ter finalidade e necessidade justificadas, acesso restrito e um prazo de retenção definido. Referência: [perguntas frequentes da ANPD](https://www.gov.br/anpd/pt-br/acesso-a-informacao/perguntas-frequentes).

## Primeiro piloto sugerido

Validar uma campanha pequena, com uma oferta definida, parte da carteira existente e uma amostra de novos negócios. Conferir a qualidade dos cadastros e testar o envio em ambiente de teste antes de ativar uma campanha real.

Medir contatos válidos, duplicidades, cobertura dos campos, respostas e vendas efetivamente registradas. O tamanho do piloto ainda será definido.

## Decisões pendentes

- Quais produtos e ofertas serão priorizados.
- Quais colunas e históricos existem nas planilhas.
- Quais fontes permitem a pesquisa, o armazenamento e o uso comercial pretendidos.
- Quais critérios selecionarão ou excluirão cada oportunidade.
- Qual será o canal definitivo e como será obtida e registrada a autorização para mensagens.
- Como acompanhar respostas e quando encaminhá-las ao atendimento humano.
- Volume, frequência, horários e condições de pausa das campanhas.
- Orçamento para dados, mensagens, hospedagem e eventual IA.
- Necessidade de integração com a loja para confirmar estoque, preços e pedidos.

**As seções de planejamento registram a proposta discutida. Somente os recursos descritos na implementação inicial estão codificados; fornecedores, cobertura dos dados e operação real continuam sujeitos às validações indicadas.**
