import os
import json
import base64
from datetime import datetime
from flask import Flask, request, jsonify
from google.cloud import bigquery
import logging

app = Flask(__name__)
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

PROJECT_ID = os.environ.get("GCP_PROJECT_ID")
DATASET_ID = "whatsapp"
TABLE_ID = "messages"
CONFIG_TABLE_ID = "config"

SENTINEL_MESSAGE = "0.00 - crédito - teste grupo correto"

bq_client = bigquery.Client(project=PROJECT_ID)
table_ref = f"{PROJECT_ID}.{DATASET_ID}.{TABLE_ID}"
config_table_ref = f"{PROJECT_ID}.{DATASET_ID}.{CONFIG_TABLE_ID}"

# Cache do allowed_group_jid em memória
_allowed_group_jid_cache = None


def sanitize_payload(payload_raw):
    """
    Remove secrets, URLs internas e blobs do payload antes de persistir.
    NÃO altera lógica, apenas limpa dados desnecessários.
    """
    if not isinstance(payload_raw, dict):
        return payload_raw
    
    # Faz cópia para não modificar original
    cleaned = json.loads(json.dumps(payload_raw))
    
    # Remove campos sensíveis do topo
    fields_to_remove = ['apikey', 'server_url', 'destination']
    for field in fields_to_remove:
        if field in cleaned:
            del cleaned[field]
    
    # Remove campos nested (se existirem)
    if 'data' in cleaned and isinstance(cleaned['data'], dict):
        data = cleaned['data']
        
        # Remove messageContextInfo e addressingMode
        if 'message' in data and isinstance(data['message'], dict):
            if 'messageContextInfo' in data['message']:
                del data['message']['messageContextInfo']
        
        if 'key' in data and isinstance(data['key'], dict):
            if 'addressingMode' in data['key']:
                del data['key']['addressingMode']
    
    return cleaned


def get_allowed_group_jid():
    """
    Recupera o ALLOWED_GROUP_JID do BigQuery (tabela config).
    Usa cache em memória para evitar queries repetidas.
    """
    global _allowed_group_jid_cache
    
    if _allowed_group_jid_cache is not None:
        return _allowed_group_jid_cache
    
    try:
        query = f"""
        SELECT value 
        FROM `{config_table_ref}` 
        WHERE key = 'ALLOWED_GROUP_JID' 
        LIMIT 1
        """
        query_job = bq_client.query(query)
        results = list(query_job.result())
        
        if results:
            _allowed_group_jid_cache = results[0].value
            logger.info(f"Loaded ALLOWED_GROUP_JID from config: {_allowed_group_jid_cache}")
            return _allowed_group_jid_cache
    except Exception as e:
        logger.warning(f"Could not load ALLOWED_GROUP_JID: {e}")
    
    return None


def set_allowed_group_jid(group_jid):
    """
    Persiste o ALLOWED_GROUP_JID no BigQuery e atualiza cache.
    Usa MERGE para evitar duplicatas.
    """
    global _allowed_group_jid_cache
    
    try:
        # Usa MERGE ao invés de INSERT para evitar duplicatas
        merge_query = f"""
        MERGE `{config_table_ref}` AS target
        USING (SELECT 'ALLOWED_GROUP_JID' AS key, '{group_jid}' AS value, CURRENT_TIMESTAMP() AS updated_at) AS source
        ON target.key = source.key
        WHEN MATCHED THEN
            UPDATE SET value = source.value, updated_at = source.updated_at
        WHEN NOT MATCHED THEN
            INSERT (key, value, updated_at) VALUES (source.key, source.value, source.updated_at)
        """
        
        query_job = bq_client.query(merge_query)
        query_job.result()  # Aguarda conclusão
        
        _allowed_group_jid_cache = group_jid
        logger.info(f"✅ Group identified and locked: {group_jid}")
        return True
        
    except Exception as e:
        logger.error(f"❌ Error setting ALLOWED_GROUP_JID: {e}")
        return False


