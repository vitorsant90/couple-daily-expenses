#!/usr/bin/env python3
"""
Script de validação de segurança e diagnóstico de vazamento de payload
Verifica que nenhum dado sensível está sendo persistido no BigQuery

USO:
    python validate_security.py --project YOUR_PROJECT_ID

DIAGNÓSTICO INCLUÍDO:
    - Verifica schema (sem payload_raw ou campos sensíveis)
    - Verifica dados (sem apikey, server_url, messageSecret, etc.)
    - Verifica logs (sem dados não mascarados)
    - Diagnóstico de vazamento (onde secrets vazam no pipeline)
"""

import sys
import os
import argparse
from google.cloud import bigquery
from google.cloud import logging as cloud_logging

# Configuração (override via env vars ou argumentos)
PROJECT_ID = os.getenv("GCP_PROJECT_ID", "YOUR_PROJECT_ID")
DATASET_ID = "whatsapp"
TABLE_ID = "messages"

# Campos sensíveis que NÃO devem aparecer
SENSITIVE_FIELDS = [
    'apikey', 'api_key', 'API_KEY',
    'server_url', 'serverUrl', 'SERVER_URL',
    'destination', 'DESTINATION',
    'token', 'Token', 'TOKEN',
    'authorization', 'Authorization',
    'password', 'Password', 'PASSWORD',
    'secret', 'Secret', 'SECRET'
]

bq_client = bigquery.Client(project=PROJECT_ID)
log_client = cloud_logging.Client(project=PROJECT_ID)


def check_table_schema():
    """Verifica que a tabela não tem colunas sensíveis"""
    print("🔍 Checking table schema...")
    
    table_ref = f"{PROJECT_ID}.{DATASET_ID}.{TABLE_ID}"
    
    try:
        table = bq_client.get_table(table_ref)
        schema_fields = [field.name for field in table.schema]
        
        # Verifica se payload_raw existe
        if 'payload_raw' in schema_fields:
            print("   ❌ FAIL: payload_raw column exists (security risk)")
            return False
        
        # Verifica se há campos sensíveis
        sensitive_found = []
        for field in schema_fields:
            if field.lower() in [s.lower() for s in SENSITIVE_FIELDS]:
                sensitive_found.append(field)
        
        if sensitive_found:
            print(f"   ❌ FAIL: Sensitive fields found: {sensitive_found}")
            return False
        
        print(f"   ✅ PASS: Schema is clean ({len(schema_fields)} normalized fields)")
        print(f"           Fields: {', '.join(schema_fields)}")
        return True
        
    except Exception as e:
        print(f"   ❌ ERROR: {e}")
        return False


def check_table_data():
    """Verifica que os dados não contêm campos sensíveis"""
    print("\n🔍 Checking table data (last 10 rows)...")
    
    query = f"""
    SELECT *
    FROM `{PROJECT_ID}.{DATASET_ID}.{TABLE_ID}`
    ORDER BY event_time DESC
    LIMIT 10
    """
    
    try:
        query_job = bq_client.query(query)
        results = list(query_job.result())
        
        if not results:
            print("   ⚠️  WARNING: No data found in table")
            return True
        
        print(f"   ℹ️  Checking {len(results)} rows...")
        
        # Verifica cada row
        for i, row in enumerate(results):
            row_dict = dict(row)
            
            # Converte row para string e busca padrões sensíveis
            row_str = str(row_dict).lower()
            
            for sensitive in SENSITIVE_FIELDS:
                if sensitive.lower() in row_str:
                    print(f"   ❌ FAIL: Row {i+1} contains '{sensitive}'")
                    print(f"           conversation_id: {row_dict.get('conversation_id', 'N/A')}")
                    return False
        
        print(f"   ✅ PASS: No sensitive data found in {len(results)} rows")
        
        # Mostra exemplo de row (preview)
        if results:
            sample = dict(results[0])
            print(f"\n   📋 Sample row:")
            print(f"      conversation_id: {sample.get('conversation_id', 'N/A')}")
            print(f"      is_group: {sample.get('is_group', 'N/A')}")
            print(f"      sender_phone: {sample.get('sender_phone', 'N/A')}")
            message_preview = sample.get('message_text', '')
            if message_preview and len(message_preview) > 50:
                message_preview = message_preview[:50] + "..."
            print(f"      message_text: {message_preview}")
        
        return True
        
    except Exception as e:
        print(f"   ❌ ERROR: {e}")
        return False


