from fastapi import FastAPI, Request
from services.redis import push_to_queue
import uvicorn
from services.catalog_service import load_catalog

app = FastAPI()
@app.on_event("startup")
async def startup():
    # Esto carga los JSON a la RAM una sola vez al prender el servidor
    load_catalog()

@app.post("/chatwoot/webhook")
async def chatwoot_webhook(request: Request):
    """
    Recibe mensajes de Chatwoot y los encola en Redis.
    """
    try:
        data = await request.json()
    except Exception:
        print("[API] ❌ JSON inválido en webhook", flush=True)
        return {"status": "error", "message": "Invalid JSON"}

    print(f"[API] 📩 Webhook recibido: event={data.get('event')} message_type={data.get('message_type')}", flush=True)

    if data.get("message_type") != "incoming":
        print(f"[API] ⏭️  Ignorado (message_type={data.get('message_type')})", flush=True)
        return {"status": "ignored"}

    conversation = data.get("conversation", {})
    messages = conversation.get("messages", [])

    assignee = conversation.get("meta", {}).get("assignee")
    if assignee and assignee.get("id"):
        print(f"[API] 👤 Ignorado — tiene agente asignado: {assignee.get('name')} (id={assignee.get('id')})", flush=True)
        return {"status": "has_assignee"}

    # Extraer datos (reemplaza tu nodo "Cerebro")
    # Assuming the first message in the list is the triggers? 
    # Chatwoot webhooks often send the message object directly as root for 'message_created' events
    # Or as data["content"] if it is a unified payload.
    # The user provided code assumes data["conversation"]["messages"][0] exists. 
    # Let's try to be robust based on standard Chatwoot payloads vs the User's code.
    # User Code: data["conversation"]["messages"][0]["sender"]["phone_number"]
    
    # Validation
    if not messages:
        print(f"[API] ⚠️  Sin messages array. Keys recibidas: {list(data.keys())}", flush=True)
        return {"status": "no_messages"}

    sender = messages[0].get("sender", {})
    phone_number = sender.get("phone_number")

    if not phone_number:
        print(f"[API] ⚠️  Sin phone_number. Sender recibido: {sender}", flush=True)
        return {"status": "no_phone"}

    message = {
        "wa_id": phone_number,
        "account_id": data.get("account", {}).get("id"),
        "conversation_id": conversation.get("id"),
        "message_id": data.get("source_id", ""),
        "content": data.get("content", ""),
        "type": "text"
    }

    attachments = data.get("attachments")
    if attachments and len(attachments) > 0:
        message["type"] = attachments[0].get("file_type", "file")

    print(f"[API] 📨 Encolando → wa_id={phone_number} conv={message['conversation_id']} content={repr(str(message['content'])[:80])}", flush=True)

    try:
        push_to_queue(message["wa_id"], message)
        print(f"[API] ✅ Encolado en Redis OK.", flush=True)
    except Exception as e:
        print(f"[API] ❌ Error Redis: {e}", flush=True)
        return {"status": "redis_error", "message": str(e)}

    return {"status": "queued"}

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000)
