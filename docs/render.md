# Preparação para o Render — sem publicação nesta etapa

O CRM foi atualizado e validado localmente em 05/12/2026, mantendo MySQL. Houve construção da imagem e homologação HTTPS local com dados sintéticos. Nenhum serviço no Render, banco hospedado, cobrança ou deploy público foi criado. Os envios continuam suspensos. Evidências e pendências em [validacao-local-2026-12-05.md](validacao-local-2026-12-05.md).

## Estado das prioridades

| Prioridade | Preparado no código | Ainda depende de operação autorizada |
| --- | --- | --- |
| 1. Pausa de envios | Controle persistente inicia pausado. Reconectar não altera a pausa; falha ou resultado incerto pausa a sequência. | Migrações 0005 e 0006 aplicadas após autorização. A pausa está ativa; não houve liberação de envios. |
| 2. Histórico e repetição | Reserva no banco antes da chamada, chave única por canal/número/conteúdo/anexo, histórico no admin, importação idempotente do legado. | As 37 tentativas foram importadas. Dois resultados incertos ainda exigem conferência humana. |
| 3. Banco e dados | Comando de backup sem sobrescrita e roteiro abaixo. | Backup local restaurado e conferido em MySQL 8.4 isolado; banco hospedado continua pendente. |
| 4. Produção | Hosts explícitos, CSRF HTTPS, proxy Render, cookies seguros e credenciais por ambiente. | Domínio real, CA/TLS do banco quando aplicável e senha administrativa nova. |
| 5. WhatsApp oficial | Cliente Meta e webhook existentes foram preservados; controle de envios também cobre o teste Meta. | Conta Meta, remetente, modelo aprovado, HTTPS público e homologação real continuam pendentes; cabeçalho de vídeo foi implementado e testado com chamadas simuladas. |
| 6. Intervalo e fila | Uma reserva global por vez; ao menos 60 segundos após concluir uma tentativa até a próxima; pausa persistente após falha. | Concorrência testada; processador e início/pausa no painel implementados. Nenhum processador de envio real está ativo. |
| 7. Render | Dockerfile, dependências com hashes, Gunicorn, WhiteNoise, health check e blueprint. | Imagem construída e homologada em HTTPS local; validação e publicação no Render ainda não realizadas. |
| 8. Documentação e Git | Roteiros e estado descritos. | 183 testes passaram em base separada. Revisão do João e commit/push/PR continuam pendentes de solicitação. |

## Segurança operacional

O intervalo é uma regra de operação; não é limite oficial nem garantia contra restrições. O erro `401 / device_removed` foi seguido por uma restrição exibida no aplicativo. A recuperação da sessão não prova liberação da conta. Não repetir tentativas incertas nem procurar contornar a restrição.

Em produção, mantenha `WHATSAPP_SIMULATION_ONLY=1`, `WHATSAPP_ENABLE_SEND=0` e `EVOLUTION_TEST_ENABLED=0`. A imagem não instala Playwright/Chrome; Evolution e navegador local ficam desabilitados com `DJANGO_PRODUCTION=1`. A Evolution do Mac não é publicada junto com o CRM. Não exponha a porta da Evolution, Redis ou banco na internet.

As migrações `0005_dispatch_safety` e `0006_campaign_video_queue` foram aplicadas na base local após autorização, e o painel foi reiniciado em simulação. Sem as tabelas, novas chamadas são bloqueadas; não há fallback que libere disparos. A pausa permanece ativa e os dois resultados incertos não foram resolvidos por suposição.

## Banco MySQL e backup

O banco local e os arquivos em `.local` ficam fora do Git e da imagem. Isso inclui clientes, autorizações declaradas, bloqueios, tentativas e credenciais. Publicar o repositório não transfere os 87 cadastros.

1. Escolher um MySQL compatível. O Render oferece um roteiro de MySQL como serviço privado com disco persistente; isso não é um banco MySQL gerenciado gratuito. Outra opção é um provedor externo, com TLS e CA/identidade validados. Não mudar para PostgreSQL sem analisar as collations e migrações específicas do projeto.
2. Suspender gravações durante o corte e manter os envios bloqueados nos dois ambientes. Não operar Mac e nuvem enviando pelo mesmo número em paralelo.
3. Fazer um dump novo no computador de origem, usando as credenciais carregadas no ambiente. O comando exige `mysqldump` instalado e uma pasta privada existente; recusa sobrescrita:

   ```bash
   python manage.py backup_database .local/backups/antes-publicacao.sql
   ```