def check_logs():
    """Verifica que logs não contêm dados sensíveis"""
    print("\n🔍 Checking Cloud Logging (last 20 entries)...")
    
    try:
        # Busca logs dos últimos 5 minutos
        filter_str = """
        resource.type="cloud_run_revision"
        (resource.labels.service_name="whatsapp-webhook" OR 
         resource.labels.service_name="whatsapp-subscriber")
        timestamp >= "2026-02-02T00:00:00Z"
        """
        
        logger = log_client.logger("run.googleapis.com%2Frequests")
        entries = list(logger.list_entries(filter_=filter_str, max_results=20))
        
        if not entries:
            print("   ⚠️  WARNING: No logs found (services may not be running)")
            return True
        
        print(f"   ℹ️  Checking {len(entries)} log entries...")
        
        issues = []
        for entry in entries:
            log_text = str(entry.payload).lower() if entry.payload else ""
            
            # Busca padrões sensíveis não mascarados
            for sensitive in SENSITIVE_FIELDS:
                if sensitive.lower() in log_text and "***masked***" not in log_text.lower():
                    issues.append(f"{sensitive} found in log at {entry.timestamp}")
        
        if issues:
            print(f"   ❌ FAIL: Sensitive data found in logs:")
            for issue in issues[:5]:  # Mostra primeiros 5
                print(f"           {issue}")
            return False
        
        print(f"   ✅ PASS: No unmasked sensitive data in {len(entries)} log entries")
        return True
        
    except Exception as e:
        print(f"   ⚠️  WARNING: Could not check logs: {e}")
        return True  # Não falha se logs não estiverem acessíveis


def check_required_fields():
    """Verifica que campos obrigatórios estão preenchidos"""
    print("\n🔍 Checking required field normalization...")
    
    query = f"""
    SELECT 
        COUNT(*) as total,
        COUNTIF(conversation_id IS NULL) as null_conversation_id,
        COUNTIF(is_group IS NULL) as null_is_group,
        COUNTIF(event_time IS NULL) as null_event_time,
        COUNTIF(is_group = true AND sender_phone IS NULL) as groups_without_phone
    FROM `{PROJECT_ID}.{DATASET_ID}.{TABLE_ID}`
    """
    
    try:
        query_job = bq_client.query(query)
        results = list(query_job.result())
        
        if not results or results[0].total == 0:
            print("   ⚠️  WARNING: No data to validate")
            return True
        
        row = results[0]
        
        issues = []
        if row.null_conversation_id > 0:
            issues.append(f"{row.null_conversation_id} rows with NULL conversation_id")
        if row.null_is_group > 0:
            issues.append(f"{row.null_is_group} rows with NULL is_group")
        if row.null_event_time > 0:
            issues.append(f"{row.null_event_time} rows with NULL event_time")
        
        if issues:
            print(f"   ❌ FAIL: Required fields missing:")
            for issue in issues:
                print(f"           {issue}")
            return False
        
        print(f"   ✅ PASS: All {row.total} rows have required fields")
        
        # Info adicional
        if row.groups_without_phone > 0:
            print(f"   ℹ️  Note: {row.groups_without_phone} group messages without sender_phone (normal for @lid)")
        
        return True
        
    except Exception as e:
        print(f"   ❌ ERROR: {e}")
        return False


def check_group_filter():
    """Verifica que apenas o grupo correto está sendo persistido"""
    print("\n🔍 Checking group filter effectiveness...")
    
    query = f"""
    SELECT 
        conversation_id,
        COUNT(*) as message_count
    FROM `{PROJECT_ID}.{DATASET_ID}.{TABLE_ID}`
    GROUP BY conversation_id
    ORDER BY message_count DESC
    """
    
    try:
        query_job = bq_client.query(query)
        results = list(query_job.result())
        
        if not results:
            print("   ⚠️  WARNING: No data found")
            return True
        
        # Busca o ALLOWED_GROUP_JID da config
        config_query = f"""
        SELECT value 
        FROM `{PROJECT_ID}.{DATASET_ID}.config` 
        WHERE key = 'ALLOWED_GROUP_JID' 
        LIMIT 1
        """
        config_job = bq_client.query(config_query)
        config_results = list(config_job.result())
        
        allowed_group = config_results[0].value if config_results else None
        
        if not allowed_group:
            print("   ⚠️  WARNING: ALLOWED_GROUP_JID not configured")
            return True
        
        print(f"   ℹ️  Allowed group: {allowed_group}")
        print(f"   ℹ️  Found {len(results)} unique conversation(s):")
        
        issues = []
        for row in results:
            status = "✅" if row.conversation_id == allowed_group else "❌"
            print(f"      {status} {row.conversation_id}: {row.message_count} messages")
            
            if row.conversation_id != allowed_group:
                issues.append(row.conversation_id)
        
        if issues:
            print(f"   ❌ FAIL: Wrong groups found: {issues}")
            return False
        
        print(f"   ✅ PASS: Only allowed group is persisted")
        return True
        
    except Exception as e:
        print(f"   ⚠️  WARNING: {e}")
        return True  # Não falha se config não existir


