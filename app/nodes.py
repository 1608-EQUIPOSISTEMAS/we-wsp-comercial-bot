from .state import ChatState
from langchain_openai import ChatOpenAI, OpenAIEmbeddings
from langchain_core.messages import SystemMessage, HumanMessage
import json
import re
from datetime import datetime
import pytz
from .data import CURSOS, PRECIOS
from .prompts import CLASSIFIER_PROMPT, FORMATTER_PROMPT, ANALYST_SYSTEM_PROMPT
import os
from services.whatsapp import send_whatsapp_messages
from services.chatwoot import send_chatwoot_message
from pydantic import BaseModel, Field
from dotenv import load_dotenv
load_dotenv()


# ============================================
# HELPER: HORARIO DE ATENCIÓN
# ============================================
def is_business_hours() -> bool:
    """
    Retorna True si es Lunes–Sábado de 09:00 a 19:00 hora Lima.
    """
    lima_tz = pytz.timezone("America/Lima")
    now = datetime.now(lima_tz)
    # weekday(): 0=Lunes … 5=Sábado, 6=Domingo
    if now.weekday() == 6:          # Domingo fuera
        return False
    return 9 <= now.hour < 19
from services.catalog_service import get_product_complete
#search_programs_by_vector
from services.db import search_programs_by_vector

# 👇 AQUÍ ESTÁ EL CAMBIO CLAVE: Importamos todo del nuevo servicio de catálogo
from services.catalog_service import (
    get_program_code, 
    get_product_complete, 
    get_payment_settings
)

# Ensure API key is set...
# Ahora sí leerá la clave real del archivo .env
api_key = os.getenv("OPENAI_API_KEY") 

# Inicializa el modelo de embeddings (el mismo de tu n8n)
embeddings_model = OpenAIEmbeddings(
    model="text-embedding-3-small", 
    api_key=api_key
)


# Validación de seguridad (opcional pero recomendada)
if not api_key or api_key == "dummy-key":
    print("⚠️  ADVERTENCIA: Usando dummy-key. El LLM fallará.")

llm_mini = ChatOpenAI(model="gpt-4o-mini", temperature=0, api_key=api_key)

