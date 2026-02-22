#!/usr/bin/env python3
"""
Script de migração de schema do BigQuery
Atualiza tabela whatsapp.messages para schema normalizado e seguro

USO:
    export GCP_PROJECT_ID=your-project-id
    python migrate_schema.py
    
    # Ou com argumento:
    python migrate_schema.py --project your-project-id

FEATURES:
    - Backup automático antes da migração
    - Schema normalizado (10 campos)
    - Particionamento por event_time
    - Sem payload_raw (security)
"""

import sys
import os
import argparse
from google.cloud import bigquery

# Configuração (override via env vars ou argumentos)
PROJECT_ID = os.getenv("GCP_PROJECT_ID", "YOUR_PROJECT_ID")
DATASET_ID = "whatsapp"
TABLE_ID = "messages"
BACKUP_TABLE_ID = "messages_backup"

client = bigquery.Client(project=PROJECT_ID)

def backup_existing_table():
    """Cria backup da tabela existente antes da migração"""
    source_table = f"{PROJECT_ID}.{DATASET_ID}.{TABLE_ID}"
    backup_table = f"{PROJECT_ID}.{DATASET_ID}.{BACKUP_TABLE_ID}"
    
    print(f"📦 Creating backup: {backup_table}")
    
    job_config = bigquery.CopyJobConfig()
    job_config.write_disposition = bigquery.WriteDisposition.WRITE_TRUNCATE
    
    try:
        copy_job = client.copy_table(source_table, backup_table, job_config=job_config)
        copy_job.result()
        print(f"✅ Backup created successfully")
        return True
    except Exception as e:
        print(f"⚠️ Backup failed (table may not exist): {e}")
        return False


def drop_old_table():
    """Remove tabela antiga"""
    table_ref = f"{PROJECT_ID}.{DATASET_ID}.{TABLE_ID}"
    
    try:
        client.delete_table(table_ref)
        print(f"🗑️ Old table deleted: {table_ref}")
        return True
    except Exception as e:
        print(f"⚠️ Table deletion failed (may not exist): {e}")
        return False


def create_new_schema():
    """Cria tabela com schema normalizado e seguro"""
    table_ref = f"{PROJECT_ID}.{DATASET_ID}.{TABLE_ID}"
    
    # Schema normalizado (allowlist - sem payload_raw)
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
        table = client.create_table(table)
        print(f"✅ New table created with normalized schema")
        print(f"   📊 Fields: {len(schema)}")
        print(f"   🔒 Security: payload_raw removed (no sensitive data)")
        print(f"   📅 Partitioning: DAY on event_time")
        return True
    except Exception as e:
        print(f"❌ Failed to create table: {e}")
        return False


def verify_schema():
    """Verifica o schema criado"""
    table_ref = f"{PROJECT_ID}.{DATASET_ID}.{TABLE_ID}"
    
    try:
        table = client.get_table(table_ref)
        print(f"\n✅ Schema verification:")
        for field in table.schema:
            mode_icon = "🔴" if field.mode == "REQUIRED" else "⚪"
            print(f"   {mode_icon} {field.name}: {field.field_type}")
        return True
    except Exception as e:
        print(f"❌ Verification failed: {e}")
        return False


def main():
    parser = argparse.ArgumentParser(description='Migrate BigQuery schema')
    parser.add_argument('--project', help='GCP Project ID', default=PROJECT_ID)
    args = parser.parse_args()
    
    global PROJECT_ID, client, table_ref
    PROJECT_ID = args.project
    
    if PROJECT_ID == "YOUR_PROJECT_ID":
        print("❌ ERROR: Set GCP_PROJECT_ID env var or use --project flag")
        return 1
    
    # Reinitialize client
    client = bigquery.Client(project=PROJECT_ID)
    
    print("🚀 Starting BigQuery schema migration")
    print(f"   Project: {PROJECT_ID}")
    print(f"   Dataset: {DATASET_ID}")
    print(f"   Table: {TABLE_ID}\n")
    
    # Step 1: Backup (se existir)
    backup_existing_table()
    print()
    
    # Step 2: Drop old table
    drop_old_table()
    print()
    
    # Step 3: Create new schema
    if not create_new_schema():
        print("\n❌ Migration failed!")
        return 1
    print()
    
    # Step 4: Verify
    if not verify_schema():
        print("\n⚠️ Verification failed!")
        return 1
    
    print("\n" + "="*60)
    print("✅ MIGRATION COMPLETED SUCCESSFULLY")
    print("="*60)
    print("\n📋 Next steps:")
    print("   1. Deploy updated webhook code")
    print("   2. Deploy updated subscriber code")
    print("   3. Monitor logs for sanitization warnings")
    print("   4. Verify no sensitive data in BigQuery")
    print("\n🔒 Security improvements:")
    print("   ✅ apikey/tokens/URLs removed from persistence")
    print("   ✅ Normalized fields only (allowlist approach)")
    print("   ✅ Safe logging (preview only, no sensitive data)")
    print("   ✅ Group filtering enforced")
    
    return 0


if __name__ == "__main__":
    exit(main())
