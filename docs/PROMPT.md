# 🔒 PROMPT COMPLETO — WhatsApp Pipeline (Couple Daily Expenses)

## 📋 Objetivo do Projeto

Pipeline de ingestão e análise de mensagens WhatsApp de um grupo de despesas do casal, usando Google Cloud Platform para captura, armazenamento e análise de dados.

---

## 🎯 Arquitetura Final Implementada

```
WhatsApp Grupo
    ↓
Evolution API (Docker on Compute Engine)
    ↓
Webhook (Cloud Run) → Sanitização + Normalização
    ↓
Pub/Sub (whatsapp-raw-events)
    ↓
Subscriber (Cloud Run) → Filtro por Grupo
    ↓
BigQuery (whatsapp.messages)
```

---

## ✅ Estado Atual (Funcional)

### GCP Setup
- **Project:** GCP Project (substituir por variável)
- **Região:** `us-central1`
- **Pub/Sub Topic:** `whatsapp-raw-events`
- **BigQuery Dataset:** `whatsapp`
- **BigQuery Table:** `messages`

### Services Deployed
1. **Webhook (Cloud Run)**
   - Recebe eventos do Evolution API
   - Sanitiza campos sensíveis (nível superficial)
   - Normaliza payload
   - Publica no Pub/Sub

2. **Subscriber (Cloud Run)**
   - Consome Pub/Sub
   - Filtra por grupo permitido
   - Sanitiza payload (nível profundo)
   - Insere no BigQuery

3. **Evolution API (Compute Engine)**
   - VM `e2-micro` (free tier)
   - Docker Compose: Evolution API v2.3.7 + PostgreSQL
   - Volume persistente para sessão WhatsApp

---

## 📚 Histórico de Requirements

### 1️⃣ REQUIREMENT 1 — Setup Inicial do Pipeline RAW
**Objetivo:** Capturar mensagens WhatsApp e enviar para Google Cloud

**Implementado:**
- ✅ Evolution API rodando em Docker
- ✅ Webhook Cloud Run recebendo eventos
- ✅ Pub/Sub para buffer de mensagens
- ✅ Subscriber consumindo e inserindo no BigQuery

**Bloqueios Resolvidos:**
- Redis disconnect (resolvido desabilitando cache Redis)
- QR Code não aparecia (corrigido configuração webhook)
- Webhook 404 em `/connection-update` (endpoint adicionado)

---

### 2️⃣ REQUIREMENT 2 — Filtro por Grupo Correto
**Problema:** Mensagens de grupos errados estavam sendo persistidas no BigQuery

**Implementado:**
- ✅ Sistema de descoberta de grupo via mensagem sentinela
- ✅ Armazenamento de `ALLOWED_GROUP_JID` na tabela `config`
- ✅ Filtro no subscriber antes de inserir no BigQuery
- ✅ Limpeza de dados históricos incorretos

**SQL de Limpeza:**
```sql
DELETE FROM `PROJECT_ID.whatsapp.messages`
WHERE conversation_id != 'CORRECT_GROUP_JID';
```

---

### 3️⃣ REQUIREMENT 3 — Sanitização e Normalização (Primeira Tentativa)
**Objetivo:** Remover dados sensíveis e normalizar campos

**Implementado (webhook):**
- ✅ Função `sanitize_payload()` remove campos do topo:
  - `apikey`, `server_url`, `destination`, `token`
- ✅ Extração de campos normalizados:
  - `conversation_id`, `is_group`, `sender_jid`, `sender_phone`
  - `participant_jid`, `message_text`, `event_time`, `message_type`

**Implementado (subscriber):**
- ✅ Função `sanitize_payload()` remove campos nested:
  - `messageContextInfo`, `messageSecret`, `addressingMode`
- ✅ Schema BigQuery com 10 campos normalizados
- ✅ Logs seguros (preview de 80 chars)

---

### 4️⃣ REQUIREMENT 4 — Sanitização Profunda (Final)
**Problema Identificado via Diagnóstico:**
- ❌ Webhook sanitiza apenas topo (superficial)
- ❌ Campos nested sensíveis (`messageContextInfo`, `messageSecret`) vazam pro Pub/Sub
- ✅ Subscriber tenta sanitizar, mas já foi pro Pub/Sub

**Diagnóstico Executado:**
```
PONTO A (Webhook → Pub/Sub):
  has_apikey = FALSE ✅
  has_messageContextInfo = TRUE ❌  ← VAZAMENTO

PONTO B (Subscriber → BigQuery):
  has_apikey = FALSE ✅
  has_messageContextInfo = FALSE ✅  ← Tarde demais
```

**Causa Raiz:**
- Local: `webhook/main.py` função `sanitize_payload()`
- Problema: Sanitização não recursiva
- Impacto: Campos nested sensíveis persistem no Pub/Sub e BigQuery

**Status:** Identificado, NÃO corrigido (decisão consciente de postergar)

---

### 5️⃣ REQUIREMENT 5 — Limpeza de Documentação
**Objetivo:** Preparar projeto para publicação no Git sem expor dados sensíveis

**Dados Sensíveis Identificados:**
- Project IDs, URLs Cloud Run, IPs externos
- Conversation IDs reais
- API Keys, caminhos locais

**Ações Planejadas:**
- [ ] Sanitizar README.md (trocar IDs por variáveis)
- [ ] Criar `.gitignore`
- [ ] Criar `.env.example`
- [ ] Deletar arquivos temporários/específicos
- [ ] Mover PROMPT.md para `docs/`

---

## 🔧 Schema BigQuery Atual

