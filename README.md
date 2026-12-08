# Mais Mulher Cosméticos

O robô de marketing da Mais Mulher reúne a base de salões, a preparação de campanhas, os testes de WhatsApp e o histórico de envios em um painel Django. O público comercial é formado por cabeleireiros e outros profissionais da beleza.

## Resumo do que fizemos

| Área | Entrega |
| --- | --- |
| Prospecção | Levantamentos regionais em planilhas e extensão do Chrome para pré-preencher cadastros a partir do Google Maps ou do site do salão. A pesquisa e a verificação de CNPJ em massa ainda dependem de operação externa ao painel. |
| Base de salões | Cadastro com localização e dados de contato, evidências, revisão profissional e opção **Não contatar**. Importação CSV/XLSX e Google Forms com prévia e confirmação antes de gravar. |
| Painel | Estúdio de campanhas, base, importação, fila e telas de configuração e teste do WhatsApp. Inclui a prévia de mensagens, imagens, PDF e vídeo MP4. |
| WhatsApp local | Configuração da Evolution, pareamento, consulta de sessão, saída da conta e fila individual para o destinatário escolhido pelo operador. O fluxo pelo Chrome fica como alternativa local de teste. |
| Controle de envios | Histórico persistente, bloqueio de duplicidade, processamento individual em sequência e pausa por falha ou resultado incerto. A pausa das campanhas é independente da liberação do envio individual. |
| Campanhas | Segmentação da base por critérios comerciais e geográficos, prévia, fila, início e pausa. Há integração Meta com modelos, cabeçalho de vídeo e webhook. A operação real ainda precisa de homologação. |
| Tráfego pago | Skill para revisar anúncios da Mais Mulher, sugerir melhorias de público e criativo e avaliar conversas qualificadas de profissionais da beleza. A leitura automática depende de acesso à conta de anúncios correta. |
| Hospedagem | Serviço web Docker e PostgreSQL privado no Render Free. Painel público com login e WhatsApp em simulação. [Configuração de produção](README_PRODUCAO.md). |

## Como o robô é usado

1. **Importar contatos** para revisar a planilha, corrigir pendências e gravar os cadastros.
2. **Base de salões** para conferir a identidade profissional e registrar a autorização de contato. A importação por si só não autoriza o envio.
3. **Estúdio de campanhas → Rodar robô** para selecionar o público elegível e preparar a fila.
4. **Fila de mensagens** para acompanhar o estado das entregas. Em **Testar WhatsApp**, o operador escolhe o destinatário, edita o texto e confere o anexo na prévia.