# ============================================
# NODO 1: CLASIFICADOR (Reemplaza "Router")
# ============================================
def classifier_node(state: ChatState) -> dict:
    """
    Detecta el estado actual y la intención.
    Prioriza REGEX para casos comunes, LLM para casos complejos.
    """
    msg = state["user_message"].lower()
    current = state.get("current_state", "INICIO")
    print(f"[CLASSIFIER] current_state={current} | msg={repr(msg[:80])}", flush=True)

    # ── GUARDIÁN: bot silenciado en estados de espera ───────────────────────
    if current in ("ESPERANDO_HUMANO", "ESPERANDO_VOUCHER"):
        print(f"[CLASSIFIER] Estado {current} — mensaje ignorado, bot silenciado.", flush=True)
        return {"current_state": current, "final_response": []}

    # ── FUERA DE HORARIO: el usuario elige qué hacer ─────────────────────────
    if current == "FUERA_DE_HORARIO":
        if "btn_esperar" in msg or "esperar" in msg:
            print("[CLASSIFIER] btn_esperar → ESPERANDO_HUMANO", flush=True)
            return {"current_state": "ESPERANDO_HUMANO", "final_response": []}

        if "btn_volver" in msg or "seguir" in msg or "bot" in msg:
            estado_recuperado = state.get("estado_previo_handoff") or "EXPLORANDO"
            print(f"[CLASSIFIER] btn_volver → restaurando estado={estado_recuperado}", flush=True)
            return {
                "current_state": estado_recuperado,
                "final_response": [{
                    "type": "text",
                    "data": {
                        "message": "¡Perfecto! Continuamos donde lo dejamos 😊 ¿En qué te puedo ayudar?",
                        "preview_url": False
                    }
                }]
            }
        # Si escribe texto libre estando en FUERA_DE_HORARIO, mantener estado
        return {"current_state": "FUERA_DE_HORARIO", "final_response": []}

    # ── FLUJO NORMAL ─────────────────────────────────────────────────────────
    if current == "MODALIDAD_PAGO":
        if "yape" in msg or "plin" in msg:
            return {"current_state": "PROCESO_PAGO", "intent": "SOLICITAR_CUENTAS", "detected_entity": "yape"}
        if  "cci" in msg or "bcp" in msg or "transferencia" in msg:
            return {"current_state": "PROCESO_PAGO", "intent": "SOLICITAR_CUENTAS", "detected_entity": "bcp"}
        if "web" in msg or "link" in msg:
            return {"current_state": "PROCESO_PAGO", "intent": "SOLICITAR_CUENTAS", "detected_entity": "web"}

    if current == "PERFIL":

        if "contado" in msg:
            return {"current_state": "MODALIDAD_PAGO", "intent": "ELEGIR_MODALIDAD", "detected_entity": "contado"}
        if "cuota" in msg:
            return {"current_state": "MODALIDAD_PAGO", "intent": "ELEGIR_MODALIDAD", "detected_entity": "cuotas"}
    
    if current == "CURSO_SELECCIONADO":
        if "estudiante" in msg:
            return {"current_state": "PERFIL", "intent": "DEFINIR_PERFIL", "detected_entity": "estudiante"}
        if "profesional" in msg or "egresado" in msg:
            print("Detected professional profile")
            
            return {"current_state": "PERFIL", "intent": "DEFINIR_PERFIL", "detected_entity": "profesional"}
        
    # 4. Detección rápida de programa (info/información + nombre)
    # Guarda: no interferir si el usuario ya está avanzado en el funnel
    msg_lower = msg.lower()
    if current not in ("PERFIL", "MODALIDAD_PAGO", "PROCESO_PAGO"):
        if re.search(r'\b(info|información|quiero)\b', msg_lower):
            return {
                "current_state": "CURSO_SELECCIONADO",
                "detected_entity": None,
                "intent": "ELEGIR_CURSO"
            }
        # for curso in CURSOS:
        #     print(curso)
        #     if curso["nombre"].lower() in msg_lower:
        #         return {
        #             "current_state": "CURSO_SELECCIONADO",
        #             "detected_entity": curso["codigo"],
        #             "intent": "ELEGIR_CURSO"
        #         }

    # 🤖 SI NO HAY MATCH: Usamos LLM (más lento pero inteligente)
    # Note: In production, handle OpenAI errors gracefully
    history_str = ""
    raw_history = state.get("chat_history", [])

    for hist_msg in raw_history:
        role = "Usuario" if hist_msg["role"] == "user" else "Asistente"
        history_str += f"{role}: {hist_msg['content']}\n"

    try:

        #print human messasge
        print(f"Classifier LLM Input: chat_history:  { history_str }\nestado_anterior: { state.get('current_state') }\nuser_message: { state.get('user_message') }")
        
          

        response = llm_mini.invoke([
            SystemMessage(content=CLASSIFIER_PROMPT),
            HumanMessage(content=f"""chat_history:  { history_str }
estado_anterior: { state.get("current_state") }
user_message: { state.get("user_message") }""")
        ])
        
        print(f"LLM Response: {response.content}")
        

        data = json.loads(response.content)
        return {
            "current_state": data.get("estado_actual"),
            "detected_entity": data.get("entidad_detectada"),
            "intent": data.get("intencion_usuario")
        }
    except Exception as e:
        print(f"LLM Error or JSON Parse Error: {e}")
        # Build a safe fallback or return current state to avoid crashing
        return {"current_state": "OFF_TOPIC", "detected_entity": None, "intent": "UNKNOWN"}


