import httpx
import os
from dotenv import load_dotenv

# Cargamos variables aquí también por seguridad
load_dotenv()

WHATSAPP_TOKEN = os.getenv("WHATSAPP_TOKEN", "mock-token")
CHATWOOT_API_TOKEN = os.getenv("CHATWOOT_API_TOKEN", "mock-cw-token")
CHATWOOT_BASE_URL = os.getenv("CHATWOOT_BASE_URL", "https://app.chatwoot.com")
WHATSAPP_PHONE_ID = os.getenv("PHONE_NUMBER_ID", "")
WHATSAPP_API_VERSION = os.getenv("WHATSAPP_API_VERSION", "v22.0")

# Aseguramos que siempre tenga un valor válido
DNS_VPS_BASE = os.getenv("DNS_VPS_BASE", "https://we-educacion-ejecutiva.site/")

async def send_whatsapp_messages(
    wa_id: str,
    messages: list,
    account_id: str,
    conversation_id: str
):
    """Envía mensajes a WhatsApp y los registra en Chatwoot"""
    print(f"[WA] 📤 Enviando {len(messages)} mensaje(s) a {wa_id} | PHONE_ID={WHATSAPP_PHONE_ID}", flush=True)

    if not WHATSAPP_PHONE_ID:
        print("[WA] ❌ PHONE_NUMBER_ID no está configurado en el .env — abortando envío.", flush=True)
        return

    wa_url = f"https://graph.facebook.com/{WHATSAPP_API_VERSION}/{WHATSAPP_PHONE_ID}/messages"

    async with httpx.AsyncClient() as client:
        for i, msg in enumerate(messages, start=1):
            payload = format_for_whatsapp(msg, wa_id)

            if "image" in payload:
                print(f"[WA] 🖼️  URL imagen: {payload['image'].get('link')}", flush=True)

            try:
                # 1. Enviar a WhatsApp Cloud API
                if WHATSAPP_TOKEN != "mock-token":
                    print(f"[WA] [{i}/{len(messages)}] POST {wa_url} | type={msg.get('type')}", flush=True)
                    response = await client.post(
                        wa_url,
                        json=payload,
                        headers={
                            "Authorization": f"Bearer {WHATSAPP_TOKEN}",
                            "Content-Type": "application/json"
                        }
                    )
                    print(f"[WA] [{i}/{len(messages)}] Meta response: HTTP {response.status_code} | {response.text[:300]}", flush=True)
                else:
                    print(f"[WA] [{i}/{len(messages)}] MOCK — mensaje no enviado (token=mock-token)", flush=True)

                # 2. Registrar en Chatwoot
                if CHATWOOT_API_TOKEN != "mock-cw-token":
                    cw_content = format_for_chatwoot(msg)
                    await client.post(
                        f"{CHATWOOT_BASE_URL}/api/v1/accounts/{account_id}/conversations/{conversation_id}/messages",
                        json={
                            "content": cw_content["content"],
                            "message_type": "outgoing",
                            "private": True
                        },
                        headers={"api_access_token": CHATWOOT_API_TOKEN}
                    )

            except Exception as e:
                print(f"[WA] ❌ Excepción enviando mensaje {i}: {e}", flush=True)

# --- HELPER: FORMAT FOR CHATWOOT ---
def format_for_chatwoot(msg: dict) -> dict:
    """Convierte JSON interno a formato visual para Chatwoot."""
    msg_type = msg.get("type")
    data = msg.get("data", msg)
    
    if msg_type == "text":
        content = data.get("message") or data.get("text") or data.get("body") or ""
        return {"content": content}
        
    elif msg_type == "image":
        # Usamos la función auxiliar para mostrar el link bien formado en Chatwoot también
        url = build_secure_url(data.get('image_url') or data.get('url'))
        content = f"🖼️ [Imagen Enviada]\nCaption: {data.get('caption', '')}\nURL: {url}"
        return {"content": content}
        
    elif msg_type == "document":
        url = build_secure_url(data.get('document_url') or data.get('url'))
        content = f"📄 [Documento Enviado]\nNombre: {data.get('caption', '')}\nURL: {url}"
        return {"content": content}
        
    elif msg_type in ["buttons", "interactive"]:
        header = data.get("header", "")
        body = data.get("body", "")
        buttons = "\n".join([f"- {b['title']}" for b in data.get("buttons", [])])
        content = f"{header}\n{body}\n\n[Botones]:\n{buttons}"
        return {"content": content.strip()}

    #video
    elif msg_type == "video":
        url = build_secure_url(data.get('video_url') or data.get('url'))
        content = f"🎥 [Video Enviado]\nCaption: {data.get('caption', '')}\nURL: {url}"
        return {"content": content}
        
    elif msg_type == "list":
        header = data.get("header", "")
        body = data.get("body", "")
        sections = data.get("sections", [])
        
        # Construir representación de las secciones
        sections_text = ""
        for section in sections:
            sections_text += f"\n\n📂 {section.get('title', 'Sin título')}:\n"
            for row in section.get("rows", []):
                sections_text += f"  • {row.get('title', '')}: {row.get('description', '')}\n"
        
        content = f"{header}\n{body}{sections_text}"
        return {"content": content.strip()}
    
    return {"content": f"[Mensaje tipo {msg_type}]"}