[Abrir painel no Render](https://robo-marketing-mais-mulher.onrender.com/painel/) · [Instalar extensão](chrome-extension/README.md) · [Consultar agente de tráfego](.agents/skills/mais-mulher-meta-ads/SKILL.md)

## Validação local antes da publicação

O CRM foi atualizado e validado localmente em 05/12/2026. **Nenhum deploy no Render ou envio a clientes foi realizado nesta etapa.** Roteiro: [docs/render.md](docs/render.md). Resultados: [validação local](docs/validacao-local-2026-12-05.md).

As migrações `0005_dispatch_safety` e `0006_campaign_video_queue` foram aplicadas após autorização e backup restaurado/conferido. Pausa persistente ativa, um envio por vez, intervalo mínimo de 60 segundos e histórico contra repetição. As 37 tentativas anteriores estão no CRM; duas continuam incertas. Reconectar não retoma campanhas. A migração `0007_dispatch_manual_enabled` separa a liberação individual da pausa automática. O intervalo não garante ausência de restrições.

O painel tem início/pausa da fila e processador dedicado, que não foi iniciado contra clientes reais. Campanhas oficiais suportam texto e cabeçalho de vídeo por ID de mídia válido da Meta. Conta, credenciais, modelo aprovado e webhook público ainda dependem de configuração/homologação.

Django atualizado para **5.2.20**. **188 testes passaram** em base separada, com chamadas externas bloqueadas. Docker e HTTPS foram validados localmente com dados sintéticos. O painel local em `http://127.0.0.1:8769/painel/` permite envio individual pela Evolution após liberação explícita; a fila automática continua pausada e a API Meta desativada. Os resultados antigos registrados abaixo pertencem a versões anteriores.

## Pendências operacionais

| Prioridade | Pendência | Próxima entrega |
| --- | --- | --- |
| Alta operacional | Duas tentativas antigas com resultado incerto | Conferir as conversas e registrar evidência pelo comando de revisão, sem reenviar automaticamente. |
| Alta antes de automatizar | Escolher e homologar o transporte da campanha | A fila implementada usa a Meta. Configurar credenciais, modelo aprovado com vídeo e webhook HTTPS, e homologar com número da equipe. |
| Alternativa ainda não implementada | Campanha automática pela Evolution | Adaptar o processador para a Evolution; manter autorização, histórico, bloqueio de duplicação, uma tentativa por vez, intervalo mínimo de 60 segundos e pausa por falha. Testar sem rede e depois com número da equipe, antes de autorizar clientes. Reconectar a Evolution ou remover uma pausa não implementa esse fluxo. |
| Média | Envio para grupos | O formulário aceita ID de grupo, mas o controle persistente normaliza o destino como telefone e rejeita o ID. Corrigir e testar a validação específica, ou retirar a opção até estar disponível. O envio individual para telefone tem fluxo separado. |
| Alta | Acesso e dados no Render | Completar e verificar o primeiro login. O PostgreSQL está disponível e começou vazio. Planejar a importação dos dados necessários e a continuidade antes de expirar o banco Free. |
| Antes de operar fila hospedada | Processador contínuo | Configurar serviço separado para a fila e validar pausa, reinício e falhas; o blueprint atual cria somente o serviço web. |
| Média | Revisão com João | Revisar o ambiente publicado e alinhar o piloto com um destinatário de teste autorizado antes de habilitar envios. |
| Evolução futura | Pesquisa e atendimento automáticos | Definir fonte de dados e orçamento para busca de salões; busca automática, integração Bagy e atendimento com IA não estão implementados. |

A fila automática está pausada por decisão operacional. O formulário individual local está liberado separadamente. Uma tentativa falha ou incerta revoga novamente essa liberação. Aceitação pelo provedor não comprova entrega no celular. O intervalo de um minuto não garante ausência de restrições.

### Reproduzir o modo individual local

Com banco e credenciais locais já configurados, aplicar as migrações somente após backup e validação. No processo local usar `DJANGO_DEBUG=1`, `DJANGO_PRODUCTION=0`, `WHATSAPP_SIMULATION_ONLY=0`, `EVOLUTION_TEST_ENABLED=1` e manter `WHATSAPP_ENABLE_SEND=0` (campanhas Meta desativadas). Iniciar o Django em localhost e entrar com usuário autorizado. Após revisão explícita da operação, `python manage.py dispatch_control manual-resume --confirm-review` libera somente o formulário individual. `python manage.py dispatch_control pause` bloqueia os dois modos. Não usar a conta demo em publicação.

## Começar pelo painel local

O painel local usa Git, Python 3.12 e um navegador. Use Docker Desktop ou Docker Engine com Compose para a Evolution local. O fluxo alternativo de teste pelo navegador usa Google Chrome.

No Windows, abra a pasta do projeto no VS Code e execute estes comandos no Git Bash.

```bash
py -3.12 -m venv .venv
./.venv/Scripts/python.exe -m pip install --require-hashes -r requirements-demo.txt
./start --port 8770 --base-local
```

No macOS ou Linux, execute estes comandos.

```bash
python3.12 -m venv .venv
./.venv/bin/python -m pip install --require-hashes -r requirements-demo.txt
./start --port 8770 --base-local
```

Em uma base local nova, entre com o usuário **demo** e a senha **MaisMulher123**. Essa conta é criada para uso em localhost. Use **Ctrl+C** no terminal para encerrar o processo. [Abrir o Estúdio de campanhas](http://127.0.0.1:8770/painel/).

| Modo | Como iniciar | Dados |
| --- | --- | --- |
| Base local | `./start --port 8770 --base-local` | Mantém os cadastros em `.local/painel.sqlite3`. Use a mesma opção ao reiniciar. |
| Demonstração temporária | `./start` | Abre na porta `8769` e recria os salões e campanhas fictícios em cada execução. |
| Desenvolvimento com MySQL | `python manage.py runserver 127.0.0.1:8000` | Usa o banco configurado no ambiente, após as migrações. |

O arquivo `start` também pode ser chamado por `py start.py --port 8770 --base-local` no Windows ou `python3 start.py --port 8770 --base-local` no macOS e Linux. Ao reiniciar, entre novamente caso o painel peça login.

Para explorar todas as telas com os dados reais do CRM sem enviar mensagens, use um acesso administrativo e defina `WHATSAPP_SIMULATION_ONLY=1` no processo do painel. A interface mostra o modo de simulação e o botão **Simular envio**. Essa configuração bloqueia os transportes da Evolution, Chrome e Meta, inclusive o lote, mesmo que `WHATSAPP_ENABLE_SEND` esteja ativado. O painel continua permitindo cadastro, importação e preparação da fila conforme as permissões do usuário. A configuração da Evolution pode ser consultada nesse modo local sem habilitar o disparo. Nenhuma mensagem nem ID de provedor é produzido pela simulação.

## O que está implementado

| Área | Recurso disponível |
| --- | --- |
| CRM | Cadastros de salões, evidências, permissões de contato, campanhas e histórico com acesso autenticado. |
| Estúdio de campanhas | Seleção de campanha, filtros de cidade, UF, serviços e relacionamento, prévia personalizada, motivos de exclusão e preparação da fila com **Rodar robô**. |
| Base de salões | Busca por nome, cidade ou CNPJ, filtros, ações de seleção, revisão de identidade profissional e controle **Não contatar**. |
| Importação | CSV e XLSX com prévia, confirmação vinculada ao arquivo e ao usuário, normalização e proteção contra sobrescrita em caso de divergência. Modo separado para respostas do Google Forms. |
| Fila de mensagens | Pesquisa por campanha ou salão, filtro por situação, histórico e envio individual do registro preparado pela Meta após confirmação. |
| Evolution local | Geração de QR Code, consulta de sessão e remetente, saída da conta e testes de envio para número ou grupo. Aceita texto, PDF, imagem e vídeo MP4 no teste individual. |
| WhatsApp Web | Fluxo alternativo de teste pelo Chrome, com prévia de texto e anexo. Usa perfil próprio no ambiente local. |
| API oficial da Meta | Teste com o modelo `hello_world`, envio de campanha com modelos de texto, comando de lote e webhook assinado para estados de entrega e pedidos de saída. |
| Extensão do Chrome | Pré-preenchimento do cadastro a partir do site do salão ou da página do negócio no Google Maps. [Instalação da extensão](chrome-extension/README.md). |
| Interface | Navegação superior, paleta vinho e creme, fontes servidas pelo próprio painel, seletor de arquivo em português, filtros recolhíveis e área dedicada ao QR Code. |

Os endereços a seguir usam a porta `8770`.

- [Estúdio de campanhas](http://127.0.0.1:8770/painel/)
- [Base de salões](http://127.0.0.1:8770/admin/crm/customer/)
- [Importar contatos](http://127.0.0.1:8770/admin/crm/customer/importar/)
- [Fila de mensagens](http://127.0.0.1:8770/admin/crm/delivery/)
- [Configurar WhatsApp](http://127.0.0.1:8770/painel/whatsapp/)
- [Vincular WhatsApp local](http://127.0.0.1:8770/painel/whatsapp/parear/)
- [Testar envio](http://127.0.0.1:8770/painel/whatsapp/teste/)

A página `/admin/` é a administração do Django. Use `/painel/` como entrada para o Estúdio e as telas operacionais redesenhadas. As fontes DM Sans e DM Serif Display têm licenças incluídas em `crm/static/crm/fonts/`. A prévia de documentos usa PDF.js, com licenças em `crm/static/crm/vendor/pdfjs/`.

## Configurar o WhatsApp com a Evolution local

O arquivo `compose.evolution.yml` inicia Evolution API v2.3.8, PostgreSQL e Redis. A API é publicada apenas em `127.0.0.1:18080`. O banco e o cache ficam na rede dos contêineres. O volume da Evolution conserva a sessão entre reinícios.

1. Faça uma cópia de `.env.example` como `.env` se o arquivo ainda não existir.
2. Preencha as variáveis abaixo. Gere dois valores independentes com `python -c "import secrets; print(secrets.token_hex(32))"`, um para a chave e outro para a senha do banco. No Windows, use `py -3.12` no lugar de `python` se estiver usando o lançador do Python.
3. Com o Docker ativo, execute os comandos abaixo na pasta do projeto.

```bash
docker compose -f compose.evolution.yml up -d --wait
./start --port 8770 --base-local
```

| Variável | Valor |
| --- | --- |
| `EVOLUTION_TEST_ENABLED` | `1` para usar a Evolution em **Testar WhatsApp**. |
| `EVOLUTION_MANUAL_QUEUE_ENABLED` | `1` troca o envio individual imediato por uma fila persistente para números. O processador é iniciado separadamente. |
| `WHATSAPP_DISPATCH_INTERVAL_SECONDS` | Intervalo entre envios em segundos, com mínimo de 60. Com `60`, o teto teórico é de 60 tentativas por hora. Com `120`, são até 30. O tempo da resposta, as pausas e as validações podem reduzir o total. |
| `EVOLUTION_ALLOW_FAILED_MANUAL_RETRY` | `1` para permitir uma nova tentativa individual com o mesmo conteúdo após falha registrada sem ID do provedor. Exige liberação individual e respeita o intervalo de 60 segundos. |
| `EVOLUTION_API_URL` | `http://127.0.0.1:18080`. |
| `EVOLUTION_API_KEY` | Chave privada gerada para a Evolution local. |
| `EVOLUTION_DB_PASSWORD` | Senha privada do PostgreSQL local, em hexadecimal. |
| `EVOLUTION_INSTANCE` | Identificador da instância, por exemplo `mais_mulher_local`. |
| `WHATSAPP_SENDER_NUMBER` | Número remetente em formato internacional com `+`, país e DDD. |
| `EVOLUTION_TEST_NUMBERS` | Lista opcional de números da equipe em formato internacional, separados por vírgulas. Quando a lista está preenchida, o teste fica restrito a esses números e o modo de grupos fica indisponível. |

O `start.py` lê as variáveis de integração do `.env`. Variáveis já definidas no ambiente do processo têm precedência. O Docker usa o mesmo arquivo para as credenciais da Evolution e do PostgreSQL.

### Fila individual da Evolution

Com `EVOLUTION_MANUAL_QUEUE_ENABLED=1`, abra **Testar WhatsApp** e clique em **Adicionar à fila**. O painel aceita itens durante o intervalo ou enquanto o WhatsApp estiver desconectado. A lista mostra o estado, o último resultado e permite cancelar pendências.

O comando `py start.py --base-local --evolution-worker` inicia o processador local no Windows e pode realizar envios reais quando o envio individual estiver liberado. Execute em outro terminal enquanto o painel estiver aberto. A fila respeita `WHATSAPP_DISPATCH_INTERVAL_SECONDS`, a revisão operacional e as validações do envio individual. Use um número autorizado da equipe no teste. A fila de campanhas Meta é operada separadamente.

### Vincular, testar e sair da conta

Configure `WHATSAPP_SENDER_NUMBER` no `.env` privado em formato internacional, com `+`, país e DDD. A tela do QR Code mostra qual número deve ser vinculado. Sem remetente válido, o painel não solicita o QR à Evolution nem apresenta a sessão como conectada. Use o WhatsApp já ativo desse número no celular para escanear o código; informar o telefone não autentica a conta.

1. Em **Configurar WhatsApp**, clique em **Conectar conta de envio**.
2. Em **Vincular WhatsApp local**, escolha **Gerar código de pareamento** ou **Gerar QR Code**. Para o código, no celular use **Aparelhos conectados → Conectar aparelho → Conectar com número de telefone** e digite o código temporário exibido. A instância é criada quando necessário. Trocar QR por código não aumenta limites nem corrige, por si só, quedas de sessão. Se já houver um pareamento em andamento, aguarde expirar antes de trocar de método.
3. No celular remetente, abra **WhatsApp → Aparelhos conectados → Conectar um aparelho** e escaneie o código. Volte a **Configurar WhatsApp** e clique em **Atualizar status**.
4. Abra **Testar envio**, informe um número autorizado e confira a prévia antes de clicar em **Enviar pelo WhatsApp**. Você pode editar a mensagem e anexar PDF, JPG, PNG, WebP ou vídeo MP4 de até 32 MB pela Evolution. O MP4 tem prévia com controles no painel; confira áudio e reprodução em um número da equipe antes de usar com clientes. O envio pelo Chrome continua limitado a PDF e imagens. Se o campo da mensagem ficar vazio, o painel envia o texto padrão de teste.
5. Para encerrar o vínculo local, abra **Configurar WhatsApp → Sair da conta → Confirmar saída**. Para voltar a enviar, gere um novo QR Code.

A tela de conta consulta o estado ao vivo da Evolution e confere o proprietário da instância, incluindo a representação legada de celulares brasileiros sem o nono dígito. **Aceito pela Evolution** significa que a API retornou um identificador da mensagem. Confira a entrega na conversa. Se a resposta for incerta, revise a conversa antes de repetir.

O teste do painel pode enviar mensagens reais mesmo quando o envio de campanhas está desativado. Use números de teste autorizados. O fluxo de teste fica fora da fila e da verificação de permissões de campanha do CRM.

### Testar envio para um grupo

Em **Testar envio**, escolha **Lista de grupos** para consultar a instância local, ou **ID do grupo** para informar o identificador completo terminado em `@g.us`. O seletor automático pode exceder o tempo limite mesmo com envio individual funcionando. Nessa situação, use a opção por ID.

Para consultar um grupo a partir de um convite no Windows, execute este comando no PowerShell na pasta do projeto.

```powershell
.\.venv\Scripts\python.exe descobrir_grupo.py
```

No macOS ou Linux, use `./.venv/bin/python descobrir_grupo.py`. Cole o convite quando solicitado. O script consulta a Evolution local e exibe o ID. Na tela **ID do grupo**, cole o valor, confira o destinatário, a mensagem e o anexo e envie somente para um grupo em que a conta remetente possa publicar. A descoberta automática de grupos por mensagens recebidas ainda está pendente.

### Alternativa pelo WhatsApp Web e teste da Meta

Com a Evolution desativada, **Testar WhatsApp** pode abrir o Chrome pelo perfil `.local/whatsapp-chrome`. Na primeira vez, escaneie o QR Code desse perfil. O envio é tentado após a vinculação. Texto e anexo são aceitos no teste pelo Chrome.

O teste do modelo `hello_world` fica em **Configurar WhatsApp → Integração pela API da Meta**. Use o ID do número de teste, um token do mesmo aplicativo e um destinatário verificado no aplicativo da Meta.

## Importar contatos

1. Abra **Importar contatos** e escolha CSV UTF-8 ou XLSX.
2. Se for uma exportação de respostas do Google Forms, abra **Opções de importação** e marque essa origem. Informe a UF somente quando ela for conhecida e estiver ausente no arquivo.
3. Clique em **Conferir planilha**, revise os dados e confira pendências, duplicidades e divergências.
4. Selecione novamente o mesmo arquivo com as mesmas opções, marque a confirmação e importe. A prévia expira em 30 minutos e é vinculada ao usuário, arquivo e opções.

O importador genérico usa `nome` e `cidade` e pode receber `uf`, `telefone`, `cnpj`, `email`, `instagram`, `site`, `servicos` e `relacionamento`. Para relacionamento, use `prospect`, `current`, `former` ou `novo`, `atual`, `antigo`. [CSV sintético de exemplo](examples/clientes.csv).

O modo Google Forms importa os campos de estúdio, cidade, UF, WhatsApp e CNPJ, apresenta pendências por linha e exclui repetições da confirmação. Ele aproveita apenas valores em formato de CNPJ no campo misto CPF/CNPJ.

O limite é de **5 MB, 2.000 linhas e 30 colunas**. O XLSX usa a primeira aba. Fórmulas e macros são recusadas. Converta arquivos `.xls` para CSV ou XLSX. A importação não concede autorização de contato e não confirma a identidade do salão. CNPJ é validado por formato. CNAE e situação cadastral exigem conferência separada.

A identificação usa CNPJ exato ou nome, cidade e UF acompanhados de telefone ou e-mail. Um telefone compartilhado sozinho não identifica um negócio. Divergências geram evidência e preservam o cadastro. Registros sem CNPJ e sem contato dependem da origem e do conteúdo do arquivo para ser reconhecidos em uma nova importação.

Com Django e banco configurados, o primeiro comando simula a importação e o segundo grava os dados.

```bash
python manage.py import_customers examples/clientes.csv
python manage.py import_customers examples/clientes.csv --apply
```

Planilhas reais e cadastros importados ficam no computador da equipe. Em outro computador, use uma planilha autorizada pela equipe ou o CSV fictício de exemplo.

## Campanhas pela API oficial da Meta

1. Revise o cadastro e a identidade profissional.
2. Em **Permissões de contato**, registre o número, a origem e o escopo da autorização. Cadastro importado e telefone público não concedem autorização de envio.
3. Crie uma campanha com filtros e um modelo aprovado. O texto de prévia aceita `{nome}`, `{cidade}`, `{loja}` e `{instagram}`.
4. No **Estúdio de campanhas**, selecione a campanha e clique em **Rodar robô**. Isso prepara a fila.
5. Confira os bloqueios e os registros preparados. O envio individual de uma campanha exige confirmação na fila e revalida a elegibilidade.

O comando `python manage.py send_campaign 1` apenas mostra quantidades. Para envio efetivo, o comando exige `--execute`, `WHATSAPP_ENABLE_SEND=1`, credenciais próprias, campanha ativa, modelo aprovado e destinatários elegíveis. `--limit` limita a quantidade de registros processados, com padrão de 20. O início/pausa da fila está no painel; a execução automática depende do processador dedicado descrito em docs/render.md, que permanece desativado para clientes reais.

A API de campanha usa modelos de texto com parâmetros de corpo. A equipe confere a aprovação e a correspondência entre o texto da prévia e o modelo. PDF, imagem e vídeo MP4 fazem parte do teste individual pela Evolution. As campanhas podem usar cabeçalho de vídeo com ID de mídia e data de upload válidos, além dos parâmetros de texto; aprovação do modelo e homologação na Meta continuam pendentes.

Para operar pela API oficial, defina `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_DISPLAY_NUMBER`, `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_APP_SECRET` e `WHATSAPP_VERIFY_TOKEN` no ambiente do servidor. `WHATSAPP_ENABLE_SEND` vem desativado. O comando `start` mantém o envio de campanhas desativado.

O webhook `/webhooks/whatsapp/` verifica `WHATSAPP_VERIFY_TOKEN` no GET e valida assinatura HMAC-SHA256 e o ID do número no POST. Processa eventos de entrega e leitura, além de pedidos `SAIR`, `PARAR`, `CANCELAR` e `STOP`. Um evento de saída com o mesmo identificador é processado uma vez. Pedidos com identidade ainda sem associação confiável interrompem novos envios até a conciliação. Registre outros pedidos de interrupção em **Não contatar** e na permissão correspondente.

Referências · [Configuração da Cloud API](https://developers.facebook.com/documentation/business-messaging/whatsapp/get-started/) · [Política do WhatsApp](https://business.whatsapp.com/policy) · [Plano da equipe](docs/automacao.md).

## Agente de tráfego no Meta Ads

O agente é uma skill do Codex para analisar a conta de anúncios da Mais Mulher. Ele revisa campanhas, criativos e públicos, compara períodos e propõe testes para captar cabeleireiros e responsáveis por salões. As recomendações ficam para revisão da equipe. [Instruções do agente](.agents/skills/mais-mulher-meta-ads/SKILL.md).

### Conectar a conta de anúncios

1. Abra este projeto no Codex com o conector **Supermetrics Marketing Agent** disponível.
2. Peça ao agente: `$mais-mulher-meta-ads Verifique a conexão da conta de anúncios da Mais Mulher.`
3. Se a fonte Meta Ads pedir autenticação, abra o link gerado pelo conector no navegador em que você está conectado ao Facebook com o perfil que gerencia a conta de anúncios da Mais Mulher. Confira as permissões e conclua a autorização.
4. Volte ao Codex e peça para listar as contas acessíveis. Confirme o nome e o ID da conta de anúncios da Mais Mulher antes da primeira análise.
5. Peça ao agente para comparar os últimos sete dias completos com os sete anteriores e revisar quais públicos e criativos merecem um teste voltado a profissionais.

O acesso é concedido pela conexão do Supermetrics. A equipe pode compartilhar o ID da conta para confirmar a seleção. Mantenha credenciais, tokens e links de autenticação gerados para a sessão fora do Git.

Para medir a qualidade da captação, inclua uma pergunta de profissão no formulário ou na conversa. Com os contatos qualificados e atribuídos aos anúncios, a equipe pode acompanhar o custo por cabeleireiro ou responsável por salão confirmado.

### Analisar com o acesso pelo Instagram

Se a conexão automática estiver pendente, abra o relatório disponível na Meta e exporte CSV ou XLSX. Inclua campanha, conjunto ou anúncio, período, valor gasto, conversas iniciadas e alcance quando disponíveis. Para revisar segmentação, anexe também capturas da configuração dos conjuntos. Abra o projeto no Codex, anexe os dados e peça `$mais-mulher-meta-ads Analise este relatório e priorize melhorias para captar cabeleireiros.` O agente usa o material fornecido em cada análise.

## Desenvolvimento com MySQL

Use Python 3.12, Django 5.2 e MySQL com `utf8mb4`. No macOS, `mysqlclient` pode precisar das bibliotecas de desenvolvimento do MySQL e de `pkg-config`. Crie um usuário exclusivo e dê acesso também ao banco de testes separado.

```bash
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install --require-hashes -r requirements.txt
cp -n .env.example .env
```

Preencha `.env` a partir do exemplo, incluindo `DJANGO_SECRET_KEY` aleatória de pelo menos 50 caracteres. O `manage.py` lê o ambiente do processo. Confira o plano e faça backup antes de aplicar migrações sobre um banco existente.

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

A migração `0004_processed_opt_out` registra identificadores de interrupções já processadas. Aplique essa migração antes de usar o webhook e preserve a tabela nos backups para impedir a reaplicação de eventos já processados. Alterações de telefone devem passar por `Customer.save()` para remover o vínculo de WhatsApp anterior quando o número muda. A autorização registrada continua vinculada ao destino original.

## Ajustes já incorporados

- O teste pelo WhatsApp Web preserva o resultado obtido mesmo se o Chrome falhar ao fechar. O painel sinaliza resultados parciais ou incertos para conferência antes de repetir.
- Pedidos de saída com um identificador já processado preservam autorizações registradas depois daquele pedido.
- A troca de telefone limpa o vínculo de WhatsApp anterior e preserva a conferência profissional e o bloqueio do cadastro.
- O formulário de teste abre sem erros antes do preenchimento, e o contador da Base de salões acompanha os itens selecionados.

## Testes e pendências

Com um MySQL de testes separado e as variáveis de desenvolvimento carregadas, execute as verificações abaixo.

```bash
python manage.py check --database default
python manage.py makemigrations --check --dry-run
python manage.py test crm --noinput --keepdb
python -m pip check
```

O commit anterior `94a3897` foi validado com 107 testes em MySQL isolado. Nesta atualização, passaram 57 testes direcionados de administração, Estúdio, importação e WhatsApp em SQLite temporário. As telas operacionais foram conferidas no Chrome com dados fictícios. A suíte completa inclui testes de concorrência e collation para MySQL. A homologação da Meta e o envio real para grupo continuam pendentes.

No suporte a MP4, passaram 37 testes direcionados de Evolution e WhatsApp, com SQLite temporário e chamadas externas bloqueadas, além de `check`, `makemigrations --check --dry-run` e verificação de sintaxe do JavaScript. A prévia foi conferida no Chrome com seleção, reprodução e remoção do vídeo. Essa validação cobre o teste individual; naquela versão a integração de vídeo com campanhas em lote ainda não existia. O suporte atual está descrito no relatório de 05/12/2026.

Na validação final do suporte a vídeo e do modo de simulação, passaram **141 testes** no MySQL de testes, incluindo os testes de WhatsApp Web, com chamadas externas bloqueadas. O banco de clientes permaneceu separado do banco de testes.

Pendências de auditorias anteriores que também precisam de revisão antes de ampliar a operação (não foram encerradas nesta entrega):

| Pendência | O que falta |
| --- | --- |
| Identidade e bloqueio | Preservar o vínculo e a marcação **Não contatar** caso o webhook atualize o cadastro enquanto um operador edita outro campo. |
| Telefones sem DDD | Exigir DDD para entradas brasileiras e revisar números que tenham sido classificados incorretamente. |
| Controles de teste | A proteção persistente e a verificação de autorização dos cadastros foram implementadas nesta entrega; falta homologar a operação externa antes de ampliar o piloto. |
| Grupos | Melhorar a consulta da lista e implementar descoberta pelos eventos de mensagens recebidas. |
| Campanhas | Homologar Meta, webhooks e modelo com vídeo; definir frequência comercial por destinatário e implantar o processador quando a hospedagem for autorizada. |
| Outras melhorias | Exigir seleção explícita no POST do Estúdio antes de preparar uma campanha e preservar parâmetros funcionais como `id` e `cid` ao higienizar URLs na extensão. |

O projeto ainda não tem integração com Bagy, busca automática de salões ou atendimento automático. A configuração de produção foi validada localmente; a implantação no Render e a integração real Meta ainda não foram homologadas.

O início e a pausa de lote pelo painel já têm implementação para a Meta, coberta por testes simulados. O roteiro atual está na seção de pendências no início deste README; a homologação externa e a operação automática pela Evolution continuam pendentes.

## Colaboração e dados privados

Trabalhe em uma branch por mudança e use pull request para revisão. Versione código, migrações, testes, fontes e documentação. Mantenha `.env`, chaves, tokens, bancos, perfis de navegador, QR Codes, convites, PDFs e planilhas reais fora do Git.

### Envio individual com campanhas pausadas

Somente no painel local autenticado, `dispatch_control manual-resume --confirm-review` libera o formulário individual sem liberar scripts, API Meta ou fila. Exige ambiente fora de simulação e nenhuma reserva ativa. Os destinos com resultado incerto continuam bloqueados, mesmo mudando o texto. O controle mantém uma tentativa por vez, intervalo mínimo de 60 segundos, autorizações dos contatos cadastrados e bloqueio de conteúdo repetido. Falha ou resultado incerto desabilita novamente a liberação individual. `dispatch_control pause` bloqueia ambos os modos. Reconectar não altera esses controles.

A liberação local de 05/12/2026 preservou os 87 clientes, suas permissões e as 37 tentativas (duas incertas); nenhuma mensagem foi enviada durante o ajuste. Backup privado criado antes da migração 0007. Para reverter o modo, pause os envios e inicie o painel com `WHATSAPP_SIMULATION_ONLY=1`; não é preciso apagar registros nem reverter o esquema.