def format_whatsapp_messages(row: dict) -> list:
    """
    Convierte la fila de DB en mensajes visuales de WhatsApp.
    Versión 2.0 (Réplica de lógica JS para n8n/Node).
    """
    
    # --- 1. EXTRACCIÓN SEGURA (DEFAULTS) ---
    nombre = row.get('program_name') or "Programa Ejecutivo"
    tipo_programa = row.get('type_program') or "Programa"
    modalidad_programa = row.get('modality_program') or "Virtual"

    # URLs
    presentation_url = row.get('presentation_url')
    syllabus_url = row.get('sillabus_url') # Nota: Manteniendo key del JS
    brochure_url = row.get('brochure_url')
    certificate_url = row.get('example_certification_url')

    # Textos base
    presentation = row.get('presentation') or f"Hola! 👋 Gracias por tu interés en el programa *{nombre}*. Aquí tienes toda la información que necesitas."
    
    default_benefits = f"✅ Clases del {tipo_programa}\n✅ Metodología 100% práctica\n✅ Docentes expertos en el rubro"
    benefits = row.get('benefits') or default_benefits

    # Texto Web (Solo si es Online y existe link)
    link = row.get('link')
    website_text = None
    if link and modalidad_programa == 'Online':
        website_text = f"🌐 ¡Visítanos en nuestra *web* y conócenos más!\n{link}"

    # --- PARSEO DE EDICIONES (Horarios) ---
    editions = row.get('editions', [])
    if isinstance(editions, str):
        try:
            editions = json.loads(editions)
        except:
            editions = []
    
    # Asegurarse que sea lista y filtrar nulos o sin fecha de inicio
    if not isinstance(editions, list):
        editions = []
    
    editions = [e for e in editions if e and e.get('start_date')]

    # --- HELPER: ChunkText (Interno) ---
    def chunk_text(message, header=""):
        MAX_LEN = 980
        out = []
        current = header if header else ""
        blocks = message.split("\n\n")
        
        for b in blocks:
            # Calcular longitud tentativa: actual + salto + bloque
            added_len = len(b) + (2 if current else 0)
            
            if len(current) + added_len > MAX_LEN:
                if current:
                    out.append({"type": "text", "data": {"message": current, "preview_url": False}})
                current = f"{header}\n\n{b}" if header else b
            else:
                current = f"{current}\n\n{b}" if current else b
        
        if current:
            out.append({"type": "text", "data": {"message": current, "preview_url": False}})
        return out

    # --- 2. CONSTRUCCIÓN DE MENSAJES VISUALES ---
    mensajes = []

    # A. Bloque de Bienvenida y Materiales
    mensajes.append({
        "type": "text", 
        "data": {"message": presentation, "preview_url": False}
    })

    if presentation_url:
        mensajes.append({
            "type": "image", 
            "data": {"image_url": presentation_url, "caption": ""}
        })

    mensajes.append({
        "type": "text", 
        "data": {"message": benefits, "preview_url": False}
    })

    if website_text:
        mensajes.append({
            "type": "text", 
            "data": {"message": website_text, "preview_url": True}
        })

    # B. Brochure y Temario
    if brochure_url:
        mensajes.append({
            "type": "document", 
            "data": {"document_url": brochure_url, "caption": f"BROCHURE {nombre}.pdf"}
        })

    if syllabus_url:
        mensajes.append({
            "type": "image", 
            "data": {"image_url": syllabus_url, "caption": "Temario del Programa"}
        })

    if certificate_url:
        mensajes.append({
            "type": "image", 
            "data": {"image_url": certificate_url, "caption": "Modelo de Certificado que obtendrás 🎓"}
        })

    # C. Horarios (Ediciones)
    if editions:
        cuerpo = "🔵 *HORARIOS DISPONIBLES*"
        
        for idx, ed in enumerate(editions):
            cuerpo += f"\n\n*Opción {idx + 1}*"
            cuerpo += f"\n🔹 *Inicio:* {ed.get('start_date')}"
            cuerpo += f"\n🔹 *Fin:* {ed.get('end_date')}"
            # .strip() para limpiar espacios si schedule viene sucio
            schedule = ed.get('schedule', 'Por definir')
            cuerpo += f"\n🔹 *Horario:* {schedule.strip() if schedule else 'Por definir'}"
            cuerpo += f"\n🔹 *Duración:* {ed.get('sessions', 'N/A')} sesiones"
        
        # Footer según modalidad
        if modalidad_programa != 'Presencial':
            cuerpo += "\n\nClases 100% EN VIVO vía Teams 🔴\n\n🔵 ¿Horario complicado? Tenemos FLEXIBILIDAD Horaria para ti ⏱️"
        else:
            cuerpo += "\n\nClases 100% PRESENCIAL 🔴\n\n📍 Lugar: Av. Javier Prado Este 123, San Isidro"
            
        # Agregamos los chunks al array principal
        mensajes.extend(chunk_text(cuerpo))

    # D. Botones de Selección de Perfil (Cierre)
    mensajes.append({
        "type": "buttons",
        "data": {
            "header": "Continuemos 🎯",
            "body": "🚨 *Para asesorarte y brindarte la INVERSIÓN (con el descuento que te corresponde), por favor indícame tu perfil:*",
            "buttons": [
                {"id": "perfil_egresado", "title": "Soy Egresado"},
                {"id": "perfil_estudiante", "title": "Soy Estudiante"},
                {"id": "perfil_convenio", "title": "Convenio W|E"}
            ],
            "footer": "Educación Ejecutiva que transforma"
        }
    })

    return mensajes
# En nodes.py

