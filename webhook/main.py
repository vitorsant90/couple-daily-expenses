import os
import json
from datetime import datetime
from flask import Flask, request, jsonify
from google.cloud import pubsub_v1
import logging

app = Flask(__name__)
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

PROJECT_ID = os.environ.get("GCP_PROJECT_ID")
TOPIC_ID = "whatsapp-raw-events"

publisher = pubsub_v1.PublisherClient()
topic_path = publisher.topic_path(PROJECT_ID, TOPIC_ID)


def sanitize_payload(payload):
    """
    Remove campos sensíveis do payload (Security/Privacy).
    CRÍTICO: Nunca persistir apikey, server_url, destination, tokens.
    """
    # Lista de campos sensíveis (redação defensiva)
    sensitive_fields = [
        'apikey', 'api_key', 'API_KEY',
        'server_url', 'serverUrl', 'SERVER_URL',
        'destination', 'DESTINATION',
        'token', 'Token', 'TOKEN',
        'authorization', 'Authorization',
        'auth', 'Auth', 'AUTH',
        'password', 'Password', 'PASSWORD',
        'secret', 'Secret', 'SECRET'
    ]
    
    # Remove campos sensíveis do topo do payload
    sanitized = {k: v for k, v in payload.items() if k not in sensitive_fields}
    
    # Remove campos sensíveis aninhados no 'data' se existir
    if 'data' in sanitized and isinstance(sanitized['data'], dict):
        sanitized['data'] = {k: v for k, v in sanitized['data'].items() if k not in sensitive_fields}
    
    return sanitized


def extract_normalized_payload(payload, event_path):
    """
    Extrai campos normalizados do payload Evolution API.
    Foco em messages.upsert com fallbacks robustos.
    """
    received_at = datetime.utcnow().isoformat() + "Z"
    
    # Campos de topo
    event_type = payload.get("event", "unknown")
    instance = payload.get("instance", None)
    date_time = payload.get("date_time", None)
    sender = payload.get("sender", None)
    
    # Data object (Evolution API structure)
    data = payload.get("data", {})
    key = data.get("key", {})
    message = data.get("message", {})
    
    # 1) conversation_id
    conversation_id = key.get("remoteJid", None)
    
    # 2) is_group
    is_group = conversation_id.endswith("@g.us") if conversation_id else False
    
    # 3) sender_jid (sempre sender do topo, ex: 5521...@s.whatsapp.net)
    sender_jid = sender
    
    # 4) sender_phone (extrai apenas se sender_jid termina com @s.whatsapp.net)
    sender_phone = None
    if sender_jid and sender_jid.endswith("@s.whatsapp.net"):
        sender_phone = sender_jid.split("@")[0]
    
    # 5) participant_jid (participante real no grupo, pode ser @lid)
    participant_jid = key.get("participant") if is_group else None
    
    # 6) sender_name
    sender_name = data.get("pushName", None)
    
    # 7) message_id
    message_id = key.get("id", None)
    
    # 8) messageType (para diagnóstico)
    message_type = data.get("messageType", None)
    
    # 9) message_text (prioridade: conversation > extendedTextMessage.text)
    message_text = None
    if message:
        message_text = message.get("conversation")
        if not message_text and "extendedTextMessage" in message:
            message_text = message.get("extendedTextMessage", {}).get("text")
    
    # 10) event_time (prioridade: date_time > messageTimestamp > received_at)
    event_time = None
    if date_time:
        event_time = date_time
    elif data.get("messageTimestamp"):
        try:
            timestamp = int(data.get("messageTimestamp"))
            event_time = datetime.utcfromtimestamp(timestamp).isoformat() + "Z"
        except:
            event_time = received_at
    else:
        event_time = received_at
    
    # Payload normalizado + payload_raw para sanitização posterior
    normalized = {
        "received_at": received_at,
        "event_time": event_time,
        "event_type": event_type,
        "event_path": event_path,
        "instance": instance,
        "conversation_id": conversation_id,
        "is_group": is_group,
        "sender_jid": sender_jid,
        "sender_phone": sender_phone,
        "participant_jid": participant_jid,
        "sender_name": sender_name,
        "message_id": message_id,
        "message_type": message_type,
        "message_text": message_text,
        # payload_raw incluído para sanitização posterior no subscriber
        "payload_raw": payload
    }
    
    return normalized


@app.route("/webhook", methods=["POST"])
@app.route("/webhook/<path:subpath>", methods=["POST"])
def webhook(subpath=None):
    try:
        payload = request.get_json()
        event_path = request.path
        event_type = payload.get("event", "unknown")
        
        # SANITIZAÇÃO (Security/Privacy) - remove campos sensíveis ANTES de processar
        payload_sanitized = sanitize_payload(payload)
        
        # Detecta se havia campos sensíveis (auditoria)
        had_sensitive_data = len(payload) != len(payload_sanitized)
        if had_sensitive_data:
            logger.warning(f"🔒 Sensitive data removed from payload. Event: {event_type}")
        
        # Só extrai campos normalizados para messages.upsert
        if event_type == "messages.upsert":
            try:
                normalized = extract_normalized_payload(payload_sanitized, event_path)
                
                # Log seguro (preview limitado, sem campos sensíveis)
                message_preview = normalized.get("message_text", "")
                if message_preview and len(message_preview) > 100:
                    message_preview = message_preview[:100] + "..."
                
                log_preview = {
                    "event_type": normalized["event_type"],
                    "conversation_id": normalized["conversation_id"],
                    "is_group": normalized["is_group"],
                    "sender_phone": normalized.get("sender_phone"),
                    "message_preview": message_preview
                }
                logger.info("📨 Event received: %s", json.dumps(log_preview, ensure_ascii=False))
                
                # Publica payload normalizado no Pub/Sub
                message_bytes = json.dumps(normalized).encode("utf-8")
                future = publisher.publish(topic_path, message_bytes)
                message_id = future.result()
                
                logger.info(f"Published to Pub/Sub: {message_id}")
                return jsonify({"status": "ok", "message_id": message_id}), 200
                
            except Exception as e:
                logger.warning(f"⚠️ Error extracting normalized payload: {str(e)} - publishing sanitized raw")
                # Fallback: publica payload sanitizado (nunca o original com segredos)
                message_bytes = json.dumps(payload_sanitized).encode("utf-8")
                future = publisher.publish(topic_path, message_bytes)
                message_id = future.result()
                return jsonify({"status": "ok", "message_id": message_id}), 200
        
        else:
            # Para outros eventos (chats-update, contacts-update, etc.), publica payload sanitizado
            logger.info(f"Event received: {event_type} at {event_path} - publishing sanitized")
            message_bytes = json.dumps(payload_sanitized).encode("utf-8")
            
            try:
                future = publisher.publish(topic_path, message_bytes)
                message_id = future.result()
                logger.info(f"Published to Pub/Sub: {message_id}")
            except Exception as pub_error:
                logger.error(f"Pub/Sub error: {str(pub_error)}")
                # Mesmo com erro no Pub/Sub, retorna 200 para evitar retry do Evolution
            
            return jsonify({"status": "ok"}), 200
    
    except Exception as e:
        # NUNCA retorna 500 - sempre aceita o webhook
        logger.error(f"Error processing webhook: {str(e)}")
        return jsonify({"status": "accepted"}), 200


@app.route("/health", methods=["GET"])
def health():
    return jsonify({"status": "healthy"}), 200


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8080))
    app.run(host="0.0.0.0", port=port)