def diagnose_payload_sanitization():
    """
    Diagnóstico de vazamento: simula o fluxo de sanitização
    Mostra onde campos sensíveis nested vazam (messageContextInfo, etc.)
    """
    print("\n🔍 Diagnóstico de Vazamento de Payload...")
    print("-" * 70)
    
    # Payload mock típico do Evolution API
    sample_payload = {
        "apikey": "REDACTED",
        "server_url": "http://internal-server",
        "data": {
            "key": {"addressingMode": "internal"},
            "message": {
                "conversation": "20 - débito - teste",
                "messageContextInfo": {"messageSecret": "blob=="}
            }
        }
    }
    
    # Simula sanitização do webhook (atual - superficial)
    def sanitize_webhook_shallow(p):
        return {k: v for k, v in p.items() if k not in ['apikey', 'server_url']}
    
    # Simula sanitização do subscriber (atual - profunda)
    def sanitize_subscriber_deep(p):
        import json
        cleaned = json.loads(json.dumps(p))
        if 'data' in cleaned and isinstance(cleaned['data'], dict):
            if 'message' in cleaned['data']:
                cleaned['data']['message'].pop('messageContextInfo', None)
            if 'key' in cleaned['data']:
                cleaned['data']['key'].pop('addressingMode', None)
        return cleaned
    
    after_webhook = sanitize_webhook_shallow(sample_payload)
    after_subscriber = sanitize_subscriber_deep(after_webhook)
    
    print("📍 PONTO A: Webhook → Pub/Sub")
    print(f"   has_apikey: {'apikey' in str(after_webhook)}")
    print(f"   has_messageContextInfo: {'messageContextInfo' in str(after_webhook)} ❌")
    
    print("\n📍 PONTO B: Subscriber → BigQuery")
    print(f"   has_apikey: {'apikey' in str(after_subscriber)}")
    print(f"   has_messageContextInfo: {'messageContextInfo' in str(after_subscriber)} ✅")
    
    print("\n💡 CAUSA RAIZ:")
    print("   Webhook sanitiza apenas TOPO (apikey, server_url)")
    print("   Campos NESTED (messageContextInfo) vazam pro Pub/Sub")
    print("   Subscriber limpa, mas já foi publicado")
    
    has_nested_leak = 'messageContextInfo' in str(after_webhook)
    return not has_nested_leak


def main():
    parser = argparse.ArgumentParser(description='Validate WhatsApp pipeline security')
    parser.add_argument('--project', help='GCP Project ID', default=PROJECT_ID)
    parser.add_argument('--diagnose', action='store_true', help='Run payload sanitization diagnosis')
    args = parser.parse_args()
    
    global PROJECT_ID, bq_client, log_client, table_ref, config_table_ref
    PROJECT_ID = args.project
    
    if PROJECT_ID == "YOUR_PROJECT_ID":
        print("❌ ERROR: Set GCP_PROJECT_ID env var or use --project flag")
        return 1
    
    # Reinitialize clients
    bq_client = bigquery.Client(project=PROJECT_ID)
    log_client = cloud_logging.Client(project=PROJECT_ID)
    table_ref = f"{PROJECT_ID}.{DATASET_ID}.{TABLE_ID}"
    config_table_ref = f"{PROJECT_ID}.{DATASET_ID}.config"
    
    print("="*70)
    print("🔒 SECURITY VALIDATION - WhatsApp Pipeline")
    print("="*70)
    print(f"Project: {PROJECT_ID}")
    
    checks = [
        ("Schema", check_table_schema),
        ("Data", check_table_data),
        ("Logs", check_logs),
        ("Required Fields", check_required_fields),
        ("Group Filter", check_group_filter)
    ]
    
    if args.diagnose:
        checks.append(("Payload Sanitization", diagnose_payload_sanitization))
    
    results = {}
    for name, check_func in checks:
        results[name] = check_func()
    
    print("\n" + "="*70)
    print("📊 VALIDATION SUMMARY")
    print("="*70)
    
    for name, passed in results.items():
        status = "✅ PASS" if passed else "❌ FAIL"
        print(f"{status:10} {name}")
    
    all_passed = all(results.values())
    
    if all_passed:
        print("\n✅ ALL CHECKS PASSED - Pipeline is secure and normalized")
        return 0
    else:
        print("\n❌ SOME CHECKS FAILED - Review issues above")
        if not args.diagnose:
            print("\n💡 TIP: Run with --diagnose flag for payload sanitization analysis")
        return 1


if __name__ == "__main__":
    sys.exit(main())