def course_analyst_node(state: ChatState) -> dict:
    print("--- COURSE ANALYST RAG NODE ---")
    user_msg = state["user_message"]
    
    # 1. Búsqueda Vectorial (Lo que hacía el nodo Postgres y OpenAI Embeddings en n8n)
    results = search_programs_by_vector(user_msg)

    print(f"Vector search results: {results}")
    
    
    # 2. Formatear Contexto (Igual que el nodo 'Code in JavaScript' de n8n)
    contexto_txt = ""
    if not results:
        contexto_txt = "No se encontró información relevante en la base de datos."
    else:
        contexto_txt = "Información Relevante Encontrada:\n\n"
        for curso in results:
            contexto_txt += f"--- PROGRAMA ---\n"
            contexto_txt += f"Nombre: {curso['program_name']}\n"
            contexto_txt += f"Codigo: {curso['version_code']}\n"
            contexto_txt += f"Tipo: {curso.get('tipo', 'No especificado')}\n"
            contexto_txt += f"Categoría: {curso.get('categoria', 'No especificado')}\n"
            contexto_txt += f"Modalidad: {curso.get('modalidad', 'No especificada')}\n\n"


    print(f"Analyst LLM Input: user_message: {user_msg}\ncontexto_rag: {contexto_txt}\nuser_entity_detection: {state.get('detected_entity')}\nuser_intention: {state.get('intent')}")
    
    # 3. Invocar al LLM Analista (Nodo 'Analista de Cursos' en n8n)
    print("Analizando con LLM...")


    response = llm_mini.invoke([
        SystemMessage(content=ANALYST_SYSTEM_PROMPT),
        HumanMessage(content=f"""user_message: {user_msg}
contexto_rag: {contexto_txt}
user_entity_detection: {state.get('detected_entity')}
user_intention: {state.get('intent')}""")

    ])
    
    try:
        # Limpieza básica por si el LLM mete markdown
        content = response.content.replace("```json", "").replace("```", "").strip()
        decision = json.loads(content)

        print(f"Analyst LLM Decision: {decision}")
        
        # Extraer las propiedades del JSON
        message = decision.get("message", "")
        data_type = decision.get("data_type")
        data = decision.get("data", [])
        
        # --- CASO 1: NO HAY PROGRAMAS ---
        if data_type == "program_details" and not data:
            return {
                "current_state": "NO_ENCONTRADO",
                "final_response": [{
                    "type": "text", 
                    "data": {
                        "message": message or "No encontramos programas relacionados con tu búsqueda."
                    }
                }]
            }
        
        # --- CASO 2: HAY PROGRAMAS - CREAR LIST AGRUPADA POR CATEGORÍA ---
        if data_type == "program_details" and data:
            
            # Agrupar programas por categoría
            sections = {}

            print(f"Programas encontrados: {data}")
            
            for programa in data:
                categoria = programa.get("Categoría", "Sin Categoría")
                codigo = programa.get("Codigo", "")
                nombre = programa.get("Nombre", "")
                tipo = programa.get("Tipo", "")
                modalidad = programa.get("Modalidad", "")
                
                # Crear la categoría si no existe
                if categoria not in sections:
                    sections[categoria] = {
                        "title": categoria,
                        "rows": []
                    }
                
                # Agregar el programa a su categoría
                sections[categoria]["rows"].append({
                    "id": codigo,
                    "title": codigo,
                    "description": f"{nombre} ({tipo} - {modalidad})"
                })
            
            # Convertir el diccionario de secciones en array
            sections_array = list(sections.values())

            print(f"Sections array: {sections_array}")
            
            
            # Construir la estructura final tipo LIST
            respuesta = [{
                "type": "list",
                "data": {
                    "header": "Programas Disponibles",
                    "body": message,
                    "button_text": "Ver Programas",
                    "sections": sections_array
                }
            }]

            print(f"Final response for list: {respuesta}")
            
            
            return {
                "current_state": "EXPLORANDO",
                "final_response": respuesta
            }
        
        # --- CASO 3: RESPUESTA INESPERADA ---
        else:
            return {
                "current_state": "ERROR",
                "final_response": [{
                    "type": "text",
                    "data": {
                        "message": "Ocurrió un error procesando tu consulta. Por favor, intenta de nuevo."
                    }
                }]
            }

    except json.JSONDecodeError as e:
        print(f"Error parsing JSON from LLM: {e}")
        return {
            "current_state": "ERROR",
            "final_response": [{
                "type": "text",
                "data": {
                    "message": "Error procesando la respuesta. Intenta reformular tu consulta."
                }
            }]
        }
    except Exception as e:
        print(f"Error inesperado: {e}")
        return {
            "current_state": "ERROR",
            "final_response": [{
                "type": "text",
                "data": {
                    "message": "Ocurrió un error. Por favor, contacta con soporte."
                }
            }]
        }
