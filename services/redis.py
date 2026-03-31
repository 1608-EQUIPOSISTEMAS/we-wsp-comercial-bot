import json
import os
import uuid
from typing import Optional, List
from decimal import Decimal

import redis

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379")

_pool = redis.ConnectionPool.from_url(REDIS_URL, decode_responses=True)
redis_client = redis.Redis(connection_pool=_pool)


def push_to_queue(wa_id: str, message: dict):
    """Agrega mensaje a la cola del usuario y reinicia el debounce.

    TTL adaptativo:
    - 1s para mensajes cortos (< 20 chars): probablemente selección de botón.
    - 3s para texto libre: el usuario puede seguir escribiendo.
    """
    ttl = 1 if len(message.get("content", "")) < 20 else 3
    pipe = redis_client.pipeline()
    pipe.rpush(f"queue:user:{wa_id}", json.dumps(message))
    pipe.sadd("queue:dirty_users", wa_id)
    pipe.set(f"debounce:{wa_id}", "1", ex=ttl)
    pipe.execute()


def get_user_queue(wa_id: str) -> List[dict]:
    """Obtiene todos los mensajes pendientes sin race condition.

    Usa RENAME atómico hacia una key temporal para que cualquier mensaje
    que llegue mientras se procesa este lote se encole en la key original
    sin riesgo de ser borrado.
    """
    src = f"queue:user:{wa_id}"
    tmp = f"queue:user:{wa_id}:processing:{uuid.uuid4().hex[:8]}"

    try:
        redis_client.rename(src, tmp)
    except redis.exceptions.ResponseError:
        # La key no existe → cola vacía
        return []

    messages = redis_client.lrange(tmp, 0, -1)
    redis_client.delete(tmp)
    return [json.loads(m) for m in messages]


def get_dirty_user() -> Optional[str]:
    """Obtiene un usuario listo para procesar (debounce expirado).

    Recorre dirty_users sin eliminarlos del set. Solo cuando el debounce de
    un usuario ha expirado hace srem atómico para reclamarlo. Retorna None si
    todos los usuarios siguen dentro de su ventana de debounce.
    """
    members = redis_client.smembers("queue:dirty_users")
    for wa_id in members:
        if redis_client.exists(f"debounce:{wa_id}"):
            continue  # Todavía en ventana de debounce → saltar
        # Debounce expiró → intentar reclamar atómicamente
        removed = redis_client.srem("queue:dirty_users", wa_id)
        if removed == 1:
            return wa_id
        # Otro worker ya lo tomó → seguir buscando
    return None


def get_session(wa_id: str) -> dict:
    """Recupera el estado de conversación del usuario."""
    data = redis_client.get(f"session:{wa_id}")
    return json.loads(data) if data else {}


def json_safe(obj):
    if isinstance(obj, Decimal):
        return float(obj)
    raise TypeError


def save_session(wa_id: str, state: dict):
    redis_client.setex(
        f"session:{wa_id}",
        86400,
        json.dumps(state, default=json_safe),
    )