4. Guardar o dump em armazenamento privado protegido; não anexá-lo a PRs. Restaurar primeiro em um banco vazio de homologação, nunca sobre a base de trabalho sem aprovação. O dump contém dados pessoais e hashes de autenticação.
5. Comparar contagens e vínculos de Customer, ContactPermission, Evidence, Campaign, Delivery, ProcessedOptOut, UnresolvedOptOut e novos registros de tentativas. Conferir amostras, restrições únicas e eventos de saída. O número de clientes é uma referência temporal, não um critério fixo no código de produção.
6. Aplicar as migrações pendentes somente após revisar `migrate --plan`, conferir o backup e ensaiar restauração. MySQL não oferece rollback transacional de todo DDL; aplicar em homologação antes de produção.
7. Antes de expor a cópia, trocar a senha do administrador restaurado (`python manage.py changepassword USUARIO_ADMIN`), criar conta própria para cada operador e revisar permissões. Não reutilizar senha que tenha sido compartilhada na conversa. Não criar usuário/senha padrão no build.

**Reversão:** antes da publicação, a base local permanece sendo a origem. Se a homologação falhar, descartar somente o ambiente de homologação explicitamente aprovado e repetir a partir do backup. Em produção, restaurar em banco separado para investigar antes de trocar o serviço; considerar gravações feitas após o backup. Não remover as novas tabelas com registros de tentativa para fazer downgrade: isso apagaria a proteção contra repetição. Manter simulação e pausa durante qualquer reversão.

## Histórico individual legado

Há registros privados da campanha anterior em `.local/backups`, com `campanha.json` e `resultados.jsonl`. O histórico já importado contém 31 aceitos pelo provedor, quatro recusados e dois inconclusivos, sem confirmação automática de entrega. Os 50 restantes não devem ser transformados em tentativas realizadas.

Depois da migração e de um backup novo, usar o caminho real privado do lote:

```bash
python manage.py import_dispatch_history CAMINHO_PRIVADO_DO_LOTE
# Somente após conferir a prévia e autorizar a gravação:
python manage.py import_dispatch_history CAMINHO_PRIVADO_DO_LOTE --apply --backup CAMINHO_DO_DUMP_SQL
```

A prévia não grava. A aplicação não envia, mantém a pausa, não sobrescreve tentativas existentes e registra a ausência de ID de provedor no legado. Um registro de início sem conclusão vira resultado incerto. Não infere entrega pela aceitação nem altera consentimentos.

O histórico aparece em **Administração → Tentativas individuais**, separado da fila de modelos Meta. Os novos envios oficiais também passam pelo registro persistente. Conteúdo, destino e hash do anexo formam a chave de repetição: reiniciar o servidor não permite repetir a mesma tentativa. Não há limpeza automática nem botão de reenvio desses registros.

## Pausa, intervalo e revisão

Com as migrações aplicadas:

```bash
python manage.py dispatch_control status
python manage.py dispatch_control pause --reason "Revisão operacional"
```

O controle nasce pausado. Nenhum QR, código de pareamento, reinício ou webhook de conexão chama a retomada.

O comando pontual de lote interrompe ao encontrar pausa, falha, resultado incerto ou intervalo ainda ativo. O processador persistente `process_campaign_queue` consulta as campanhas autorizadas no painel e aguarda `next_at`, respeitando o intervalo global. O bloqueio é compartilhado entre processos no mesmo MySQL; instalações com bancos diferentes não compartilham o controle. Uma falha confirmada via webhook também atualiza o histórico individual e pausa a operação. Nenhum processador foi iniciado contra clientes reais.

Para uma tentativa incerta ou interrompida por queda do processo, conferir a conversa antes de usar:

```bash
python manage.py review_dispatch_attempt ID --outcome sent --note "Descrever a evidência conferida" --confirm-review
```

O exemplo não deve ser executado sem comprovação; `failed`, `delivered` e `read` também exigem conferência real. A revisão não reenvia e mantém a pausa. IDs de provedor e dados originais não são apagados. A fila Meta ainda deve ser conferida com os webhooks correspondentes; não marcar entregas como lidas por suposição.

A retomada futura é uma operação manual e não foi autorizada para esta etapa:

```bash
python manage.py dispatch_control resume --confirm-review
```

Ela é recusada em simulação, com reserva em andamento, tentativas incertas ou histórico legado ainda não importado. A opção confirma a revisão feita pelo operador; não consulta nem comprova que o WhatsApp liberou a conta. A configuração Meta, o modelo, a autorização, o destino e os bloqueios continuam sendo revalidados.

