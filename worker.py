from traceback import print_tb
import asyncio
from dotenv import load_dotenv
load_dotenv()
from app.graph import chatbot_graph
#set_chatwoot_conversation_label
from services.chatwoot import set_chatwoot_conversation_label, set_chatwoot_conversation_status
from services.redis import get_dirty_user, get_user_queue,  get_session, save_session
from services.whatsapp import send_whatsapp_messages

import os
def get_bot_text_summary(messages: list) -> str:
    """
    Convierte la respuesta compleja de WhatsApp (text, buttons, documents)
    en un resumen de texto legible para el historial del chat.
    """
    summary = []

    if not messages:
        return ""

    for msg in messages:
        msg_type = msg.get("type")
        data = msg.get("data", {})

        # 📝 MENSAJES DE TEXTO
        if msg_type == "text":
            text = data.get("message")
            if text:
                summary.append(text.strip())

        # 📄 DOCUMENTOS
        elif msg_type == "document":
            caption = data.get("caption", "Documento")
            summary.append(f"[Documento enviado: {caption}]")

        # 🔘 BOTONES
        elif msg_type == "buttons":
            header = data.get("header", "")
            body = data.get("body", "")
            buttons = data.get("buttons", [])

            if header:
                summary.append(header)

            if body:
                summary.append(body)

            if buttons:
                opciones = []
                for i, btn in enumerate(buttons, start=1):
                    title = btn.get("title", "Opción")
                    opciones.append(f"{i}. {title}")

                summary.append("Opciones:\n" + "\n".join(opciones))

        # 📌 OTROS TIPOS (por si luego agregas image, video, etc.)
        else:
            summary.append(f"[Mensaje tipo {msg_type}]")

    return " | ".join(summary)

async def process_queue():
    print("🚀 Worker iniciado y escuchando la cola de Redis...", flush=True)

    while True:
        try:
            # 1. Obtener usuario listo (debounce expirado)
            wa_id = get_dirty_user()

            if not wa_id:
                await asyncio.sleep(0.5)
                continue

            print(f"\n{'='*50}", flush=True)
            print(f"📥 [WORKER] Usuario recibido: {wa_id}", flush=True)

            # 2. Obtener mensajes pendientes
            messages = get_user_queue(wa_id)
            if not messages:
                print(f"⚠️  [WORKER] Cola vacía para {wa_id}, saltando.", flush=True)
                continue

            account_id = str(messages[0].get("account_id"))
            conversation_id = str(messages[0].get("conversation_id"))

            print(f"📋 [WORKER] account_id={account_id} conversation_id={conversation_id}", flush=True)
            print(f"📨 [WORKER] {len(messages)} mensaje(s) en cola", flush=True)

            combined_message = "\n---\n".join([str(m.get("content", "")) for m in messages])
            print(f"💬 [WORKER] Mensaje combinado: {repr(combined_message[:120])}", flush=True)

            # 3. Marcar PENDING inmediatamente — el bot tomó el control
            print(f"🔒 [WORKER] Forzando status PENDING antes de invocar el grafo...", flush=True)
            await set_chatwoot_conversation_status(
                account_id=account_id,
                conversation_id=conversation_id,
                status="pending"
            )

            # 4. Invocar el grafo
            try:
                previous_state = get_session(wa_id)
                print(f"🗂️  [WORKER] Estado previo cargado: current_state={previous_state.get('current_state')}", flush=True)

                chat_history = previous_state.get("chat_history", [])
                input_data = {
                    **previous_state,
                    "wa_id": wa_id,
                    "account_id": messages[0].get("account_id"),
                    "conversation_id": messages[0].get("conversation_id"),
                    "user_message": combined_message
                }

                chat_history.append({"role": "user", "content": combined_message})
                chat_history = chat_history[-10:]

                print(f"🤖 [WORKER] Invocando grafo...", flush=True)
                result = await chatbot_graph.ainvoke(input_data)

                bot_response = result.get("final_response", [])
                bot_text = get_bot_text_summary(bot_response)

                updated_history = result.get("chat_history", chat_history)
                updated_history.append({"role": "assistant", "content": bot_text})
                result["chat_history"] = updated_history[-10:]

                print(f"✅ [WORKER] Grafo completado:", flush=True)
                print(f"   current_state  = {result.get('current_state')}", flush=True)
                print(f"   intent         = {result.get('intent')}", flush=True)
                print(f"   detected_entity= {result.get('detected_entity')}", flush=True)
                print(f"   respuesta msgs = {len(bot_response)}", flush=True)

            except Exception as e:
                print(f"❌ [WORKER] Error invocando grafo: {e}", flush=True)
                print_tb(e.__traceback__)
                continue

            # 5. Enviar respuestas a WhatsApp
            print(f"📤 [WORKER] Enviando {len(bot_response)} mensaje(s) a WhatsApp...", flush=True)
            await send_whatsapp_messages(
                wa_id=wa_id,
                messages=bot_response,
                account_id=account_id,
                conversation_id=conversation_id
            )

            # 6. Guardar sesión
            save_session(wa_id, result)
            print(f"💾 [WORKER] Sesión guardada en Redis.", flush=True)

            # 7. Label + status final en Chatwoot
            current_state = result.get("current_state", "")

            if current_state:
                print(f"🏷️  [WORKER] Aplicando label '{current_state.lower()}'...", flush=True)
                await set_chatwoot_conversation_label(
                    account_id=account_id,
                    conversation_id=conversation_id,
                    label=current_state.lower()
                )

            ESTADOS_HUMANO = ("SOPORTE_HUMANO", "DERIVAR_HUMANO", "ESPERANDO_HUMANO", "ESPERANDO_VOUCHER")

            if current_state in ESTADOS_HUMANO:
                print(f"🔓 [WORKER] Derivando a humano ({current_state}) → status OPEN", flush=True)
                await set_chatwoot_conversation_status(
                    account_id=account_id,
                    conversation_id=conversation_id,
                    status="open"
                )
            else:
                # FUERA_DE_HORARIO y todos los demás: el bot sigue siendo responsable
                print(f"🔒 [WORKER] Bot sigue atendiendo ({current_state}) → status PENDING", flush=True)
                await set_chatwoot_conversation_status(
                    account_id=account_id,
                    conversation_id=conversation_id,
                    status="pending"
                )

            print(f"✔️  [WORKER] Ciclo completo para {wa_id}", flush=True)

        except Exception as e:
            print(f"❌ [WORKER] Error en loop principal: {e}", flush=True)
            await asyncio.sleep(1)

if __name__ == "__main__":
    asyncio.run(process_queue())