# ============================================
# NODO INFO PROGRAMA (OPTIMIZADO CON CACHÉ)
# ============================================
def program_info_node(state: ChatState) -> dict:
    """Nodo principal de información del programa."""
    print("--- PROGRAM INFO NODE (CACHE) ---")
    
    user_msg = state["user_message"]
    detected_entity = state.get("detected_entity")
    
    search_input = detected_entity if detected_entity else user_msg
    
    # 1. Búsqueda Inteligente (Usa el caché RAM, ya no SQL)
    version_code = get_program_code(search_input)
    
    # 2. Validación
    if not version_code:
        return {
            "current_state": "NO_ENCONTRADO",
            "final_response": [ # Ajusté keys para consistencia
                {"type": "text", "data": {"message": "Ups, no encontré ese programa. ¿Podrías escribir el nombre exacto?"}}
            ]
        }
    
    # 3. Obtener Datos Completos (Producto + Finanzas + Campaña)
    # Por defecto asumimos Soles (False). Si tuvieras lógica de país, pásala aquí.
    full_data = get_product_complete(version_code, is_usd=False)
    
    if not full_data:
        return {"current_state": "ERROR_DB", "final_response": [{"type": "text", "data": {"message": "Error técnico consultando datos."}}]}
        
    # Extraemos la parte "program" para el formateador visual
    row_program = full_data["program"]
    
    # 4. Formateo Visual (WhatsApp)
    response_messages = format_whatsapp_messages(row_program)
    
    # 5. Guardar en Sesión
    # MAGIA: Como get_product_complete ya devuelve { "program": ..., "finances": ... }
    # lo guardamos directo. ¡Mucho más limpio!
    return {
        "current_state": "CURSO_SELECCIONADO",
        "intent": "presentar_pack_y_preguntar_perfil",
        "detected_entity": version_code, # Guardamos el código oficial
        "final_response": response_messages,
        "session_data": full_data # Guardamos todo el objeto JSON optimizado
    }


# ============================================
# NODO PERFIL (ADAPTADO A NUEVA ESTRUCTURA)
# ============================================
def perfil_node(state: ChatState) -> dict:
    """
    Procesa la selección del perfil, muestra precios del JSON cacheado.
    """
    print("--- PERFIL NODE ---")
    
    # 1. Recuperar datos
    session_data = state.get("session_data", {})
    # Ahora accedemos directo a la estructura limpia
    finances = session_data.get("finances", {}) 
    program_info = session_data.get("program", {})
    
    selection_id = state.get("detected_entity", "")
    
    # 2. Selección de Perfil
    profile_key = "profesional" # Default
    profile_text = ""
    
    if "estudiante" in selection_id or "convenio" in selection_id:
        profile_key = "estudiante"
        profile_text = program_info.get('profile_student', '')
    elif "profesional" in selection_id:
        profile_key = "profesional"
        profile_text = program_info.get('profile_professional', '')

    # Datos específicos del perfil (Ya vienen limpios desde el servicio)
    data_prices = finances.get(profile_key, {}) # Ej: { precio_lista: 1200, contado: {...} }
    campaign = finances.get("campaign", {})
    incentivo = finances.get("incentivo", {})
    
    # Variables auxiliares
    symbol = "S/" 
    precio_lista = data_prices.get("precio_lista", "0")
    
    # Nota: El servicio devuelve objetos, no strings JSON, así que accedemos directo
    op_contado = data_prices.get("contado") 
    op_cuotas = data_prices.get("cuotas") 
    modality_program = program_info.get("modality_program", "Online")

    mensajes = []

    # --- A. CONFIRMACIÓN ---
    mensajes.append({
        "type": "text",
        "data": { "message": profile_text or f"Perfil {profile_key} seleccionado.", "preview_url": False }
    })

    # --- B. PRECIOS ---
    if op_contado or op_cuotas:
        camp_nombre = campaign.get('nombre', 'Campaña Exclusiva')
        camp_fin = campaign.get('fin', 'fin de mes')
        
        txt_precios = f"*Hasta el {camp_fin} por {camp_nombre}*\n\n"
        txt_precios += "Opciones de pago:\n"

        # Contado
        if op_contado:
            label = f" {op_contado['label']}" if op_contado.get('label') else ""
            dcto = int(op_contado['discount']) if op_contado.get('discount') else 0
            dcto_txt = f"🔥 {dcto}% Dcto >" if dcto > 0 else ""
            precio_final = op_contado.get('precio_final', 0)
            ahorro = op_contado.get('ahorro', 0)
            
            txt_precios += f"1️⃣ *Al Contado*{label}\n"
            txt_precios += f"{dcto_txt} {symbol} {int(precio_final)} ~(Normal {symbol} {int(precio_lista)})~\n"
            if ahorro > 0:
                 txt_precios += f"✅ Ahorras: {symbol} {int(ahorro)}\n"
            txt_precios += "\n"

        # Cuotas
        if op_cuotas:
            dcto = int(op_cuotas['discount']) if op_cuotas.get('discount') else 0
            dcto_txt = f" {dcto}% Dcto >" if dcto > 0 else ""
            precio_final = op_cuotas.get('precio_final', 0)
            reserva = op_cuotas.get('precio_reserva', 0)

            txt_precios += f"2️⃣ *En Cuotas sin Intereses*\n"
            txt_precios += f"{dcto_txt} {symbol} {int(precio_final)} ~(Normal {symbol} {int(precio_lista)})~\n"
            txt_precios += f"💳 *Reserva con: {symbol} {int(reserva)}*\n"

        txt_precios += "\n*La inversión incluye el CERTIFICADO* 📚"

        mensajes.append({
            "type": "text",
            "data": { "message": txt_precios, "preview_url": False }
        })

    # --- C. INCENTIVOS ---
    if incentivo and incentivo.get("descripcion"):
        desc = incentivo.get("descripcion")
        fecha = incentivo.get("fecha_evento", "")
        condicion = incentivo.get("condicion", "")
        
        txt_inc = f"🎁 *Por tu Inscripción en Programas {modality_program}*\n\n"
        txt_inc += f"Estás participando del *{desc}* \n\n"
        if fecha: txt_inc += f"📅 *Fecha de Sorteo:* {fecha}\n\n"
        if condicion: txt_inc += f"{condicion}\n"

        mensajes.append({
            "type": "text",
            "data": { "message": txt_inc, "preview_url": False }
        })

    # --- D. BOTONES ---
    mensajes.append({
        "type": "buttons",
        "data": {
            "body": "Dime, *¿Con qué opción deseas proceder?* 📚",
            "buttons": [
                { "id": "btn_contado", "title": "Pago al Contado ✍️" },
                { "id": "btn_cuotas", "title": "Pago en Cuotas ✍️" },
                { "id": "btn_asesoria", "title": "Hablar con Asesor ☎️" }
            ]
        }
    })

    return {
        "current_state": "PERFIL",
        "perfil_seleccionado": profile_key,
        "final_response": mensajes
    }

