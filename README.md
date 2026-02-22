# 🔒 WhatsApp Pipeline - Sanitizado e Normalizado

Pipeline seguro para captura e análise de mensagens WhatsApp de grupo de despesas do casal.

## 🎯 Arquitetura

```
Evolution API (WhatsApp)
    ↓
Webhook (Cloud Run) ← Sanitização + Normalização
    ↓
Pub/Sub (whatsapp-raw-events)
    ↓
Subscriber (Cloud Run) ← Filtro por Grupo
    ↓
BigQuery (whatsapp.messages) ← Apenas campos normalizados
```

## 🔒 Segurança Implementada

### ✅ Sanitização (Security/Privacy)
O pipeline **remove obrigatoriamente** antes de persistir:
- `apikey`, `api_key`, `server_url`
- `destination`, `token`, `authorization`
- Quaisquer segredos ou dados de infraestrutura

### ✅ Persistência "Allowlist"
- Apenas campos normalizados são salvos no BigQuery
- **Sem `payload_raw`** (não persiste JSON irrestrito)
- Schema controlado e validado

### ✅ Logs Seguros
- Preview limitado (100-200 chars)
- Jamais loga campos sensíveis
- Auditoria quando dados sensíveis são detectados

### ✅ Filtro por Grupo
- Apenas mensagens do grupo `ALLOWED_GROUP_JID` são persistidas
- Descarte ocorre ANTES de gravar no BigQuery
- Proteção contra poluição de dados

## 📊 Schema BigQuery

Tabela: `project-8f17243c-0fed-40d6-8a4.whatsapp.messages`

| Campo | Tipo | Mode | Descrição |
|-------|------|------|-----------|
| `event_time` | TIMESTAMP | REQUIRED | Timestamp do evento (ISO 8601) |
| `conversation_id` | STRING | REQUIRED | ID da conversa (remoteJid) |
| `is_group` | BOOLEAN | REQUIRED | true se conversation_id termina com @g.us |
| `sender_jid` | STRING | NULLABLE | JID completo (ex: 5521...@s.whatsapp.net) |
| `sender_phone` | STRING | NULLABLE | Telefone extraído (apenas @s.whatsapp.net) |
| `participant_jid` | STRING | NULLABLE | JID participante no grupo (pode ser @lid) |
| `sender_name` | STRING | NULLABLE | Nome do remetente (pushName) |
| `message_id` | STRING | NULLABLE | ID único da mensagem |
| `message_type` | STRING | NULLABLE | Tipo (conversation, imageMessage, etc.) |
| `message_text` | STRING | NULLABLE | Texto da mensagem |

**Particionamento:** DAY em `event_time` (otimiza queries e custos)

## 🚀 Deploy

### Pré-requisitos
```powershell
# Autenticar no GCP
gcloud auth login
gcloud config set project project-8f17243c-0fed-40d6-8a4

# Instalar dependências Python
pip install google-cloud-bigquery google-cloud-pubsub google-cloud-logging flask
```

### 1. Migração de Schema (primeira vez)
```powershell
cd "C:\Users\Vitor Hugo\OneDrive\Área de Trabalho\Python\couple-daily-expenses"

# Migra schema (cria backup automático)
python migrate_schema.py
```

### 2. Deploy Webhook
```powershell
cd webhook
gcloud run deploy whatsapp-webhook `
  --source . `
  --region us-central1 `
  --allow-unauthenticated `
  --set-env-vars "GCP_PROJECT_ID=project-8f17243c-0fed-40d6-8a4"
```

### 3. Deploy Subscriber
```powershell
cd subscriber
gcloud run deploy whatsapp-subscriber `
  --source . `
  --region us-central1 `
  --set-env-vars "GCP_PROJECT_ID=project-8f17243c-0fed-40d6-8a4"
```

### 4. Validação de Segurança
```powershell
# Valida que não há dados sensíveis persistidos
python validate_security.py
```

**Resultado esperado:**
```
✅ PASS     Schema
✅ PASS     Data
✅ PASS     Logs
✅ PASS     Required Fields
✅ PASS     Group Filter

✅ ALL CHECKS PASSED - Pipeline is secure and normalized
```

## 🧪 Testes

### Teste End-to-End
1. Enviar mensagem no grupo WhatsApp:
   ```
   5.00 - débito - teste pipeline OK
   ```

2. Verificar no BigQuery (5-10 segundos):
   ```sql
   SELECT 
     event_time,
     sender_phone,
     message_text
   FROM `project-8f17243c-0fed-40d6-8a4.whatsapp.messages`
   ORDER BY event_time DESC
   LIMIT 1
   ```

3. Validar:
   - ✅ `sender_phone` preenchido
   - ✅ `message_text` = "5.00 - débito - teste pipeline OK"
   - ✅ Latência < 10 segundos

## 📋 Queries Úteis

### Mensagens recentes
```sql
SELECT 
  event_time,
  sender_phone,
  sender_name,
  LEFT(message_text, 50) as message_preview
