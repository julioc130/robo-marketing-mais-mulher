# Mais Mulher Cosméticos | Produção no Render

Registro da primeira publicação, em 7 de dezembro de 2026. O painel está no ar para homologação da equipe, com os envios de WhatsApp em simulação.

## O que está no ar

| Recurso | Configuração |
| --- | --- |
| Projeto | `mais mulher`, ambiente `Production` |
| Serviço web | `robo-marketing-mais-mulher`, Docker, plano Free |
| Banco | `mais-mulher-db`, PostgreSQL Free, Virginia, conexão interna e acesso público bloqueado |
| Código | Branch `main`, commit `a1aa67e` para a adaptação ao Render |
| Painel | [Abrir Estúdio de campanhas](https://robo-marketing-mais-mulher.onrender.com/painel/) |
| Verificação | [Health check](https://robo-marketing-mais-mulher.onrender.com/healthz/) retornou HTTP 200. O painel direcionou corretamente para o login. |

O Django roda com Gunicorn e serve os arquivos estáticos com WhiteNoise. A inicialização aplica migrações e prepara o cache no banco. O projeto aceita PostgreSQL pela `DATABASE_URL` e mantém a configuração anterior de MySQL para o ambiente local. O `render.yaml` é uma referência de provisionamento. Esta implantação usou o serviço web existente, configurado pelo painel do Render.

## O que a equipe pode demonstrar

- **Base de salões** e **Importar contatos** permitem consultar cadastros e revisar a prévia de arquivos CSV ou XLSX antes de gravar. Importação não registra autorização de contato.
- **Estúdio de campanhas** permite preparar mensagens com **Rodar robô** e conferir a **Fila de mensagens**. Preparar a fila não dispara mensagens.
- **Testar WhatsApp** permite montar uma mensagem individual e visualizar conteúdo e anexo. A versão inclui suporte a PDF, imagens e MP4 no fluxo individual. O envio real permanece desativado no Render.
- O código inclui histórico de tentativas, proteção contra duplicidade e controles de pausa. O deploy atual executa apenas o serviço web. Nenhum worker de envio está ativo.

O banco hospedado foi criado do zero. Cadastros, campanhas, histórico e contas do ambiente local precisam de uma migração ou importação própria para aparecer no Render.

## Variáveis de ambiente

Abra a aba **Environment** do serviço existente. As chaves abaixo descrevem a configuração sem expor credenciais. [Abrir ambiente no Render](https://dashboard.render.com/web/srv-dcbk3imc6qcc73esm6f0/env)

| Chave | Valor ou finalidade |
| --- | --- |
| `DATABASE_URL` | URL interna do PostgreSQL fornecida pelo Render |
| `DJANGO_SECRET_KEY` | Valor secreto exclusivo deste ambiente |
| `DJANGO_PRODUCTION` | `1` |
| `DJANGO_DEBUG` | `0` |
| `DJANGO_BOOTSTRAP_DATABASE` | `1` |
| `WHATSAPP_SIMULATION_ONLY` | `1` |
| `WHATSAPP_ENABLE_SEND` | `0` |
| `EVOLUTION_TEST_ENABLED` | `0` |
| `DJANGO_SUPERUSER_USERNAME` | `admin` na configuração inicial. Use `demo` para manter o nome do login local. |
| `DJANGO_SUPERUSER_PASSWORD` | Senha nova, cadastrada diretamente no Render para criar a conta inicial. |

### Primeiro acesso

1. Em **Environment → Edit**, ajuste `DJANGO_SUPERUSER_USERNAME` para o usuário desejado.
2. Adicione `DJANGO_SUPERUSER_PASSWORD` com uma senha nova. Guarde a senha fora do Git e do chat.
3. Selecione **Save, rebuild, and deploy**. Quando o serviço estiver **Live**, abra o painel e entre com a conta configurada.

O comando `bootstrap_admin` cria a conta na inicialização quando recebe a senha. Para contas já existentes, use o fluxo de alteração de senha do Django.

## Verificação após um deploy

1. Confira em **Deploys** se a revisão esperada está **Live**.
2. Abra `/healthz/` e confirme que responde `200` com `ok`. A verificação consulta o banco.
3. Entre em `/painel/` e confira o Estúdio, a Base de salões, a importação e a fila.
4. Confirme que o ambiente segue em simulação e que os envios estão desativados.

A adaptação foi validada com build Docker, migrações em PostgreSQL isolado, criação idempotente do administrador e 27 testes direcionados. Na hospedagem foi verificado o health check e o redirecionamento para a tela de login. O primeiro login com a conta escolhida depende da configuração da senha.

## Antes de operar com clientes

### Pareamento pela Evolution

O Docker Compose local inicia a Evolution, o PostgreSQL e o Redis. O painel no Render precisa de uma instância Evolution acessível a partir da nuvem e com armazenamento para preservar a sessão. A URL `127.0.0.1:18080` aponta para a máquina que executa o Django e só funciona no ambiente local.

Para habilitar o pareamento hospedado, use `EVOLUTION_HOSTED_PAIRING_ENABLED=1`, `EVOLUTION_API_URL` (endereço HTTPS da instância), `EVOLUTION_API_KEY` (segredo), `EVOLUTION_INSTANCE` (nome da instância) e `WHATSAPP_SENDER_NUMBER` (remetente em formato internacional). O fluxo hospedado é restrito a administradores e controla apenas status, vínculo e desconexão. `EVOLUTION_TEST_ENABLED` continua exclusivo do fluxo local.

O painel pode continuar no plano Free e consultar um serviço privado pago do Render na mesma região. O plano Free não aceita conexões privadas de entrada nem oferece disco persistente. [Rede privada do Render](https://render.com/docs/private-network) · [Limites do plano Free](https://render.com/docs/free)

### Operação comercial

- Planejar o upgrade ou a migração do banco antes de expirar. O PostgreSQL Free do Render expira 30 dias depois da criação. [Limites do plano gratuito](https://render.com/docs/free#free-postgres)
- Definir quais dados locais devem ser importados e conferir autorizações e bloqueios antes de preparar campanhas.
- Homologar a integração oficial da Meta, o remetente, os modelos aprovados e os webhooks. A Evolution local fica desabilitada em produção. O envio a grupos ainda precisa de homologação.
- Configurar e validar o processador da fila antes de liberar o primeiro piloto. Manter os controles de autorização, recusa, duplicidade e pausa durante a transição.
