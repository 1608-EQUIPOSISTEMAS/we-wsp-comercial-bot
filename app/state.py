from typing import TypedDict, Optional, List, Any

class ChatState(TypedDict):
    # Inputs del usuario
    wa_id: str
    conversation_id: int
    account_id: int
    user_message: str
    chat_history: List[dict]

    # Estado interno
    current_state: str              # INICIO, EXPLORANDO, CURSO_SELECCIONADO, etc.
    detected_entity: Optional[str] # "power bi", "yape", "estudiante"
    intent: Optional[str]          # "ELEGIR_CURSO", "SOLICITAR_CUENTAS"

    # Contexto adicional
    session_data: Optional[dict]   # Datos del curso seleccionado
    perfil_seleccionado: Optional[str]      # "profesional" | "estudiante"
    modalidad_seleccionada: Optional[str]   # "contado" | "cuotas"

    # Handoff — recuerda dónde estaba el usuario antes de pedir asesor
    estado_previo_handoff: Optional[str]

    # Output
    final_response: Any