## Preparação da hospedagem

`render.yaml` prepara a homologação com um Web Service Free e um Render PostgreSQL Free, com deploy automático desativado. O banco usa a rede interna e o painel fica em simulação. Use dados de teste. O PostgreSQL Free tem 1 GB e expira após 30 dias.

Para um Web Service já criado, use o plano Free e configure `DATABASE_URL` com a URL interna do PostgreSQL da mesma região. Defina `DJANGO_BOOTSTRAP_DATABASE=1` para rodar as migrações e criar a tabela de cache na inicialização. Para criar o primeiro administrador, informe `DJANGO_SUPERUSER_USERNAME` e `DJANGO_SUPERUSER_PASSWORD` nos segredos do Render. Depois de confirmar o acesso, remova a variável de senha do serviço.

- Runtime: Docker, com Python 3.12 e MySQL client library.
- Produção: `DJANGO_PRODUCTION=1`, `DJANGO_DEBUG=0` e chave própria forte em `DJANGO_SECRET_KEY`.
- Banco da homologação: `DATABASE_URL` em formato PostgreSQL com TLS. Sem essa variável, continuam disponíveis `MYSQL_DATABASE`, `MYSQL_USER`, `MYSQL_PASSWORD`, `MYSQL_HOST` e `MYSQL_PORT`. Para MySQL externo com TLS, use `MYSQL_SSL_CA` com verificação de identidade.
- Hosts: `RENDER_EXTERNAL_HOSTNAME` é acrescentado automaticamente. Para domínio próprio, definir `DJANGO_ALLOWED_HOSTS` e `DJANGO_CSRF_TRUSTED_ORIGINS` com o host e a origem HTTPS exatos; nunca `*`.
- HTTPS: o cabeçalho de proxy só é aceito quando `RENDER=true`. Não ativar essa confiança em servidor diretamente exposto sem proxy que saneie o cabeçalho.
- Arquivos estáticos: coletados na imagem e servidos pelo WhiteNoise. Nenhum vídeo comercial ou dump entra na imagem.
- Health check: `/healthz/`, somente resposta genérica e consulta `SELECT 1`. Não prova integridade de todos os dados nem saúde da conta Meta.
- Pré-deploy: `scripts/predeploy.sh` aplica migrações e cria o cache compartilhado no banco. Revisar e autorizar esse passo antes de criar a publicação; o build da imagem não executa migrações.
- Inicialização: `scripts/start-production.sh`, com Gunicorn vinculado a `0.0.0.0:$PORT`.
- Uploads: a versão atual usa o anexo da requisição no envio individual e não implementa biblioteca persistente de vídeos. Campanhas futuras com mídia precisam de armazenamento próprio/IDs de mídia; não usar o disco temporário do serviço como arquivo permanente.

## Integração oficial da Meta

O cliente e o webhook existentes ainda precisam ser homologados. Providenciar número de teste/equipe, Phone Number ID, token, segredo do aplicativo, token de verificação e endereço HTTPS público. Configurar `/webhooks/whatsapp/`, conferir assinatura, eventos de entrega/leitura e pedido SAIR. Campanhas aceitam texto e um cabeçalho de vídeo por ID de mídia da Meta. Configurar `template_video_id` e a data real de upload; IDs com mais de 30 dias, data ausente ou futura são recusados. O modelo aprovado deve ter cabeçalho VIDEO correspondente. O ID e a data são preservados no snapshot da entrega; alteração exige nova preparação da fila. A criação/aprovação de modelos na Meta não foi executada. Elegibilidade para usar aplicativo e API no mesmo número precisa ser consultada na conta; não foi verificada.

Não habilitar `WHATSAPP_ENABLE_SEND` só para remover o aviso do painel. Primeiro revisar a restrição, homologar o ambiente oficial e combinar o piloto comercial. Nunca colocar tokens, cookies, senhas ou QR/códigos de pareamento no Git.

## Processador da fila

O botão **Rodar robô** continua apenas preparando as mensagens. **Iniciar fila** exige confirmação explícita, permissões, modelo ativo/aprovado, configuração válida e controle global liberado. Em simulação ou com bloqueio operacional, o início é recusado no servidor. **Pausar campanha** também pausa a campanha, revalidada antes de cada chamada. Uma chamada já em voo não pode ser cancelada por esse botão.

Consulta sem envio:

```bash
python manage.py process_campaign_queue
```