def proceso_pago_node(state: ChatState) -> dict:
    """
    Entrega la información de pago (Cuenta, QR o Link)
    basado en la elección del usuario (Yape, Transferencia, Web),
    usando la configuración cargada en memoria (Caché).
    """
    print("--- PROCESO PAGO NODE ---")
    
    # 1. Obtener inputs de la sesión y el estado
    session_data = state.get("session_data", {})
    program_info = session_data.get("program", {})
    
    # Detectamos la intención (ej: "btn_yape", "yape", "bcp", "transferencia", "web")
    tipo_pago = state.get("detected_entity", "web").lower()
    
    # 2. Cargar configuración desde el CACHÉ (Ya no hace query SQL)
    config = get_payment_settings()
    
    mensajes = []

    # ====================================================
    # CASO 1: YAPE (Imagen QR + Texto Número)
    # ====================================================
    if "yape" in tipo_pago or "plin" in tipo_pago:
        # Extraemos datos del config cacheado
        yape_data = config.get('PAY_YAPE_NUMBER', {})
        yape_number = yape_data.get('val', '')
        yape_titular = yape_data.get('extra', '')
        
        qr_data = config.get('PAY_YAPE_QR_URL', {})
        qr_url = qr_data.get('val', '')

        caption_yape = f"*Perfecto* ✨\n\nTe envío el número de Yape y Código QR 👇\n\n📲 *{yape_number}* // {yape_titular}"

        # 1.1 Imagen del QR (Si existe URL)
        if qr_url:
            mensajes.append({
                "type": "image",
                "data": {
                    "image_url": qr_url,
                    "caption": caption_yape
                }
            })
        else:
            # Fallback solo texto si no hay imagen configurada
            mensajes.append({
                "type": "text", 
                "data": {"message": caption_yape, "preview_url": False}
            })

        # 1.2 Instrucciones de confirmación
        datos_req = (
            "*Bríndame por favor, los siguientes datos*:\n\n"
            "🔹 DNI o CÉDULA:\n🔹 Nombre completo:\n🔹 Número de Celular:\n"
            "🔹 Correo (Gmail):\n🔹 Foto de Voucher:\n\n"
            "Y listo! 🌟 Cuando realices el pago y envío de tus datos, me avisas."
        )
        mensajes.append({"type": "text", "data": {"message": datos_req, "preview_url": False}})

    # ====================================================
    # CASO 2: TRANSFERENCIA BANCARIA (Solo Texto)
    # ====================================================
    elif "bcp" in tipo_pago or "transferencia" in tipo_pago or "bancos" in tipo_pago:
        # Lógica de negocio: Cuentas diferentes para Cursos vs Diplomas
        # (Esto replíca tu lógica original de SQL)
        is_course = program_info.get('type_program') == 'Curso'
        
        if is_course:
            # Datos para Cursos
            cta_data = config.get('PAY_COURSE_ACCOUNT', {})
            titular_data = config.get('PAY_BANK_COURSE_HOLDER', {})
        else:
            # Datos para Diplomas/Packs
            cta_data = config.get('PAY_NO_COURSE_ACCOUNT', {})
            titular_data = config.get('PAY_BANK_NO_COURSE_HOLDER', {})

        bcp_cta = cta_data.get('val', 'Consultar')
        bcp_cci = cta_data.get('extra', 'Consultar')
        titular = titular_data.get('val', 'WE Educación Ejecutiva')

        txt_banco = (
            f"👉 ¡Excelente! Te comparto los datos de nuestra cuenta para que realices la transferencia:\n\n"
            f"🏛️ *Banco: BCP*\nNúmero de cuenta: {bcp_cta}\n\n"
            f"y desde *otros Bancos*, puedes transferir a esta cuenta:\n"
            f"CCI: {bcp_cci}\n\n*Titular*: {titular}"
        )
        mensajes.append({"type": "text", "data": {"message": txt_banco, "preview_url": False}})

        # Instrucciones de confirmación (ligeramente diferentes a Yape)
        datos_req = (
            "*Bríndame por favor, los siguientes datos*:\n\n"
            "🔹 DNI o CÉDULA:\n🔹 Nombre completo:\n🔹 Fecha de Inicio:\n"
            "🔹 Correo (Gmail):\n🔹 Foto de Voucher:\n\n"
            "Y listo! 🌟 Cuando realices el pago y envío de tus datos, me avisas."
        )
        mensajes.append({"type": "text", "data": {"message": datos_req, "preview_url": False}})

    # ====================================================
    # CASO 3: WEB / TARJETA (Texto con Link + Video)
    # ====================================================
    else: # Default: web / tarjeta
        # El link específico del producto viene de la sesión
        web_link = program_info.get('link') or 'https://we-educacion.com'
        
        # URL del video instructivo (viene del config global)
        video_data = config.get('PAY_VIDEO_URL', {})
        video_url = video_data.get('val', '')

        txt_web = (
            f"👉 “Perfecto, puedes hacer tu pago de manera rápida y 100% segura a través de nuestra web:\n\n"
            f"🔗 {web_link}\n\n"
            f"💡 Ventaja: El pago se confirma al instante, tu matrícula queda asegurada y podrás acceder a tus cursos online gratuitos en el Campus Virtual W|E⚡”\n\n"
            f"🚨Revisa los pasos del video 👇🏻 e inscribete en menos de 1 minuto, fácil, rápido y seguro"
        )
        # Enviamos con preview_url=True para que se vea la miniatura de la web
        mensajes.append({"type": "text", "data": {"message": txt_web, "preview_url": True}})

        if video_url:
            mensajes.append({
                "type": "video", 
                "data": {
                    "video_url": video_url, 
                    "caption": "Video Instructivo"
                }
            })

    # 3. Datos de pago enviados — pasamos el relevo al humano para confirmar el voucher
    return {
        "current_state": "ESPERANDO_VOUCHER",
        "final_response": mensajes
    }