FROM `project-8f17243c-0fed-40d6-8a4.whatsapp.messages`
ORDER BY event_time DESC
LIMIT 20
```

### Validar apenas grupo correto
```sql
SELECT 
  conversation_id,
  is_group,
  COUNT(*) as total
FROM `project-8f17243c-0fed-40d6-8a4.whatsapp.messages`
GROUP BY conversation_id, is_group
```

### Remetentes únicos
```sql
SELECT 
  sender_phone,
  sender_name,
  COUNT(*) as message_count
FROM `project-8f17243c-0fed-40d6-8a4.whatsapp.messages`
WHERE sender_phone IS NOT NULL
GROUP BY sender_phone, sender_name
ORDER BY message_count DESC
```

## 📊 Monitoramento

### Logs em Tempo Real
```powershell
# Webhook
gcloud logging tail "resource.type=cloud_run_revision AND resource.labels.service_name=whatsapp-webhook"

# Subscriber
gcloud logging tail "resource.type=cloud_run_revision AND resource.labels.service_name=whatsapp-subscriber"
```

### Alertas de Segurança
```powershell
# Buscar se algum campo sensível vazou (deve retornar vazio)
gcloud logging read "textPayload=~'apikey' OR jsonPayload.apikey!=null" --limit 10
```

## 🗂️ Estrutura do Projeto

```
couple-daily-expenses/
├── webhook/
│   ├── main.py              # Sanitização + Normalização
│   ├── requirements.txt
│   └── Dockerfile
├── subscriber/
│   ├── main.py              # Filtro + Inserção BigQuery
│   ├── requirements.txt
│   └── Dockerfile
├── evolution-vm/
│   └── docker-compose.yml   # Evolution API (WhatsApp)
├── setup_bigquery.py        # Setup inicial
├── migrate_schema.py        # Migração de schema
├── validate_security.py     # Validação de segurança
├── DEPLOYMENT_CHECKLIST.md  # Checklist completo
└── README.md                # Este arquivo
```

## 🔧 Troubleshooting

### Mensagens não chegam no BigQuery
1. Verificar logs do webhook:
   ```powershell
   gcloud logging read "resource.labels.service_name=whatsapp-webhook" --limit 10 --format json
   ```
2. Verificar Pub/Sub:
   ```powershell
   gcloud pubsub topics list
   gcloud pubsub subscriptions list
   ```
3. Verificar logs do subscriber:
   ```powershell
   gcloud logging read "resource.labels.service_name=whatsapp-subscriber" --limit 10 --format json
   ```

### Erro "payload_raw column not found"
✅ **Normal!** Schema foi atualizado e não usa mais `payload_raw` (security).

Se queries antigas quebrarem, atualizar para usar campos normalizados:
```sql
-- ❌ Antigo
SELECT payload_raw FROM ...

-- ✅ Novo
SELECT sender_phone, message_text FROM ...
```

### Dados sensíveis detectados
Se `validate_security.py` falhar:
1. Re-deploy webhook e subscriber
2. Executar:
   ```sql
   -- Verificar se há dados antigos
   SELECT event_time, conversation_id 
   FROM `project-8f17243c-0fed-40d6-8a4.whatsapp.messages`
   WHERE event_time < '2026-02-02T12:00:00Z'
   ORDER BY event_time DESC
   ```
3. Se necessário, limpar dados antigos (pré-sanitização)

## 💰 Custos Estimados

| Serviço | Uso Mensal | Custo Estimado |
|---------|------------|----------------|
| Cloud Run (Webhook) | ~1000 invocações | ~$0.10 |
| Cloud Run (Subscriber) | ~1000 invocações | ~$0.10 |
| Pub/Sub | ~1000 mensagens | ~$0.05 |
| BigQuery Storage | ~10 MB | ~$0.001 |
| BigQuery Queries | ~100 queries | ~$0.05 |
| **TOTAL** | | **~$0.30/mês** |

**Redução com sanitização:** ~60-70% menos armazenamento (sem `payload_raw`)

## 📝 Próximos Passos

1. ✅ **Implementado**: Sanitização e normalização
2. ✅ **Implementado**: Filtro por grupo
3. ✅ **Implementado**: Logs seguros
4. ⏳ **Futuro**: Parser financeiro (crédito/débito)
5. ⏳ **Futuro**: Agregações mensais
6. ⏳ **Futuro**: Dashboard Looker Studio

## 🤝 Contribuindo

Este é um projeto pessoal para gestão financeira do casal.

Para mudanças de segurança:
1. Validar com `validate_security.py`
2. Garantir que nenhum dado sensível é persistido
3. Manter logs limpos e focados

---

**Última atualização:** 2026-02-02  
**Versão:** 2.0 (Sanitizado e Normalizado)
