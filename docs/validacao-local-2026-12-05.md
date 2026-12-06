# Validação local — 05/12/2026

## Resultado

CRM local atualizado; fila automática bloqueada e formulário individual liberado separadamente após autorização. Nenhuma mensagem foi enviada a clientes e nenhum serviço foi publicado no Render. Isso não equivale à homologação real da API da Meta.

| Etapa | Evidência |
| --- | --- |
| Backup e restauração | 18 tabelas conferidas em MySQL 8.4 separado; 87 clientes preservados. Dados anteriores das oito tabelas CRM preservados por comparação de hashes após migração. |
| Migrações | 0005, 0006 e 0007 aplicadas na base local após autorização explícita. |
| Histórico | 37 tentativas importadas: 31 aceitas pelo provedor, quatro recusadas, duas incertas. Não se infere entrega pela aceitação. |
| Pausa | Controle global pausado, nenhuma reserva em andamento e nenhuma fila em execução. Reconexão não libera envios. |
| Testes | 188 testes aprovados em MySQL de testes, com HTTP externo e navegador real bloqueados no runner. |
| Concorrência | Duas conexões tentam enviar para contatos sintéticos diferentes: apenas uma obtém a reserva. |
| Vídeo Meta | Cabeçalho com ID e data de upload preservados na fila; IDs expirados são recusados. Upload externo e envio real não foram executados. |
| Fila | Início com confirmação e permissões; pausa; processador com intervalo mínimo de 60 segundos e interrupção após falha. Falha por webhook também pausa e atualiza o histórico. |
| Dependências | Django 5.2.20 instalado com hash oficial; pip check sem conflitos. Gunicorn/WhiteNoise validados na imagem. |
| Produção local | Imagem Docker construída, arquivos estáticos coletados, aplicação sem root e banco sintético. HTTPS, login, cookies seguros, CSRF, telas e bloqueio de envio conferidos. |
| Código | Check Django sem problemas; modelos sem migrações faltantes; sintaxe shell e git diff --check conferidos. |

## Atualização de segurança

Foi aplicado somente o patch Django 5.2.19 → 5.2.20. As notas oficiais incluem correções de segurança, inclusive no administrador: https://docs.djangoproject.com/en/5.2/releases/5.2.20/. Não houve troca de versão principal nem atualização em massa. A Evolution não foi atualizada experimentalmente; 2.3.8 continua indicada como estável na página consultada de releases.

## O que falta para enviar pela API oficial

Configurar conta/app da Meta, Phone Number ID, token, segredo do aplicativo e token de verificação. Aprovar o modelo com cabeçalho VIDEO, configurar webhook HTTPS público e homologar com número da equipe antes de um piloto. A situação da restrição precisa ser conferida no aplicativo, e as duas tentativas incertas precisam de evidência humana. A fila e a pausa não devem ser liberadas apenas porque a sessão conectou.

## O que falta para o Render

Escolher banco hospedado e domínio, validar a conexão TLS do provedor quando aplicável, definir acesso administrativo novo, revisar o código com João e autorizar a publicação. O blueprint web está preparado, com simulação e deploy automático desligado; não provisiona um worker. Os três contêineres de homologação são locais e não representam recursos no Render.

## Busca automática de salões

Ainda não implementada. Importação de planilhas e conferência de dados permanecem disponíveis. A próxima decisão é a fonte de pesquisa e o orçamento. Google Places exige chave/autenticação e faturamento habilitado, e cobra conforme os campos solicitados; nenhum projeto, chave ou cobrança foi ativado. Fonte: https://developers.google.com/maps/documentation/places/web-service/usage-and-billing. Contato encontrado publicamente não vira autorização de campanha automaticamente.

## Evidências privadas

Backup, manifesto de integridade, resultados do navegador e capturas com dados sintéticos estão em `.local`, fora do Git e da imagem. Credenciais, mensagens de clientes, telefone de destinatários e dumps não são incluídos nesta documentação. A inspeção de formatos MP4 não substitui a validação do codec e do modelo pela Meta.

Certificados locais: quando o Python do macOS não tem CA padrão e não há `SSL_CERT_FILE` personalizado, o projeto usa `/etc/ssl/cert.pem`. Não desativa validação TLS nem altera o macOS. O handshake público da Meta foi conferido sem token e sem chamar endpoints de mensagens.

## Atualização posterior: liberação individual

Após a confirmação da equipe de que a restrição terminou, foi criada e aplicada a migração 0007 com backup privado prévio. A liberação `manual_enabled` não remove a pausa global das campanhas. As chamadas do formulário autenticado usam o modo individual; scripts e campanhas permanecem bloqueados pela pausa global. Tentativas antigas incertas bloqueiam o destino mesmo com texto diferente; falha ou resultado incerto fecha a liberação individual. Intervalo e reserva persistentes são compartilhados.

Chrome validou o botão “Enviar pelo WhatsApp” e o aviso de fila pausada. A Evolution respondeu conectada. Nenhuma mensagem foi enviada durante a implementação ou os testes automatizados. A restrição da conta foi declarada encerrada pelo usuário; conexão aberta não é uma verificação independente da ausência de restrições.

O total de 37 tentativas acima descreve a importação inicial; o histórico operacional pode crescer após envios feitos pelo usuário. Novas pendências: corrigir ID de grupo no controle que espera telefone; escolher a integração automática (Meta existente ainda sem homologação, ou adaptação da Evolution ainda não implementada). A busca automática e a hospedagem continuam fora da entrega. Os 188 testes usam transportes simulados; não validam entrega real.
