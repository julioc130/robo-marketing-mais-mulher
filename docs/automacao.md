# Automação comercial da Mais Mulher

Este documento define a próxima etapa do robô. O primeiro objetivo é transformar as respostas do Google Forms em uma carteira revisável no Django. Depois, a equipe valida a integração de WhatsApp com a Meta e executa um piloto com contatos autorizados.

## Ponto de partida

O repositório já tem Django Admin, MySQL, importação CSV/XLSX, simulação de campanha, preparação idempotente de envios e integração com a WhatsApp Cloud API. O webhook acompanha estados de entrega e processa pedidos de interrupção. O envio real vem desabilitado por padrão.

O PDF do formulário contém 800 respostas e 776 campos de WhatsApp preenchidos. Esses números representam preenchimento. A quantidade de telefones válidos e únicos ainda precisa ser medida. A autorização para ofertas também precisa ser confirmada no formulário original ou registrada a partir de outra fonte.

## 1. Prévia da carteira do Google Forms

**Entrada:** exportação original do Google Forms em XLSX ou CSV. A primeira versão aceita um arquivo fornecido pela equipe, pelo painel ou por um comando Django.

1. Ler os cabeçalhos reais e mapear nome do estúdio, cidade, UF, WhatsApp e CNPJ quando informado. O nome do contato é opcional. CPF, data de nascimento e endereço residencial ficam fora deste fluxo.
2. Reaproveitar a normalização de telefones do CRM para obter um número internacional. Classificar cada registro como número válido em formato, ausente ou inválido. O formato válido indica que o número pode ser revisado pela equipe.
3. Identificar CNPJ no campo misto do formulário e manter somente os valores empresariais. Sinalizar CNPJs ausentes ou duvidosos para revisão. A situação cadastral e o CNAE serão conferidos na etapa de qualificação.
4. Usar a lógica de correspondência já existente no CRM. CNPJ em comum pode indicar o mesmo estabelecimento. Telefone compartilhado ou dados divergentes devem aparecer na prévia para conferência humana.
5. Mostrar totais lidos, aproveitáveis, incompletos e com divergências, além do motivo por linha. Solicitar confirmação explícita para gravar. Na gravação, conferir novamente os dados atuais e manter os registros de autorização sob o fluxo próprio do painel.

### Critérios de aceite

- A prévia roda sem gravar clientes, autorizações ou envios.
- O teste cobre telefone ausente e inválido, CPF no campo misto, duplicidade por CNPJ, número compartilhado e cadastro com informação divergente.
- A reimportação do mesmo arquivo preserva os cadastros existentes sem criar duplicatas. Divergências ficam visíveis para revisão.
- Uma linha aproveitável pode virar um cadastro sem entrar automaticamente em qualquer campanha.

## 2. Prospecção de salões em Alagoas

A descoberta de novos estabelecimentos começa com um recorte de CNPJs ativos em Maceió e Arapiraca, usando o CNAE principal `9602-5/01`. Esse código também inclui manicure e pedicure. A equipe pode conferir se o negócio atende ao perfil da oferta quando a campanha for específica para cabelo.

A lista deve trazer nome comercial quando disponível, razão social, CNPJ, município, CNAE, situação cadastral e fonte. A extensão do Chrome ajuda a registrar a página do salão e complementar o contato comercial durante a pesquisa. Candidatos sem telefone ou sem correspondência confiável ficam disponíveis para revisão.

**Critério de aceite:** gerar uma prévia por município, sinalizar CNPJs que já existem na carteira e apresentar as fontes utilizadas sem criar permissões de contato.

## 3. Teste interno com a Meta

1. Configurar o número de teste da WhatsApp Cloud API e um ambiente de homologação com HTTPS para o webhook.
2. Guardar credenciais e tokens no ambiente de execução. Usar somente destinatários da equipe nessa etapa.
3. Cadastrar uma campanha de teste, simular o lote e usar o comando existente para enviar uma mensagem para um número de teste da equipe.
4. Conferir no painel o retorno de entrega, a ausência de duplicidade e o efeito de responder `SAIR`. Validar também, com a API simulada nos testes, que uma falha de rede com resultado incerto fica pendente de conferência.

