from typing import TypedDict, Optional, List, Any
from langgraph.graph import StateGraph, END

from .state import ChatState
from .nodes import (
    classifier_node,
    program_info_node,
    course_analyst_node,
    perfil_node,
    modalidad_pago_node,
    proceso_pago_node,
    fallback_node,
)

# --- DEFINICIÓN DEL GRAFO ---
workflow = StateGraph(ChatState)

# 1. Agregar nodos
workflow.add_node("classifier", classifier_node)
workflow.add_node("program_info", program_info_node)
workflow.add_node("course_analyst", course_analyst_node)
workflow.add_node("perfil", perfil_node)
workflow.add_node("modalidad_pago", modalidad_pago_node)
workflow.add_node("proceso_pago", proceso_pago_node)
workflow.add_node("fallback", fallback_node)

# 2. Punto de entrada
workflow.set_entry_point("classifier")


# 3. Router después del Analyst
def route_after_analyst(state):
    # Si el analista encontró un curso específico, vamos a program_info para formatearlo
    if state.get("current_state") == "RAG_DETAILS_FOUND":
        return "program_info"
    # Si mostró una lista o no encontró nada, terminamos
    return END


# 4. Router principal después del Classifier
def route_after_classifier(state):
    intent = state.get("intent")
    status = state.get("current_state")

    if intent == "ELEGIR_CURSO" or status == "CURSO_SELECCIONADO":
        return "program_info"

    if status == "PERFIL":
        return "perfil"

    if status == "MODALIDAD_PAGO":
        return "modalidad_pago"

    if status == "PROCESO_PAGO":
        return "proceso_pago"

    if status == "EXPLORANDO":
        return "course_analyst"

    # Estados que requieren respuesta pero no tienen nodo propio
    if status in ("SOPORTE_HUMANO", "OFF_TOPIC", "POST_VENTA", "INSTITUCIONAL"):
        return "fallback"

    # ESPERANDO_HUMANO y FUERA_DE_HORARIO ya fueron manejados en classifier_node
    # (retornan final_response directamente), así que terminamos el turno aquí.
    if status in ("ESPERANDO_HUMANO", "FUERA_DE_HORARIO"):
        return END

    return END


# 5. Configurar aristas condicionales
workflow.add_conditional_edges(
    "classifier",
    route_after_classifier,
    {
        "program_info": "program_info",
        "perfil": "perfil",
        "modalidad_pago": "modalidad_pago",
        "proceso_pago": "proceso_pago",
        "course_analyst": "course_analyst",
        "fallback": "fallback",
        END: END,
    }
)

workflow.add_conditional_edges(
    "course_analyst",
    route_after_analyst,
    {
        "program_info": "program_info",
        END: END,
    }
)

# 6. Todos los nodos de acción terminan el turno
workflow.add_edge("program_info", END)
workflow.add_edge("perfil", END)
workflow.add_edge("modalidad_pago", END)
workflow.add_edge("proceso_pago", END)
workflow.add_edge("fallback", END)

# --- GRAFO COMPILADO ---
chatbot_graph = workflow.compile()