A operação real depende de autorização posterior. O processador precisa estar ativo antes de autorizar o início pelo painel:

```bash
python manage.py process_campaign_queue --execute
```

Ao iniciar/reiniciar o processador contínuo, filas que estavam marcadas em execução são pausadas e exigem nova confirmação no painel. Ele não remove a pausa global nem altera permissões. Não iniciar dois processadores para a mesma operação. O comando `--once` destina-se a processamento pontual explicitamente solicitado e não instala agendamento. O blueprint ainda não cria um worker ou agendamento no Render; essa implantação fica para a etapa autorizada de hospedagem.

## Vídeo na API oficial

Conferência local do MP4, sem upload nem gravação:

```bash
python manage.py upload_campaign_video ID_DA_CAMPANHA CAMINHO_DO_MP4
```

Somente com Meta configurada e autorização para upload, `--execute` envia o arquivo ao endpoint de mídia e registra o ID na campanha. Esse comando não envia mensagens nem aprova o modelo. Em simulação, upload externo é bloqueado. O limite é 16 MB; a checagem local valida tamanho e assinatura MP4, mas a compatibilidade H.264/AAC ainda deve ser conferida no arquivo e na Meta. A amostra usada para aprovar um modelo pode exigir o fluxo de upload resumível da Meta; não confundir seu handle de exemplo com o ID de mídia utilizado no envio.

## Validações executadas em 05/12/2026

- Atualização corretiva de segurança Django 5.2.19 → 5.2.20, com hashes oficiais; `pip check` sem dependências quebradas.
- 183 testes CRM aprovados em MySQL de testes separado, com HTTP externo e navegador real bloqueados no runner. Incluem concorrência real entre duas conexões, histórico legado, webhook de falha, vídeo e permissões de início/pausa.
- Modelos e migrações conferidos (`makemigrations --check --dry-run` sem diferenças) e `check` sem problemas.
- Backup restaurado em MySQL 8.4 isolado: 18 tabelas conferidas. Após a migração, os campos anteriores das oito tabelas CRM existentes foram comparados por hash e preservados.
- Migrações locais 0005 e 0006 aplicadas após autorização; 87 clientes e permissões preservados, 37 tentativas importadas, duas incertas mantidas, pausa ativa e nenhuma fila em execução.
- Imagem Docker construída, dependências instaladas e arquivos estáticos coletados. Corrigida permissão do diretório de estáticos sem executar o serviço como root.
- Homologação HTTPS local com dados sintéticos: login, cookie Secure/HttpOnly, rejeição de POST sem CSRF, telas, arquivos estáticos e botão de envio desabilitado. O certificado autoassinado foi usado somente no ensaio local.

Permanecem pendentes: configuração/homologação real da Meta, conferência humana das duas tentativas incertas e da restrição da conta, domínio/banco hospedados, senha nova antes de publicação, revisão do João e autorização para Git/Render. Não houve envio a clientes, upload real na Meta, deploy público ou publicação no Git nesta etapa. Os avisos opcionais de HSTS para subdomínios e preload serão decididos quando o domínio de produção estiver definido.

Referências: [Django no Render](https://render.com/docs/deploy-django), [MySQL privado no Render](https://render.com/docs/deploy-mysql), [persistência de disco](https://render.com/docs/disks), [configuração de proxy HTTPS do Django](https://docs.djangoproject.com/en/5.2/ref/settings/#secure-proxy-ssl-header).

Certificados locais: quando o Python do macOS não tem CA padrão e não há `SSL_CERT_FILE` personalizado, o projeto usa `/etc/ssl/cert.pem`. Não desativa validação TLS nem altera o macOS. O handshake público da Meta foi conferido sem token e sem chamar endpoints de mensagens.

## Estado após liberação individual local

A migração 0007 acrescenta liberação exclusiva do formulário individual local; a pausa das campanhas permanece ativa. Isso não habilita Evolution em produção: `DJANGO_PRODUCTION=1` mantém esse transporte desativado. A fila automática atual usa Meta, e a alternativa automática pela Evolution ainda precisa de implementação e homologação. O blueprint permanece em simulação e sem worker. O envio a grupos apresenta incompatibilidade entre ID de grupo e validação de telefone no controle persistente; não considerar esse recurso homologado.

A validação posterior da entrega contou 188 testes no MySQL separado, com transportes externos bloqueados. Os resultados com 183 testes acima são o registro da etapa anterior. A liberação local não autoriza deploy nem início de campanhas.