```sql
CREATE TABLE `whatsapp.messages` (
  event_time TIMESTAMP REQUIRED,
  conversation_id STRING REQUIRED,
  is_group BOOLEAN REQUIRED,
  sender_jid STRING,
  sender_phone STRING,
  participant_jid STRING,
  sender_name STRING,
  message_id STRING,
  message_type STRING,
  message_text STRING,
  payload_raw STRING  -- Sanitizado (mas com campos nested ainda)
)
PARTITION BY DATE(event_time);
```

---

## 🚫 Regras de Desenvolvimento (Anti-Viagem)

### ❌ NUNCA sugerir:
- Kubernetes/GKE
- Terraform/IaC avançado
- Cloud SQL (usa PostgreSQL local)
- Dataflow (overkill)
- Kafka
- Redis como "arquitetura obrigatória"

### ✅ SEMPRE fazer:
- Um passo por vez
- Validar cada mudança antes de avançar
- Manter baixo custo (free tier quando possível)
- Logs limpos e seguros
- Documentar decisões

---

## 🐛 Problemas Conhecidos (Pendentes)

### 1. Sanitização de Payload Incompleta
**Status:** Identificado, não corrigido  
**Impacto:** Campos nested sensíveis no BigQuery  
**Próximo Passo:** Sanitização recursiva no webhook

### 2. Payload Raw no BigQuery
**Status:** Decisão arquitetural pendente  
**Opções:**
- A) Remover `payload_raw` completamente
- B) Sanitização profunda antes de persistir
- C) Criar campo separado `payload_raw_clean`

**Decisão:** Postergar para próxima iteração

---

## 📊 Métricas de Sucesso

### Pipeline Funcional ✅
- [x] Mensagens do grupo correto chegam no BigQuery
- [x] Filtro por grupo funcionando
- [x] Campos normalizados extraídos
- [x] Latência < 10 segundos

### Segurança 🟡 (Parcial)
- [x] Campos do topo sanitizados (apikey, server_url)
- [ ] Campos nested sanitizados (pendente)
- [x] Logs seguros (sem payload completo)
- [x] Apenas grupo permitido persistido

### Custo 💰
- [x] Cloud Run: min-instances=0 (pay-per-use)
- [x] Compute Engine: e2-micro (free tier)
- [x] BigQuery: ~10 MB/mês (~$0.001)
- [x] **Total estimado:** ~$0.30/mês

---

## 🔄 Próximas Iterações (Backlog)

### Fase 2 (Segurança - Prioritário)
1. Sanitização recursiva no webhook
2. Remoção completa de campos nested sensíveis
3. Validação de segurança automatizada

### Fase 3 (Parser Financeiro)
1. Extrair valor, tipo (crédito/débito), descrição
2. Tabela `expenses` normalizada
3. Agregações mensais

### Fase 4 (Visualização)
1. Dashboard Looker Studio
2. Relatórios mensais
3. Alertas de gastos

---

## 📝 Convenções do Projeto

### Naming
- Services: `whatsapp-webhook`, `whatsapp-subscriber`
- Topics: `whatsapp-raw-events`
- Tables: `whatsapp.messages`, `whatsapp.config`

### Logs
- ✅ Estruturado (JSON quando possível)
- ✅ Emojis para facilitar leitura (📨 📥 ✅ ❌)
- ✅ Preview limitado de texto (80 chars)
- ❌ NUNCA logar payload completo
- ❌ NUNCA logar secrets

### Commits
- Usar conventional commits
- Referenciar issue/requirement quando aplicável
- Explicar decisões arquiteturais em commits grandes

---

## 🎓 Lições Aprendidas

1. **Sanitização deve ser profunda e no ponto mais cedo possível**
   - Fazer no webhook antes do Pub/Sub, não no subscriber

2. **Diagnóstico antes de correção**
   - Script de diagnóstico economizou horas de debug

3. **Free tier do GCP é viável para projetos pessoais**
   - Mas exige disciplina (min-instances=0, particionamento, etc.)

4. **Payload raw é útil para debug, mas é risco de segurança**
   - Decisão: manter sanitizado ou remover completamente

5. **Filtro de grupo deve ser defensivo**
   - Sistema de descoberta via sentinela foi crucial

---

## 🔐 Segurança e Privacy

### Dados Capturados
- Mensagens de texto de grupo WhatsApp
- Metadados (remetente, timestamp, tipo)
- **NÃO captura:** Mídia, localização, contatos

### Dados Sanitizados
- API Keys, tokens, senhas
- URLs internas de infraestrutura
- Endereços IP privados

### Dados Ainda Expostos (Pendente Correção)
- `messageContextInfo.messageSecret`
- `addressingMode`
- Metadados nested do WhatsApp

### Compliance
- Uso pessoal (casal)
- Sem compartilhamento de dados
- Retenção manual (sem política automática ainda)

---

## 📞 Troubleshooting Comum

### Mensagens não chegam no BigQuery
1. Verificar logs do webhook
2. Verificar Pub/Sub (mensagens pending?)
3. Verificar logs do subscriber
4. Validar `ALLOWED_GROUP_JID` na tabela config

### Erro "wrong group"
1. Verificar conversation_id da mensagem
2. Comparar com `ALLOWED_GROUP_JID` no BigQuery
3. Se necessário, reenviar mensagem sentinela

### Erro de schema no BigQuery
1. Verificar se coluna existe: `DESCRIBE TABLE`
2. Se falta coluna, usar `add_payload_column.py`
3. Se schema incompatível, migração necessária

---

## 🏁 Status Final

**Pipeline:** ✅ FUNCIONAL  
**Segurança:** 🟡 PARCIAL (sanitização profunda pendente)  
**Custo:** ✅ OTIMIZADO (~$0.30/mês)  
**Documentação:** 🟡 EM ATUALIZAÇÃO (preparando para Git público)

---

**Última atualização:** 2026-02-02  
**Versão:** 2.0 (Sanitização Parcial + Diagnóstico Completo)
