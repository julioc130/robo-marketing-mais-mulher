# Robô de Prospecção e Marketing — Mais Mulher

CRM interno para organizar a carteira da Mais Mulher Cosméticos, revisar contatos e preparar campanhas para salões e profissionais da beleza de **todo o estado de Alagoas**.

Canais comerciais: [loja Mais Mulher](https://www.maismulhercosmeticos.com.br/) e [Instagram](https://www.instagram.com/maismulhercosmeticos_br/).

**Atualizado em 28/11/2026.** O projeto está em desenvolvimento. A próxima entrega escolhida é enviar campanhas para contatos autorizados em lotes, sem confirmar cada destinatário individualmente. O botão de início de lote e o agendamento ainda não estão implementados.

## Estado atual

| Recurso | O que existe e seus limites |
| --- | --- |
| CRM | Clientes, evidências, permissões de contato, campanhas e histórico de envios. Painel autenticado e permissões no servidor. |
| Importação CSV/XLSX | Prévia, confirmação vinculada ao arquivo e ao usuário, normalização, identificação de duplicidades e preservação de divergências. |
| Respostas do Google Forms | Mapeamento de estúdio, cidade, UF, WhatsApp e CNPJ; pendências por linha e exclusão de duplicidades na confirmação. Nome pessoal, e-mail e Instagram não são importados nesse modo. |
| Estúdio de campanhas | Filtros por região, relacionamento e serviços; mensagem personalizada, motivos de exclusão e preparação da fila. **Preparar não envia.** |
| API oficial do WhatsApp | Cliente de envio, confirmação individual no painel e comando para executar lotes. Depende da configuração Meta; envio de campanhas desligado por padrão. |
| Webhook | Verificação de assinatura e remetente, estados de envio/entrega/leitura e pedidos de interrupção. Homologação real ainda pendente. |
| Teste pelo WhatsApp Web | Envio individual pelo Chrome, com texto e PDF ou imagem, prévia e indicação do resultado. **Pode enviar de verdade**, mesmo com o envio de campanhas desativado. |
| Extensão do Chrome | Ajuda a cadastrar manualmente um negócio a partir de sua página. Não pesquisa nem coleta contatos automaticamente. |
| Links comerciais | Loja e Instagram da Mais Mulher presentes nas mensagens e no painel. Não há integração de estoque, pedidos ou métricas. |

A aplicação usa Python 3.12, Django 5.2, MySQL e templates Django. A demonstração local utiliza SQLite temporário com dados fictícios; os testes da aplicação foram executados em MySQL.

## Correções concluídas nesta versão

1. **Falha ao fechar o Chrome:** o encerramento do navegador não substitui um resultado de envio já obtido. Resultados parciais ou incertos continuam exigindo conferência antes de repetir.
2. **Repetição de um `SAIR` antigo:** pedidos com identificador válido do provedor são registrados uma única vez. A repetição não revoga uma autorização posterior; um novo pedido continua bloqueando o contato.
3. **Troca de telefone:** ao gravar um telefone diferente, o vínculo anterior de WhatsApp é apagado. Bloqueios e conferência profissional do negócio são preservados; a autorização do número antigo não é transferida ao novo.
4. **Formulário inicial:** a tela de envio Web abre sem erros de campos obrigatórios. Uma submissão vazia continua sendo recusada.
5. **Contador de salões:** o catálogo JavaScript do Django carrega antes do script de ações, permitindo atualizar o total selecionado.

Foram acrescentados testes de regressão, incluindo repetição simultânea de pedidos de saída, reversão após falha e recuperação de resolução pendente. A correção da troca de telefone não cobre o caso concorrente de edição descrito na pendência 1 abaixo.

## Validação realizada

Em **28/11/2026**, a suíte com **107 testes passou em MySQL 9.7.1 isolado**, com dados sintéticos e chamadas de envio simuladas. Também passaram a verificação do Django, `makemigrations --check --dry-run`, `pip check` e `git diff --check`.

Na conferência do painel com Chrome, o contador acompanhou 0, 1, 8 e 7 de 8 registros e voltou a zero. O formulário inicial abriu sem erros obrigatórios e não houve erro de JavaScript nessa conferência.

A migração `0004_processed_opt_out` foi aplicada, revertida com a tabela ainda vazia e reaplicada no banco descartável, preservando um cadastro e uma autorização sintéticos. Não foi aplicada ao banco de trabalho durante essas validações.

Essas verificações não comprovam entrega real pelo WhatsApp, homologação da Meta ou operação em produção. As reproduções da auditoria abaixo foram feitas separadamente da suíte; suas correções ainda não estão implementadas.

## Pendências conhecidas da auditoria

| Nº | Pendência | Próxima correção ou decisão |
| --- | --- | --- |
| 1 | Uma edição carregada antes de um evento do webhook pode apagar o vínculo de WhatsApp recém-registrado ao salvar outro campo. | Preservar o identificador atual do banco quando o telefone não mudou; testar a edição intercalada com o webhook. |
| 2 | Telefone sem DDD, como `99999-0001`, pode virar `+999990001` e aparecer como formato válido na importação. | Exigir DDD nos formatos brasileiros sem `+`; aceitar internacionais somente quando informados explicitamente. |
| 3 | O teste de envio Web não consulta autorizações ou recusas do CRM e não grava um envio na fila. | Restringir esse fluxo a testes internos ou integrar os controles do CRM antes de utilizá-lo com clientes. |
| 4 | Campanhas diferentes podem enviar para o mesmo número em sequência. | Definir e implementar intervalo entre campanhas e limites por destinatário. A proteção atual é por campanha e destino. |
| 5 | A extensão remove parâmetros funcionais da fonte, como `id` e `cid`, e pode salvar um link que já não identifica o negócio. | Remover somente parâmetros de rastreamento conhecidos, preservando os identificadores da página. |
| 6 | Um POST de corpo vazio no Estúdio pode preparar a primeira campanha sem seleção. Não envia mensagens. | Exigir seleção válida no POST; usar a primeira campanha como sugestão somente no GET. |
| 7 | O cache do teste Web pode esquecer uma solicitação ainda válida e permitir sua repetição após muitas entradas. | Manter o registro da solicitação consumida até vencer. Limite de volume; não bloqueia o piloto pequeno considerado. |
| 8 | Os testes Web substituem o fluxo interno de envio por simulação. | Cobrir texto, legenda, anexo, confirmação e falha após envio parcial; depois validar com um número da equipe. |

Os itens 1 e 2 têm prioridade para a próxima rodada de correções. As demais pendências devem ser consideradas conforme o fluxo escolhido para o piloto. Nenhum número de lote sugerido neste documento representa um limite garantido pelo WhatsApp.

## Próximas implementações

### 1. Fechar as pendências do fluxo escolhido

Corrigir a preservação concorrente da identidade e a validação de telefone, aplicar a migração no ambiente de trabalho com backup e validar os controles de autorização, recusa e repetição.

### 2. Homologar a API da Meta

Configurar aplicativo, conta, número de teste, credenciais e webhook HTTPS. Usar cadastro sintético e número da equipe para conferir envio, retorno de entrega, atualização do painel e efeito de responder `SAIR`. Nenhum token ou senha deve ser registrado no repositório.

### 3. Iniciar uma campanha em lote pelo painel

Reaproveitar a fila e o comando existentes. A proposta, **ainda não implementada**, é:

1. Conferir campanha, público autorizado e quantidade máxima uma vez.
2. Clicar em **Iniciar lote** e processar os envios em segundo plano.
3. Registrar execução, responsável, contadores e andamento no painel.
4. Impedir início duplicado e dois lotes simultâneos pelo mesmo remetente.
5. Disponibilizar **Pausar**, verificando a pausa antes de cada próximo destinatário.
6. Interromper para revisão quando houver falha de autenticação ou resultado incerto; não reenviar automaticamente.

O comando atual já envia registros preparados em sequência, mas ainda não oferece toda essa operação pelo painel. Ele também não interrompe o lote em todos os cenários de falha previstos acima.

### 4. Executar um piloto acompanhado e depois agendar

Definir oferta, modelo aprovado, destinatários, tamanho do lote, horários, frequência e orçamento. Após o piloto, acrescentar data/janela de envio e um agendador que acione o mesmo executor, sem sobreposição de execuções.

Django, MySQL e comandos de gerenciamento são a base inicial. Celery e Redis não são requisitos definidos para essa primeira entrega. Para operar continuamente, será necessário um servidor configurado; a execução local depende de o computador e o processo permanecerem ativos.

### 5. Ampliar a prospecção e o acompanhamento comercial

Recursos planejados, ainda sujeitos à escolha da equipe e às integrações necessárias:

- Pesquisa automática de negócios de Alagoas em fontes com acesso e uso definidos.
- Enriquecimento de nome comercial, CNPJ, endereço, contatos, Instagram, serviços e fonte/data da consulta; divergências ficam para revisão.
- Complementação do modo Forms com campos comerciais que a equipe decidir manter.
- Integração Bagy para catálogo, preço, estoque e pedidos.
- Registro de respostas e resultados comerciais; oportunidades de recompra, retorno e orçamento.
- Integração de conteúdo ou métricas do Instagram, caso seja necessária.

A extensão atual é uma ajuda ao cadastro manual. Não há coleta automática na internet, integração Bagy, agendamento ativo ou atendimento automático a conversas. Informações ausentes, interesse e compras não devem ser presumidos.

## Demonstração local e teste individual

No macOS ou Linux, prepare uma instalação nova:

```bash
python3.12 -m venv .venv
./.venv/bin/python -m pip install --require-hashes -r requirements-demo.txt
./start
```

No Windows, com Git Bash:

```bash
py -3.12 -m venv .venv
./.venv/Scripts/python.exe -m pip install --require-hashes -r requirements-demo.txt
./start
```

Em uma instalação já preparada, execute somente `./start`. Também é possível usar `python3 start.py` ou `py start.py`. Para outra porta, execute `./start --port 8770`.

Abra [o painel local](http://127.0.0.1:8769/painel/) e entre com **usuário `demo` e senha `MaisMulher123`**. Essa conta pública é exclusiva da demonstração temporária; não é uma credencial de produção. Mantenha o terminal aberto e encerre com **Ctrl+C**. Os cadastros fictícios são recriados a cada execução.

Em **Testar WhatsApp**, use seu próprio número com DDD ou um número autorizado da equipe. Comece com texto curto, sem anexo. Ao clicar em **Enviar pelo WhatsApp**, o Chrome abre; se aparecer QR Code, vincule a conta remetente e aguarde. **O envio é tentado automaticamente após a vinculação.** Confira a conversa antes de repetir um resultado incerto.

O Chrome deve estar instalado. A conta fica vinculada no perfil separado `.local/whatsapp-chrome`, privado deste computador. É possível testar PDF, JPG, PNG ou WebP de até 32 MB após conferir o primeiro envio. A prévia local de PDF usa [PDF.js 6.5.438](https://github.com/mozilla/pdf.js/releases/tag/v6.5.438), com licenças incluídas nos arquivos de distribuição.

A demonstração mantém o envio de campanhas pela API desativado; isso não desativa o teste Web individual. O teste pela API com `hello_world` fica em **Configurar WhatsApp → Integração pela API da Meta**.

## Instalação de desenvolvimento com MySQL

Use Python 3.12 e MySQL compatível com Django 5.2. `mysqlclient` requer bibliotecas de desenvolvimento do MySQL e `pkg-config` no macOS. As instruções abaixo são para um ambiente novo; preserve um `.env` existente.

```bash
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install --require-hashes -r requirements.txt
cp -n .env.example .env
```

Crie um banco com `CHARACTER SET utf8mb4` e usuário exclusivo. Para os testes, conceda também acesso ao banco separado `test_mais_mulher`, se o principal se chamar `mais_mulher`. Configure as variáveis do `.env`, incluindo uma `DJANGO_SECRET_KEY` aleatória com ao menos 50 caracteres. A aplicação lê o ambiente do processo e não carrega `.env` automaticamente.

**Em um banco existente, faça backup e valide a restauração antes de aplicar migrações.** Confira o plano antes de executar a atualização:

```bash
set -a
. ./.env
set +a
python manage.py check --database default
python manage.py migrate --plan
# Após conferir o plano e o backup:
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver 127.0.0.1:8000
```

Acesse [o painel administrativo](http://127.0.0.1:8000/admin/). O operador cria sua conta; o login da demonstração não é criado nessa instalação. `DJANGO_DEBUG=1` é somente para desenvolvimento local. Produção exige configuração de servidor, HTTPS, hosts, cookies seguros e backups; não há implantação de produção validada nesta versão.

Se uma instância de desenvolvimento já tiver sido inicializada em `.local/mysql` neste Mac, é possível iniciá-la com:

```bash
/opt/homebrew/bin/mysqld --no-defaults \
  --datadir="$PWD/.local/mysql" \
  --socket="$PWD/.local/mysql.sock" \
  --pid-file="$PWD/.local/mysql.pid" \
  --log-error="$PWD/.local/mysql.log" \
  --skip-networking --mysqlx=OFF
```

Nesse caso, `MYSQL_HOST` deve conter o caminho absoluto do socket. Esse comando não inicializa um banco novo; não execute inicialização sobre um diretório com dados existentes.

### Atualização de instalações existentes

A migração **`0004_processed_opt_out`** cria a tabela que registra identificador e data dos pedidos de interrupção processados. Ela não modifica os cadastros ou autorizações existentes e não armazena o texto recebido.

Aplique-a antes de usar o webhook desta versão, após backup e revisão de `migrate --plan`. A proteção depende do histórico registrado a partir da atualização. Eventos antigos sem registro não podem ser reconhecidos como repetidos; eventos sem identificador válido continuam bloqueando por precaução, sem deduplicação.

Preserve esse histórico nos backups. Reverter ou apagar a tabela depois de processar eventos pode permitir a reaplicação de pedidos antigos; qualquer reversão precisa preservar os identificadores já consumidos. Vínculos de identidade já incorretos antes da correção de telefone precisam de revisão, pois não há histórico suficiente para reparo automático. Alterações de telefone devem passar por `Customer.save()`; operações em massa via `QuerySet.update()` ou `bulk_update()` ignoram essa proteção.

## Importar e revisar a carteira

No painel, abra **Clientes → Importar planilha**. Selecione CSV UTF-8 ou XLSX, gere a prévia e confira as pendências. Para confirmar, selecione novamente o mesmo arquivo e marque a confirmação. O token da prévia vale por 30 minutos, é vinculado ao usuário, ao arquivo e às opções; a confirmação confere novamente o banco.

No modo **Arquivo de respostas do Google Forms**, informe a UF somente quando conhecida, caso não exista coluna correspondente. A prévia mostra o formato do WhatsApp e as pendências por linha. Números e CNPJs repetidos no arquivo ficam fora da confirmação. CPF, data de nascimento e endereço residencial ficam fora desse fluxo. O campo misto CPF/CNPJ aproveita somente valores em formato de CNPJ.

No importador genérico, cabeçalhos incluem `nome`, `cidade`, `uf`, `telefone`, `cnpj`, `email`, `instagram`, `site`, `servicos`, `relacionamento`. Relacionamentos: `prospect`, `current`, `former` ou `novo`, `atual`, `antigo`. Há um exemplo exclusivamente sintético em [examples/clientes.csv](examples/clientes.csv).

Limites: **5 MB, 2.000 linhas e 30 colunas**. XLSX utiliza a primeira aba; fórmulas e macros são recusadas. Converta `.xls` para CSV UTF-8 ou XLSX. Identidade conferida, bloqueios, identificadores internos e permissões não são importados.

A correspondência usa CNPJ exato ou nome/cidade/UF acompanhados de telefone ou e-mail. Telefone compartilhado sozinho não identifica um negócio. Divergências ficam como evidências e não sobrescrevem o cadastro; a linha conflitante fica pendente. CNPJ tem validação de formato, não consulta à Receita, CNAE ou confirmação de situação cadastral. A pendência de DDD descrita na auditoria deve ser corrigida antes de confiar na classificação de formato.

Para registros sem CNPJ e sem contato, a reimportação depende dos mesmos dados e nome do arquivo de origem; renomear ou alterar o conteúdo pode criar outro cadastro.

Pela linha de comando, a simulação é o padrão:

```bash
python manage.py import_customers examples/clientes.csv
# Após conferir a simulação:
python manage.py import_customers examples/clientes.csv --apply
```

## Preparar e enviar campanhas pela API

1. Cadastre ou importe clientes e confira sua identidade profissional e contatos.
2. Registre em **Permissões de contato** o destino, origem e escopo da autorização. Telefone publicado, importação e compra anterior não concedem autorização automaticamente.
3. Crie a campanha com filtros e modelo aprovado. Variáveis de texto: `{nome}`, `{cidade}`, `{loja}`, `{instagram}`.
4. No **Estúdio de campanhas**, clique em **Rodar robô** para simular o público e preparar a fila.
5. Confira as exclusões e os registros preparados antes de liberar envio.

O comando abaixo somente informa quantidades, sem enviar:

```bash
python manage.py send_campaign 1
```

Pela linha de comando, o envio efetivo exige simultaneamente `WHATSAPP_ENABLE_SEND=1`, credenciais próprias, campanha ativa, modelo aprovado conferido pela equipe, destinatários elegíveis e a opção `--execute`. O comando aceita `--limit`, padrão 20, e executa os registros preparados sem confirmar cada destinatário. Isso não significa agendamento automático ou liberação operacional da conta. O envio individual pelo painel usa sua própria confirmação, com as mesmas verificações de elegibilidade, sem essa opção de linha de comando.

A versão envia modelos de texto com parâmetros do corpo. Modelos de mídia, cabeçalho dinâmico ou botões não estão implementados na API do projeto. O texto de simulação deve corresponder ao modelo aprovado; sua aprovação é conferida pela equipe, não consultada automaticamente.

O endpoint `/webhooks/whatsapp/` exige `WHATSAPP_VERIFY_TOKEN` na verificação GET; no POST, valida HMAC-SHA256 com `WHATSAPP_APP_SECRET` e o identificador de número configurado. Trata confirmações e `SAIR`, `PARAR`, `CANCELAR`, `STOP` em texto ou botão. Outros pedidos de interrupção precisam ser registrados pela equipe em **Não contatar** e na permissão correspondente.

Identificadores de WhatsApp são associados a telefones somente por eventos assinados. Pedidos por identidade ainda não associada pausam todos os novos envios até resolução confiável e não expiram automaticamente. Resultados incertos não são reenviados automaticamente. Não há resposta automática, leitura de áudio ou histórico do texto recebido.

Antes do primeiro piloto, valide a conta, o modelo, as cobranças e o webhook com um número da equipe. Referências: [configuração da Cloud API](https://developers.facebook.com/documentation/business-messaging/whatsapp/get-started/), [política do WhatsApp](https://business.whatsapp.com/policy) e [plano de trabalho da equipe](docs/automacao.md).

## Verificações e colaboração

Com um MySQL de testes separado e as variáveis de desenvolvimento carregadas:

```bash
python manage.py check --database default
python manage.py makemigrations --check --dry-run
python manage.py test crm --noinput --keepdb
python -m pip check
```

Os quatro testes do encerramento do navegador também podem ser executados sem banco:

```bash
python -m unittest crm.tests.test_whatsapp_web -v
```

Cada desenvolvedor trabalha em uma branch e abre um pull request para revisão do outro. Combine alterações nos modelos compartilhados de cliente, autorização e envio. O primeiro teste conjunto deve usar cadastro sintético, autorização de teste e número da equipe.

Versione código, migrações, testes e documentação. `.env`, `.venv`, `.local`, banco, perfil do Chrome, tokens, planilhas e PDFs de clientes ficam fora do Git. As fontes de prospecção, regras comerciais, orçamento e retenção de dados precisam ser definidos antes da operação real.