# --- HELPER: CONSTRUCTOR DE URLS SEGURO ---
def build_secure_url(path: str) -> str:
    """Une la base DNS con la ruta del archivo asegurando un solo '/'."""
    if not path: return ""
    if path.startswith("http"): return path # Si ya es URL completa, no tocamos
    
    base = DNS_VPS_BASE.rstrip('/') # Quita el / final si existe
    clean_path = path.lstrip('/')   # Quita el / inicial si existe
    return f"{base}/{clean_path}"

# --- HELPER: FORMAT FOR WHATSAPP ---
def format_for_whatsapp(msg: dict, wa_id: str) -> dict:
    """Convierte JSON interno a Payload de WhatsApp Cloud API."""
    
    to_number = wa_id.replace("+", "").strip()
    base = {"messaging_product": "whatsapp", "to": to_number}

    data = msg.get("data", msg)
    msg_type = msg.get("type")

    # TEXTO
    if msg_type == "text":
        content = data.get("message") or data.get("text") or data.get("body") or ""
        return {**base, "type": "text", "text": {"body": content}}

    # IMAGEN (Usamos build_secure_url)
    if msg_type == "image":
        link = build_secure_url(data.get("image_url") or data.get("url"))
        return {
            **base,
            "type": "image",
            "image": {
                "link": link,
                "caption": data.get("caption", "")
            }
        }

    # DOCUMENTO (Usamos build_secure_url)
    if msg_type == "document":
        link = build_secure_url(data.get("document_url") or data.get("url"))
        payload = {
            **base,
            "type": "document",
            "document": {
                "link": link,
                "caption": "" # Caption vacío usualmente para docs
            }
        }
        # Si hay caption, lo usamos como filename (nombre del archivo que ve el usuario)
        if data.get("caption"):
             payload["document"]["filename"] = data.get("caption")
        return payload

    # INTERACTIVE (BOTONES)
    if msg_type in ["buttons", "interactive"]:
        header_text = data.get("header")
        body_text = data.get("body", "Selecciona una opción")
        footer_text = data.get("footer")
        
        buttons_list = [
            {"type": "reply", "reply": {"id": b["id"], "title": b["title"][:20]}} 
            for b in data.get("buttons", [])
        ]

        interactive_obj = {
            "type": "button",
            "body": {"text": body_text},
            "action": {"buttons": buttons_list}
        }

        if header_text:
            interactive_obj["header"] = {"type": "text", "text": header_text}
        if footer_text:
            interactive_obj["footer"] = {"text": footer_text}

        return {**base, "type": "interactive", "interactive": interactive_obj}

    # LIST (INTERACTIVE TYPE LIST)
    if msg_type == "list":
        header_text = data.get("header")
        body_text = data.get("body", "Selecciona una opción")
        footer_text = data.get("footer")
        button_text = data.get("button_text", "Ver opciones")
        sections = data.get("sections", [])
        
        # Construir el objeto interactive de tipo list
        interactive_obj = {
            "type": "list",
            "body": {"text": body_text},
            "action": {
                "button": button_text,
                "sections": sections
            }
        }
        
        # Header opcional
        if header_text:
            interactive_obj["header"] = {
                "type": "text",
                "text": header_text
            }
        
        # Footer opcional
        if footer_text:
            interactive_obj["footer"] = {"text": footer_text}
        
        return {**base, "type": "interactive", "interactive": interactive_obj}

    #video
    if msg_type == "video":
        link = build_secure_url(data.get("video_url") or data.get("url"))
        return {
            **base,
            "type": "video",
            "video": {
                "link": link,
                "caption": data.get("caption", "")
            }
        }

    print(f"⚠️ Tipo de mensaje desconocido: {msg_type}")
    return base