def fallback_node(state: ChatState) -> dict:
    """
    Nodo para intenciones sin ruta específica:
    SOPORTE_HUMANO, OFF_TOPIC, POST_VENTA, INSTITUCIONAL.
    """
    current = state.get("current_state")

    if current == "SOPORTE_HUMANO":
        # Guardamos dónde estaba antes de pedir el asesor
        estado_anterior = state.get("current_state")  # será SOPORTE_HUMANO, pero
        # el estado real de donde venía está en el historial; usamos el previo guardado
        # o el penúltimo estado inferible. Lo más confiable es guardar el estado
        # ANTES de que el classifier lo cambiara a SOPORTE_HUMANO.
        # Como el classifier ya sobreescribió current_state, usamos estado_previo_handoff
        # si ya existía, si no usamos EXPLORANDO como fallback seguro.
        estado_para_guardar = state.get("estado_previo_handoff") or "EXPLORANDO"

        if is_business_hours():
            print("[FALLBACK] SOPORTE_HUMANO — dentro de horario → ESPERANDO_HUMANO", flush=True)
            return {
                "current_state": "ESPERANDO_HUMANO",
                "estado_previo_handoff": estado_para_guardar,
                "final_response": [{
                    "type": "text",
                    "data": {
                        "message": (
                            "¡Claro! 👨‍💼 En este momento nuestros asesores están disponibles.\n\n"
                            "Te transfiero ahora mismo. Por favor espera un momento. ⏳"
                        ),
                        "preview_url": False
                    }
                }]
            }
        else:
            print("[FALLBACK] SOPORTE_HUMANO — fuera de horario → FUERA_DE_HORARIO", flush=True)
            return {
                "current_state": "FUERA_DE_HORARIO",
                "estado_previo_handoff": estado_para_guardar,
                "final_response": [
                    {
                        "type": "text",
                        "data": {
                            "message": (
                                "Gracias por comunicarte con *WE Educación Ejecutiva* 😊\n\n"
                                "En este momento nuestros asesores no están disponibles.\n"
                                "🕐 *Horario de atención:* Lunes a Sábado de 9:00 am a 7:00 pm (hora Lima).\n\n"
                                "¿Qué prefieres hacer?"
                            ),
                            "preview_url": False
                        }
                    },
                    {
                        "type": "buttons",
                        "data": {
                            "body": "Elige una opción:",
                            "buttons": [
                                {"id": "btn_esperar", "title": "Esperar a mañana ⏳"},
                                {"id": "btn_volver",  "title": "Seguir con el bot 🤖"}
                            ]
                        }
                    }
                ]
            }

    if current == "OFF_TOPIC":
        return {
            "current_state": "OFF_TOPIC",
            "final_response": [{
                "type": "text",
                "data": {
                    "message": (
                        "Hola 😊 Soy el asistente virtual de *WE Educación Ejecutiva*. "
                        "Estoy aquí para ayudarte con información sobre nuestros programas ejecutivos.\n\n"
                        "¿Sobre qué programa o curso deseas información?"
                    ),
                    "preview_url": False
                }
            }]
        }

    # POST_VENTA e INSTITUCIONAL
    return {
        "current_state": current,
        "final_response": [{
            "type": "text",
            "data": {
                "message": (
                    "Gracias por tu mensaje 👋 Lo hemos registrado y un miembro de "
                    "nuestro equipo se pondrá en contacto contigo a la brevedad. 📩"
                ),
                "preview_url": False
            }
        }]
    }