**Critério de aceite:** a equipe recebe a mensagem, verifica o estado no painel e confirma que o pedido de interrupção bloqueia a preparação e o envio seguinte.

## 4. Piloto comercial e agendamento

Com o teste interno concluído, definir a linha comercial, a oferta, o modelo aprovado na Meta e um primeiro lote de destinatários. O painel deve mostrar quem está elegível e quem ficou pendente por número, identidade, autorização ou pedido de interrupção.

No piloto, a equipe inicia cada lote de forma explícita e acompanha enviados, entregues, lidos, falhas e resultados incertos. Cada envio passa pelas regras do CRM, incluindo autorização vigente para o número, ausência de bloqueio e controle de duplicidade.

O agendamento vem depois de um piloto acompanhado. O processo agendado chama o comando Django existente com limite por lote e impede execuções sobrepostas. A equipe define janela de envio, tamanho de lote, responsável pelo acompanhamento, critérios de pausa e rotina de revisão de resultados incertos.

## Ordem de implementação

| Entrega | Dependência | Resultado esperado |
| --- | --- | --- |
| Prévia do Google Forms | XLSX ou CSV original e cabeçalhos | Totais e pendências da carteira antes de gravar |
| Teste interno do WhatsApp | Conta Meta com ambiente de teste e webhook em homologação | Envio, status e interrupção validados |
| Prospecção por CNPJ | Fonte cadastral e recorte de municípios | Lista revisável de estabelecimentos novos |
| Piloto comercial | Linha comercial, modelo aprovado e destinatários autorizados | Primeiro lote acompanhado pela equipe |
| Agendamento | Resultado do piloto e rotina de acompanhamento definida | Execução periódica em lotes controlados |

Para começar a primeira entrega, o insumo necessário é a exportação original das respostas. Se houver uma pergunta de autorização para ofertas pelo WhatsApp, é preciso ter também a redação dela e o significado das opções para definir como a equipe vai revisar essas respostas.

## Divisão de trabalho entre dois devs

### Você — carteira e prospecção

- **Primeira entrega:** adaptar a importação para gerar uma prévia das respostas do Google Forms. Mapear os cabeçalhos, normalizar os WhatsApps e mostrar cadastros aproveitáveis, duplicidades e pendências.
- **Enquanto a planilha original não chega:** usar registros sintéticos para testar campos vazios, telefone compartilhado, CPF no campo misto e reimportação.
- **Entrega seguinte:** conectar a prospecção por CNPJ em Maceió e Arapiraca ao mesmo fluxo de revisão. Manter a extensão do Chrome como ferramenta de cadastro durante a pesquisa.

### Sócio dev — integração com a Meta e operação de envios

- **Primeira entrega:** preparar a homologação e validar a integração existente com um número de teste da equipe. Conferir o retorno do webhook, o status no painel e o bloqueio após responder `SAIR`.
- **Enquanto o ambiente da Meta não estiver disponível:** rodar a suíte existente com chamadas simuladas e conferir os casos de falha incerta e tentativa duplicada.
- **Entrega seguinte:** preparar o acompanhamento do piloto comercial e definir, com a equipe, quando um lote pode iniciar, pausar ou precisar de revisão.

### Ponto de integração e revisão

A divisão entre as duas frentes é o cadastro no CRM. A frente de carteira entrega o cliente, o número normalizado e a fonte dos dados. A frente de envio usa a autorização registrada no painel para decidir se esse número pode entrar no lote. Um campo preenchido na importação, por si só, não habilita o envio.

Cada dev trabalha em uma branch e abre um pull request para revisão do outro. Mudanças nos modelos compartilhados de cliente, autorização e envio são combinadas antes da edição. O primeiro teste conjunto usa um cadastro sintético que passa pela prévia de importação, recebe uma autorização de teste e entra em uma campanha para um número da equipe.

## Referências

- [Repositório da Mais Mulher](https://github.com/julioc130/robo-marketing-mais-mulher)
- [WhatsApp Business Platform](https://developers.facebook.com/documentation/business-messaging/whatsapp/overview/)
- [Dados abertos cadastrais da Receita Federal](https://www.gov.br/receitafederal/pt-br/acesso-a-informacao/dados-abertos/cadastros)
