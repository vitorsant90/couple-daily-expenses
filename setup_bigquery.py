#!/usr/bin/env python3
"""Script para criar dataset e tabela no BigQuery"""

from google.cloud import bigquery

PROJECT_ID = "project-8f17243c-0fed-40d6-8a4"
DATASET_ID = "whatsapp"
TABLE_ID = "messages"
LOCATION = "us-central1"

client = bigquery.Client(project=PROJECT_ID)

# Criar dataset
dataset_ref = f"{PROJECT_ID}.{DATASET_ID}"
dataset = bigquery.Dataset(dataset_ref)
dataset.location = LOCATION

try:
    dataset = client.create_dataset(dataset, exists_ok=True)
    print(f"✅ Dataset {DATASET_ID} criado/verificado em {LOCATION}")
except Exception as e:
    print(f"❌ Erro ao criar dataset: {e}")
    exit(1)

# Criar tabela com schema normalizado e seguro
table_ref = f"{PROJECT_ID}.{DATASET_ID}.{TABLE_ID}"
schema = [
    bigquery.SchemaField("event_time", "TIMESTAMP", mode="REQUIRED", 
                        description="Timestamp do evento (ISO 8601)"),
    bigquery.SchemaField("conversation_id", "STRING", mode="REQUIRED",
                        description="ID da conversa (remoteJid)"),
    bigquery.SchemaField("is_group", "BOOLEAN", mode="REQUIRED",
                        description="true se conversation_id termina com @g.us"),
    bigquery.SchemaField("sender_jid", "STRING", mode="NULLABLE",
                        description="JID completo do remetente (ex: 5521...@s.whatsapp.net)"),
    bigquery.SchemaField("sender_phone", "STRING", mode="NULLABLE",
                        description="Telefone extraído do sender_jid (apenas @s.whatsapp.net)"),
    bigquery.SchemaField("participant_jid", "STRING", mode="NULLABLE",
                        description="JID do participante no grupo (pode ser @lid)"),
    bigquery.SchemaField("sender_name", "STRING", mode="NULLABLE",
                        description="Nome do remetente (pushName)"),
    bigquery.SchemaField("message_id", "STRING", mode="NULLABLE",
                        description="ID único da mensagem"),
    bigquery.SchemaField("message_type", "STRING", mode="NULLABLE",
                        description="Tipo da mensagem (conversation, imageMessage, etc.)"),
    bigquery.SchemaField("message_text", "STRING", mode="NULLABLE",
                        description="Texto da mensagem (quando aplicável)"),
]

table = bigquery.Table(table_ref, schema=schema)

# Particionamento por event_time (otimiza queries e reduz custos)
table.time_partitioning = bigquery.TimePartitioning(
    type_=bigquery.TimePartitioningType.DAY,
    field="event_time"
)

try:
    table = client.create_table(table, exists_ok=True)
    print(f"✅ Tabela {TABLE_ID} criada com schema normalizado:")
    for field in schema:
        mode_icon = "🔴" if field.mode == "REQUIRED" else "⚪"
        print(f"   {mode_icon} {field.name}: {field.field_type}")
    print(f"\n🔒 Segurança: payload_raw removido (sem dados sensíveis)")
    print(f"📅 Particionamento: DAY em event_time")
except Exception as e:
    print(f"❌ Erro ao criar tabela: {e}")
    exit(1)

print("\n✅ BigQuery configurado com sucesso!")