def modalidad_pago_node(state: ChatState) -> dict:
    """
    Pregunta por el canal de pago (Yape, Banco, Web) 
    después de que el usuario eligió Contado o Cuotas.
    """
    print("--- MODALIDAD PAGO NODE ---")
    
    # Recuperamos la selección anterior (del nodo perfil_node)
    # Puede ser: 'btn_contado', 'btn_cuotas', 'contado', 'cuotas', o 'btn_asesoria'
    previous_selection = state.get("detected_entity", "").lower()
    
    mensajes = []

    # CASO ESPECIAL: Si pidieron asesor en el paso anterior
    if "asesor" in previous_selection:
        if is_business_hours():
            print("[MODALIDAD_PAGO] Asesor solicitado — dentro de horario → ESPERANDO_HUMANO", flush=True)
            return {
                "current_state": "ESPERANDO_HUMANO",
                "estado_previo_handoff": "PERFIL",
                "final_response": [{
                    "type": "text",
                    "data": {
                        "message": (
                            "¡Claro! 👨‍💼 Nuestros asesores están disponibles ahora mismo.\n\n"
                            "Te transfiero en este momento. Por favor espera un momento. ⏳"
                        ),
                        "preview_url": False
                    }
                }]
            }
        else:
            print("[MODALIDAD_PAGO] Asesor solicitado — fuera de horario → FUERA_DE_HORARIO", flush=True)
            return {
                "current_state": "FUERA_DE_HORARIO",
                "estado_previo_handoff": "PERFIL",
                "final_response": [
                    {
                        "type": "text",
                        "data": {
                            "message": (
                                "Gracias por comunicarte con *WE Educación Ejecutiva* 😊\n\n"
                                "En este momento nuestros asesores no están disponibles.\n"
                                "🕐 *Horario de atención:* Lunes a Sábado de 9:00 am a 7:00 pm (hora Lima).\n\n"
                                "¿Qué prefieres hacer?"
                            ),
                            "preview_url": False
                        }
                    },
                    {
                        "type": "buttons",
                        "data": {
                            "body": "Elige una opción:",
                            "buttons": [
                                {"id": "btn_esperar", "title": "Esperar a mañana ⏳"},
                                {"id": "btn_volver",  "title": "Seguir con el bot 🤖"}
                            ]
                        }
                    }
                ]
            }

    # CASO NORMAL: Eligieron Contado o Cuotas -> Mostramos métodos de pago
    # (Aquí va el snippet que pediste)
    mensajes.append({
        "type": "buttons",
        "data": {
            "header": "", # Se deja vacío si no hay título en negrita arriba
            "body": "*¡Perfecto!* La inscripción es muy sencilla 😇 \n\n Coméntame *¿Cuál sería tu mejor opción de pago?* 😊 \n",
            "footer": "Contamos con los siguientes 👇🏻",
            "buttons": [
                { "id": "btn_yape", "title": "Yape 📲" },
                { "id": "btn_bancos", "title": "Transferencia 🏛️" },
                { "id": "btn_web", "title": "Tarjeta / Web 💳" }
            ]
        }
    })

    return {
        "current_state": "MODALIDAD_PAGO", 
        "modalidad_seleccionada": previous_selection,
        "final_response": mensajes
    }


