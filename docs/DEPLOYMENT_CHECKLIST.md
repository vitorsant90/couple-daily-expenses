# 🔒 Sanitização e Normalização - Checklist de Deployment

## ✅ Implementado

### 1. Sanitização (Security/Privacy)
- [x] Função `sanitize_payload()` no webhook remove campos sensíveis:
  - `apikey`, `api_key`, `server_url`, `destination`
  - `token`, `authorization`, `auth`
  - `password`, `secret` (redação defensiva)
- [x] Sanitização aplicada ANTES de processar payload
- [x] Logs de auditoria quando dados sensíveis são detectados
- [x] Payload sanitizado usado em TODO o pipeline (nunca o original)

### 2. Normalização de Campos
- [x] **conversation_id**: `data.key.remoteJid`
- [x] **is_group**: Derived (termina com `@g.us`)
- [x] **sender_jid**: `sender` (ex: `5521...@s.whatsapp.net`)
- [x] **sender_phone**: Extraído de `sender_jid` (apenas `@s.whatsapp.net`)
- [x] **participant_jid**: `data.key.participant` (pode ser `@lid`)
- [x] **sender_name**: `data.pushName`
- [x] **message_id**: `data.key.id`
- [x] **message_type**: `data.messageType`
- [x] **message_text**: `data.message.conversation` com fallbacks
- [x] **event_time**: Prioridade: `date_time` > `messageTimestamp` > `received_at`

### 3. Persistência "Allowlist"
- [x] Schema BigQuery usa apenas campos normalizados
- [x] ❌ **payload_raw removido** (não persiste JSON irrestrito)
- [x] Webhook não envia payload_raw no Pub/Sub
- [x] Subscriber não persiste payload_raw no BigQuery

### 4. Filtro por Grupo
- [x] Filtro `ALLOWED_GROUP_JID` ativo no subscriber
- [x] Descarte ANTES de gravar no BigQuery
- [x] Retorna 200 para mensagens descartadas (evita retry)

### 5. Logs Seguros
- [x] Preview limitado (100-200 chars) de `message_text`
- [x] Jamais loga campos sanitizados
- [x] Níveis INFO/WARNING para operações normais
- [x] Logs estruturados com JSON (facilita parsing)

---

## 📋 Deployment Plan

### Fase 1: Migração de Schema (5 min)
```powershell
cd "C:\Users\Vitor Hugo\OneDrive\Área de Trabalho\Python\couple-daily-expenses"

# 1. Backup e migração
python migrate_schema.py
```

**Resultado esperado:**
- ✅ Backup criado: `whatsapp.messages_backup`
- ✅ Tabela `whatsapp.messages` recriada com schema normalizado
- ✅ 10 campos (sem payload_raw)
- ✅ Particionamento por dia em `event_time`

---

### Fase 2: Deploy Webhook (3 min)
```powershell
cd webhook

# 1. Deploy código atualizado
gcloud run deploy whatsapp-webhook `
  --source . `
  --region us-central1 `
  --allow-unauthenticated `
  --set-env-vars "GCP_PROJECT_ID=project-8f17243c-0fed-40d6-8a4"

# 2. Aguardar deployment
# URL: https://whatsapp-webhook-801649595834.us-central1.run.app
```

**Validação:**
```powershell
# Check health
curl https://whatsapp-webhook-801649595834.us-central1.run.app/health

# Deve retornar: {"status":"healthy"}
```

---

### Fase 3: Deploy Subscriber (3 min)
```powershell
cd subscriber

# 1. Deploy código atualizado
gcloud run deploy whatsapp-subscriber `
  --source . `
  --region us-central1 `
  --set-env-vars "GCP_PROJECT_ID=project-8f17243c-0fed-40d6-8a4"

# 2. Aguardar deployment
```

**Validação:**
```powershell
# Check health
curl https://[SUBSCRIBER-URL]/health

# Deve retornar: {"status":"healthy"}
```

---

### Fase 4: Teste End-to-End (5 min)

#### 1. Enviar mensagem de teste no grupo
```
Mensagem no WhatsApp:
"5.00 - débito - teste sanitização OK"
```

#### 2. Verificar logs do webhook
```powershell
gcloud logging read "resource.type=cloud_run_revision AND resource.labels.service_name=whatsapp-webhook" --limit 10 --format json
```

**Buscar:**
- ✅ `"🔒 Sensitive data removed from payload"` (se havia apikey)
- ✅ `"📨 Event received"` com preview de mensagem
- ❌ Não deve aparecer `apikey` nos logs

#### 3. Verificar logs do subscriber
```powershell
gcloud logging read "resource.type=cloud_run_revision AND resource.labels.service_name=whatsapp-subscriber" --limit 10 --format json
```

**Buscar:**
- ✅ `"📥 Inserting to BigQuery"` com preview
- ✅ `"✅ Inserted"` com conversation_id e sender_phone
- ❌ Não deve aparecer `apikey` nos logs

#### 4. Query no BigQuery
```sql
SELECT 
  event_time,
  conversation_id,
  is_group,
  sender_phone,
  sender_name,
  message_text,
  message_id