@app.route("/", methods=["POST"])
def pubsub_push():
    """
    Recebe push do Pub/Sub, decodifica e insere no BigQuery.
    Filtra apenas mensagens do grupo correto.
    SEMPRE retorna 200 para evitar retry infinito.
    """
    try:
        envelope = request.get_json()
        if not envelope:
            return jsonify({"status": "ignored"}), 200
        
        # Decodifica mensagem do Pub/Sub
        pubsub_message = envelope.get("message", {})
        if not pubsub_message:
            return jsonify({"status": "ignored"}), 200
        
        # Base64 decode
        data_b64 = pubsub_message.get("data", "")
        data_str = base64.b64decode(data_b64).decode("utf-8")
        payload = json.loads(data_str)
        
        # Detecta formato do evento (normalizado vs raw)
        # Normalizado: event_type (vem do webhook para messages.upsert)
        # Raw: event (outros eventos)
        event_type = payload.get("event_type") or payload.get("event", "unknown")
        
        # Debug logging para diagnóstico
        if event_type == "unknown":
            logger.warning(f"🔴 Unknown event detected. Available keys: {list(payload.keys())}")
            logger.warning(f"🔴 Raw event field: {payload.get('event', 'N/A')}")
            logger.warning(f"🔴 Conversation ID: {payload.get('conversation_id', 'N/A')}")
            logger.warning(f"🔴 Full payload preview: {json.dumps(payload, ensure_ascii=False)[:500]}")
        
        # Filtro 1: Só processa messages.upsert
        if event_type != "messages.upsert":
            logger.info(f"⏭️ {event_type} | IGNORED")
            return jsonify({"status": "ignored", "reason": "not messages.upsert"}), 200
        
        # Extrai campos normalizados do payload
        conversation_id = payload.get("conversation_id")
        message_text = payload.get("message_text")
        is_group = payload.get("is_group", False)
        sender_jid = payload.get("sender_jid")
        sender_phone = payload.get("sender_phone")
        participant_jid = payload.get("participant_jid")
        message_id = payload.get("message_id")
        message_type = payload.get("message_type")
        
        # Busca grupo permitido
        allowed_group_jid = get_allowed_group_jid()
        
        # FASE 1: Descoberta do grupo correto (ONE-TIME)
        if allowed_group_jid is None:
            if message_text == SENTINEL_MESSAGE and is_group:
                # Identificou o grupo correto via sentinela
                if set_allowed_group_jid(conversation_id):
                    # Continua processando esta mensagem sentinela
                    allowed_group_jid = conversation_id
                else:
                    return jsonify({"status": "error", "reason": "failed to set group"}), 200
            else:
                # Ainda não descobriu o grupo - descarta silenciosamente
                return jsonify({"status": "ignored", "reason": "group not identified"}), 200
        
        # FASE 2: Filtro permanente - só aceita mensagens do grupo correto
        if conversation_id != allowed_group_jid:
            return jsonify({"status": "ignored", "reason": "wrong group"}), 200
        
        # Extrai campos para BigQuery
        event_time = payload.get("event_time")
        
        # Se event_time não existir, usa timestamp atual
        if not event_time:
            event_time = datetime.utcnow().isoformat() + "Z"
            logger.warning(f"⚠️ event_time not found in payload, using current time: {event_time}")
        
        sender_name = payload.get("sender_name")
        
        # SANITIZAÇÃO: Remove secrets do payload antes de persistir
        payload_raw_original = payload.get("payload_raw", {})
        payload_raw_sanitized = sanitize_payload(payload_raw_original)
        
        # Serializa payload sanitizado como string JSON (UTF-8)
        payload_raw = json.dumps(payload_raw_sanitized, ensure_ascii=False)
        
        # Log seguro (preview até 80 chars, sem secrets)
        message_preview = message_text[:80] if message_text else None
        if message_preview and message_text and len(message_text) > 80:
            message_preview += "..."
        
        decision = "ACCEPTED"
        logger.info(f"📥 {event_type} | {conversation_id} | {decision} | {message_preview}")
        
        # Prepara row para inserção (campos normalizados + payload sanitizado)
        rows_to_insert = [{
            "event_time": event_time,
            "conversation_id": conversation_id,
            "is_group": is_group,
            "sender_jid": sender_jid,
            "sender_phone": sender_phone,
            "participant_jid": participant_jid,
            "sender_name": sender_name,
            "message_id": message_id,
            "message_type": message_type,
            "message_text": message_text,
            "payload_raw": payload_raw  # Sanitizado (sem apikey, server_url, etc.)
        }]
        
        # Insere no BigQuery
        errors = bq_client.insert_rows_json(table_ref, rows_to_insert)
        
        if errors:
            logger.error(f"❌ BigQuery insert errors: {errors}")
            return jsonify({"status": "error", "errors": str(errors)}), 200
        
        logger.info(f"✅ Inserted: {conversation_id} | {sender_phone or 'unknown'} | {message_id}")
        return jsonify({"status": "ok"}), 200
    
    except Exception as e:
        # NUNCA retorna erro - sempre aceita
        logger.error(f"Error processing message: {str(e)}")
        return jsonify({"status": "error", "message": str(e)}), 200


@app.route("/health", methods=["GET"])
def health():
    return jsonify({"status": "healthy"}), 200


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8080))
    app.run(host="0.0.0.0", port=port)
