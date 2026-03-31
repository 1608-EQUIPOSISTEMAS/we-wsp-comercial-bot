"""
test_graph.py - Prueba local del grafo sin Redis ni WhatsApp.
Solo necesitas OPENAI_API_KEY en tu .env

Uso:
    python test_graph.py              → corre el escenario por defecto
    python test_graph.py libre        → modo chat interactivo
    python test_graph.py flujo        → simulación del funnel completo
"""

import asyncio
import sys
import os

from dotenv import load_dotenv
load_dotenv()

from services.catalog_service import load_catalog
from app.graph import chatbot_graph

load_catalog()

# ─────────────────────────────────────────────
# HELPER: invocar el grafo y mostrar resultado
# ─────────────────────────────────────────────
async def chat(mensaje: str, estado_previo: dict = {}, label: str = "") -> dict:
    input_data = {
        **estado_previo,
        "wa_id": "test_local",
        "user_message": mensaje,
        "chat_history": estado_previo.get("chat_history", []),
    }

    result = await chatbot_graph.ainvoke(input_data)

    # Actualizar historial
    history = estado_previo.get("chat_history", [])
    history.append({"role": "user", "content": mensaje})
    history.append({"role": "assistant", "content": _resumen(result.get("final_response", []))})
    result["chat_history"] = history[-10:]

    # Imprimir
    titulo = f" [{label}]" if label else ""
    print(f"\n{'═'*55}")
    print(f"👤 Usuario{titulo}: {mensaje}")
    print(f"📍 Estado:    {result.get('current_state')}")
    print(f"🎯 Intención: {result.get('intent')}")
    print(f"🔎 Entidad:   {result.get('detected_entity')}")
    print(f"{'─'*55}")
    _imprimir_respuesta(result.get("final_response", []))

    return result


def _resumen(messages: list) -> str:
    partes = []
    for msg in messages:
        t = msg.get("type")
        d = msg.get("data", {})
        if t == "text":
            partes.append(d.get("message", "")[:80])
        elif t == "buttons":
            partes.append(f"[botones] {d.get('body','')[:60]}")
        elif t == "list":
            partes.append(f"[lista] {d.get('body','')[:60]}")
    return " | ".join(partes)


def _imprimir_respuesta(messages: list):
    if not messages:
        print("⚠️  Sin respuesta generada")
        return

    for msg in messages:
        t = msg.get("type")
        d = msg.get("data", {})

        if t == "text":
            texto = d.get("message", "")
            # Mostrar solo los primeros 300 chars para no saturar la terminal
            print(f"[TEXT]\n{texto[:300]}{'...' if len(texto) > 300 else ''}")

        elif t == "buttons":
            print(f"[BUTTONS] {d.get('header','')}")
            print(f"  {d.get('body','')[:120]}")
            for btn in d.get("buttons", []):
                print(f"  ▶ {btn['title']}")

        elif t == "list":
            print(f"[LIST] {d.get('body','')[:120]}")
            for sec in d.get("sections", []):
                print(f"  📂 {sec.get('title','')}")
                for row in sec.get("rows", []):
                    print(f"     • {row['id']} → {row.get('description','')}")

        elif t == "image":
            print(f"[IMAGE] {d.get('image_url','')}")

        elif t == "document":
            print(f"[DOC] {d.get('caption','')} → {d.get('document_url','')[:60]}")

        elif t == "video":
            print(f"[VIDEO] {d.get('video_url','')[:60]}")

        print()


# ─────────────────────────────────────────────
# ESCENARIO 1: Flujo completo del funnel
# ─────────────────────────────────────────────
async def test_flujo_completo():
    print("\n" + "█"*55)
    print("  TEST: Flujo completo EXPLORANDO → PAGO")
    print("█"*55)

    s = {}
    s = await chat("hola, tienen cursos de excel?",          s, "exploración")
    s = await chat("quiero info de macros",                  s, "selección curso")
    s = await chat("soy profesional",                        s, "perfil")
    s = await chat("Pago al Contado ✍️",                     s, "modalidad")
    s = await chat("Yape 📲",                                s, "canal pago")


# ─────────────────────────────────────────────
# ESCENARIO 2: Casos borde del classifier
# ─────────────────────────────────────────────
async def test_casos_borde():
    print("\n" + "█"*55)
    print("  TEST: Casos borde / edge cases")
    print("█"*55)

    # Mensaje off-topic
    s = {}
    await chat("qué lindo día hoy", s, "off-topic")

    # Cambio de curso durante el pago
    s2 = {"current_state": "PROCESO_PAGO", "detected_entity": "macros"}
    await chat("mejor dame info de power bi", s2, "cambio curso en pago")

    # Cambio de canal de pago
    s3 = {"current_state": "PROCESO_PAGO", "detected_entity": "yape"}
    await chat("mejor prefiero transferencia", s3, "cambio canal")

    # Corrección de perfil desde proceso pago
    s4 = {"current_state": "PROCESO_PAGO", "detected_entity": "estudiante"}
    await chat("espera, en realidad soy egresado", s4, "corrección perfil")

    # Solicitud de asesor
    s5 = {}
    await chat("quiero hablar con un asesor", s5, "soporte humano")


# ─────────────────────────────────────────────
# ESCENARIO 3: Chat interactivo en terminal
# ─────────────────────────────────────────────
async def test_interactivo():
    print("\n" + "█"*55)
    print("  MODO INTERACTIVO — escribe 'salir' para terminar")
    print("█"*55)

    estado = {}
    while True:
        try:
            msg = input("\n👤 Tú: ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if msg.lower() in ("salir", "exit", "quit"):
            break
        if not msg:
            continue
        estado = await chat(msg, estado)


# ─────────────────────────────────────────────
# ENTRY POINT
# ─────────────────────────────────────────────
if __name__ == "__main__":
    modo = sys.argv[1] if len(sys.argv) > 1 else "flujo"

    if modo == "libre":
        asyncio.run(test_interactivo())
    elif modo == "borde":
        asyncio.run(test_casos_borde())
    else:
        asyncio.run(test_flujo_completo())