FROM `project-8f17243c-0fed-40d6-8a4.whatsapp.messages`
ORDER BY event_time DESC
LIMIT 5
```

**Validar:**
- ✅ `is_group = true`
- ✅ `sender_phone` preenchido (ex: `5521...`)
- ✅ `message_text` = "5.00 - débito - teste sanitização OK"
- ✅ `conversation_id` = grupo correto
- ❌ Coluna `payload_raw` não existe mais

---

## 🔒 Checklist de Segurança

Verificar que **NENHUM** dos seguintes campos aparece em:

### BigQuery
```sql
-- Esta query deve falhar (coluna não existe)
SELECT payload_raw FROM `project-8f17243c-0fed-40d6-8a4.whatsapp.messages` LIMIT 1

-- Esta query deve retornar 0 rows (campos não existem)
SELECT * FROM `project-8f17243c-0fed-40d6-8a4.whatsapp.messages` 
WHERE TO_JSON_STRING(STRUCT(*)) LIKE '%apikey%' 
   OR TO_JSON_STRING(STRUCT(*)) LIKE '%server_url%'
LIMIT 1
```

### Logs (Cloud Logging)
```powershell
# Buscar apikey nos logs (deve retornar vazio ou "***MASKED***")
gcloud logging read "textPayload=~'apikey' OR jsonPayload.apikey!=null" --limit 10 --format json

# Buscar server_url nos logs (deve retornar vazio)
gcloud logging read "textPayload=~'server_url' OR jsonPayload.server_url!=null" --limit 10 --format json
```

### Pub/Sub (teste pontual)
```powershell
# Puxar 1 mensagem e verificar conteúdo
gcloud pubsub subscriptions pull whatsapp-raw-events-sub --limit 1 --format json

# Verificar que NÃO contém:
# - apikey
# - server_url
# - destination
```

---

## 📊 Métricas de Sucesso

### Segurança
- [ ] ❌ 0 ocorrências de `apikey` em BigQuery
- [ ] ❌ 0 ocorrências de `server_url` em BigQuery
- [ ] ❌ 0 ocorrências de campos sensíveis em logs (exceto masked)
- [ ] ✅ Todos os payloads sanitizados antes de persistir

### Funcionalidade
- [ ] ✅ Mensagens do grupo correto chegam no BigQuery
- [ ] ✅ Campos normalizados preenchidos corretamente
- [ ] ✅ `sender_phone` extraído quando disponível
- [ ] ✅ `is_group = true` para todas as mensagens do grupo
- [ ] ✅ Filtro por grupo funciona (outras mensagens descartadas)

### Performance
- [ ] ✅ Latência < 2s (webhook → BigQuery)
- [ ] ✅ 0 erros de inserção no BigQuery
- [ ] ✅ Logs estruturados e legíveis

---

## 🚨 Rollback Plan

Se algo der errado:

### 1. Restaurar dados (se necessário)
```sql
-- Copiar backup de volta
CREATE OR REPLACE TABLE `project-8f17243c-0fed-40d6-8a4.whatsapp.messages` 
AS SELECT * FROM `project-8f17243c-0fed-40d6-8a4.whatsapp.messages_backup`
```

### 2. Rollback webhook
```powershell
gcloud run services describe whatsapp-webhook --region us-central1 --format="value(status.latestReadyRevisionName)"

# Pegar revisão anterior e fazer rollback
gcloud run services update-traffic whatsapp-webhook --to-revisions=PREVIOUS_REVISION=100 --region us-central1
```

### 3. Rollback subscriber
```powershell
gcloud run services update-traffic whatsapp-subscriber --to-revisions=PREVIOUS_REVISION=100 --region us-central1
```

---

## 📝 Notas Finais

### Custos
- **BigQuery**: Redução estimada de ~60-70% no armazenamento (sem payload_raw)
- **Pub/Sub**: Redução de ~40-50% no tamanho das mensagens (sem campos sensíveis)
- **Logs**: Logs mais limpos e focados (preview apenas)

### Manutenção
- Schema normalizado facilita queries e análises
- Campos tipados permitem agregações eficientes
- Particionamento por dia otimiza queries temporais

### Próximos Passos
1. ✅ Implementar alertas para detecção de dados sensíveis
2. ✅ Adicionar testes automatizados de sanitização
3. ✅ Documentar schema no README do projeto
4. ⏳ (Futuro) Parser financeiro para extrair crédito/débito
