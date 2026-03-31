"""
build_knowledge_embeddings.py

Lee las filas de public.knowledge_base que NO tienen embedding aún,
genera el embedding con OpenAI text-embedding-3-small,
y lo guarda de vuelta en la columna `embedding` de la misma fila.

Uso:
    python scripts/build_knowledge_embeddings.py          # solo filas sin embedding
    python scripts/build_knowledge_embeddings.py --all    # regenera TODOS (útil si cambias el modelo)

Requisitos:
    - pip install openai psycopg2-binary python-dotenv
    - La tabla knowledge_base ya debe existir (ejecuta create_knowledge_base.sql primero)
    - OPENAI_API_KEY y DATABASE_URL en el .env
"""

import os
import sys
import time
import psycopg2
from psycopg2.extras import RealDictCursor
from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
EMBEDDING_MODEL = "text-embedding-3-small"  # 1536 dims, mismo que el resto del proyecto

client = OpenAI(api_key=OPENAI_API_KEY)


def get_rows(cur, force_all: bool) -> list:
    """Obtiene filas activas sin embedding (o todas si force_all=True)."""
    if force_all:
        print("⚠️  Modo --all: regenerando embeddings de TODAS las filas activas.")
        cur.execute("""
            SELECT id, pregunta_ejemplo, respuesta
            FROM public.knowledge_base
            WHERE activo = true
            ORDER BY id
        """)
    else:
        cur.execute("""
            SELECT id, pregunta_ejemplo, respuesta
            FROM public.knowledge_base
            WHERE activo = true AND embedding IS NULL
            ORDER BY id
        """)
    return cur.fetchall()


def build_embed_text(row: dict) -> str:
    """
    Construye el texto a embeddear.
    Combinamos pregunta + respuesta para que el vector represente
    tanto la intención como el contenido, mejorando el recall en búsqueda.
    """
    return f"{row['pregunta_ejemplo']}\n\n{row['respuesta']}"


def generate_embedding(text: str) -> list:
    """Llama a la API de OpenAI y devuelve el vector como lista de floats."""
    response = client.embeddings.create(
        model=EMBEDDING_MODEL,
        input=text
    )
    return response.data[0].embedding


def save_embedding(cur, row_id: int, embedding: list):
    """Actualiza la columna embedding de la fila indicada."""
    # pgvector acepta el vector como string "[0.1, 0.2, ...]"
    vector_str = "[" + ",".join(str(v) for v in embedding) + "]"
    cur.execute(
        "UPDATE public.knowledge_base SET embedding = %s::vector WHERE id = %s",
        (vector_str, row_id)
    )


def main():
    force_all = "--all" in sys.argv

    print(f"🔌 Conectando a PostgreSQL...")
    conn = psycopg2.connect(DATABASE_URL)
    cur = conn.cursor(cursor_factory=RealDictCursor)

    try:
        rows = get_rows(cur, force_all)

        if not rows:
            print("✅ No hay filas pendientes. Todos los embeddings están al día.")
            return

        total = len(rows)
        print(f"📋 Filas a procesar: {total}")
        print(f"🤖 Modelo: {EMBEDDING_MODEL}\n")

        ok = 0
        errors = 0

        for i, row in enumerate(rows, start=1):
            row_id = row["id"]
            text = build_embed_text(row)

            print(f"[{i}/{total}] ID={row_id} | {row['pregunta_ejemplo'][:60]}...")

            try:
                embedding = generate_embedding(text)
                save_embedding(cur, row_id, embedding)
                conn.commit()
                ok += 1
                print(f"         ✅ Embedding guardado ({len(embedding)} dims)")

                # Pausa pequeña para no saturar el rate limit de OpenAI
                # text-embedding-3-small tiene límite generoso, pero por si acaso
                if i % 20 == 0:
                    print("   ⏳ Pausa de 1s cada 20 filas...")
                    time.sleep(1)

            except Exception as e:
                conn.rollback()
                errors += 1
                print(f"         ❌ Error en ID={row_id}: {e}")
                # Continúa con la siguiente fila en vez de abortar todo
                continue

        print(f"\n{'─'*50}")
        print(f"✅ Completado: {ok}/{total} embeddings generados.")
        if errors:
            print(f"⚠️  Errores:    {errors}/{total} filas fallaron (puedes reejecutar para reintentar).")

    except Exception as e:
        conn.rollback()
        print(f"❌ Error general: {e}")
        raise
    finally:
        cur.close()
        conn.close()


if __name__ == "__main__":
    main()
