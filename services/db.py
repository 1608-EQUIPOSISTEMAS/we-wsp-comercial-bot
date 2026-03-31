import os
import json
import psycopg2
from psycopg2.extras import RealDictCursor
from dotenv import load_dotenv
#embeddings_model
from langchain_openai import OpenAIEmbeddings
load_dotenv()
DATABASE_URL = os.getenv("DATABASE_URL")
# Inicializa el modelo de embeddings (el mismo de tu n8n)
embeddings_model = OpenAIEmbeddings(
    model="text-embedding-3-small", 
    api_key=os.getenv("OPENAI_API_KEY")
)

# ==========================================
# 1. QUERY DE CONFIGURACIÓN GLOBAL (Ligero)
# ==========================================
# Trae: Campaña, Incentivo Destacado y Settings de Pago
QUERY_CONFIG = """
WITH bot_config AS (
    SELECT 
        MAX(CASE WHEN setting_key = 'CURRENT_CAMPAIGN_ID' THEN setting_value END)::int AS campaign_id,
        MAX(CASE WHEN setting_key = 'FEATURED_INCENTIVE_ID' THEN setting_value END)::int AS promo_id
    FROM public.bot_settings
)
SELECT 
    -- Información de Campaña
    (SELECT json_build_object(
            'nombre', ci.name,
            'inicio', fecha_es(ci.start_date::date),
            'fin', fecha_es(ci.end_date::date)
        )
     FROM public.marketing_campaigns ci, bot_config bc
     WHERE ci.campaign_id = bc.campaign_id AND ci.active = 'Y'
    ) AS current_campaign,

    -- Incentivo Destacado
    (SELECT json_build_object(
            'titulo', ci.title,
            'descripcion', ci.description,
            'condicion', ci.condition_text,
            'fecha_evento', fecha_es(event_date::date) || ' a las ' || to_char(event_date, 'HH12') || lower(to_char(event_date, 'AM'))
        )
     FROM public.campaign_incentives ci, bot_config bc
     WHERE ci.campaign_id = bc.campaign_id AND ci.incentive_id = bc.promo_id AND ci.active = true
    ) AS featured_incentive,

    -- Métodos de Pago (Agrupados en un JSON)
    (SELECT json_object_agg(
        setting_key, 
        json_build_object('val', setting_value, 'extra', promo_text)
     )
     FROM public.bot_settings 
     WHERE setting_key LIKE 'PAY_%'
    ) AS payment_methods;
"""

# ==========================================
# 2. QUERY DE PRODUCTOS (Pesado)
# ==========================================
# HE QUITADO "WHERE version_code = %s" para traerlos TODOS de golpe.
# Mantenemos el filtro de moneda (%s) para iterarlo en Python.
QUERY_PRODUCTS_BULK = """
WITH bot_config AS (
    SELECT MAX(CASE WHEN setting_key = 'CURRENT_CAMPAIGN_ID' THEN setting_value END)::int AS campaign_id
    FROM public.bot_settings
),
currency_selector AS (
    SELECT CASE WHEN %s = true THEN 3042 ELSE 3041 END AS target_currency_id
),
current_prices AS (
    SELECT 
        pp.program_version_id,
        MAX(CASE WHEN pp.cat_profile_id = 3086 THEN pp.list_price ELSE 0 END) as base_price_pro,
        MAX(CASE WHEN pp.cat_profile_id = 3086 THEN pp.reservation_price ELSE 0 END) as res_price_pro,
        MAX(CASE WHEN pp.cat_profile_id = 3087 THEN pp.list_price ELSE 0 END) as base_price_est,
        MAX(CASE WHEN pp.cat_profile_id = 3087 THEN pp.reservation_price ELSE 0 END) as res_price_est
    FROM public.program_pricing pp
    INNER JOIN public.program_versions pv ON pp.program_version_id = pv.program_version_id
    WHERE pp.cat_currency_id = (SELECT target_currency_id FROM currency_selector)
      AND pp.active = true
    GROUP BY pp.program_version_id
),
best_discounts AS (
    SELECT DISTINCT ON (d.cat_payment_method)
        d.cat_payment_method, 
        d.value AS discount_value,
        d.marketing_label
    FROM public.discounts d
    INNER JOIN public."catalog" c_type ON d.cat_discount_type = c_type.catalog_id 
    CROSS JOIN bot_config bc
    WHERE d.campaign_id = bc.campaign_id 
      AND d.active = true
      AND c_type.alias = 'we_discount_type_percentage'
    ORDER BY d.cat_payment_method, d.value DESC
)
SELECT
    pro.program_id,
    pro.program_name,
    pv.version_code,
    pv.brochure_url,
    pro.benefits,
    pro.link,
    pro.presentation,
    pv.post_url as presentation_url,
    pro.profile_student,
    pro.profile_professional,
    pv.example_certification_url,
    c.description AS type_program,
    cx.description AS modality_program,
    pv.sillabus_url,
    
    cp.base_price_pro AS precio_lista_pro,
    cp.base_price_est AS precio_lista_est,

    -- CALCULOS DE PRECIOS (Mantengo tu lógica exacta)
    (SELECT json_build_object(
        'label', bd.marketing_label,
        'precio_final', ROUND(cp.base_price_pro * (1 - (bd.discount_value / 100.0)), 2),
        'discount', bd.discount_value,
        'ahorro', ROUND(cp.base_price_pro * (bd.discount_value / 100.0), 2)
      ) FROM best_discounts bd WHERE bd.cat_payment_method = 2466
    ) AS opcion_contado_pro,

    (SELECT json_build_object(
        'label', bd.marketing_label,
        'precio_final', ROUND(cp.base_price_pro * (1 - (bd.discount_value / 100.0)), 2),
        'discount', bd.discount_value,
        'precio_reserva', cp.res_price_pro
      ) FROM best_discounts bd WHERE bd.cat_payment_method = 2467
    ) AS opcion_cuotas_pro,

    (SELECT json_build_object(
        'label', bd.marketing_label,
        'precio_final', ROUND(cp.base_price_est * (1 - (bd.discount_value / 100.0)), 2),
        'discount', bd.discount_value,
        'ahorro', ROUND(cp.base_price_est * (bd.discount_value / 100.0), 2)
      ) FROM best_discounts bd WHERE bd.cat_payment_method = 2466
    ) AS opcion_contado_est,

    (SELECT json_build_object(
        'label', bd.marketing_label,
        'precio_final', ROUND(cp.base_price_est * (1 - (bd.discount_value / 100.0)), 2),
        'discount', bd.discount_value,
        'precio_reserva', cp.res_price_est
      ) FROM best_discounts bd WHERE bd.cat_payment_method = 2467
    ) AS opcion_cuotas_est,
  
    json_agg(
        json_build_object(
            'start_date', to_char(pe.start_date, 'DD/MM/YYYY'), 
            'end_date', to_char(pe.end_date, 'DD/MM/YYYY'),
            'sessions', pv.sessions,
            'instructor_name', CONCAT(per.first_name, ' ', per.last_name),
            'schedule', concat(cb.variable_3, ' ', ca.description)
        )
    ) AS editions
    
FROM public.programs pro
INNER JOIN public.program_versions pv ON pv.program_id = pro.program_id
INNER JOIN current_prices cp ON cp.program_version_id = pv.program_version_id
INNER JOIN public."catalog" c ON pro.cat_type_program = c.catalog_id
INNER JOIN public."catalog" cx ON pro.cat_model_modality = cx.catalog_id
LEFT JOIN public.program_editions pe ON pe.program_version_id = pv.program_version_id
LEFT JOIN public."catalog" ca ON pe.cat_hour_combination_id = ca.catalog_id
LEFT JOIN public."catalog" cb ON pe.cat_day_combination_id = cb.catalog_id
LEFT JOIN public.instructors i ON pe.instructor_id = i.instructor_id
LEFT JOIN public.persons per ON i.person_id = per.person_id
WHERE pv.active = true  -- TRAEMOS TODOS LOS ACTIVOS
GROUP BY
    pro.program_id, pro.program_name, pv.program_version_id, pv.version_code,
    pv.brochure_url, pv.example_certification_url, pv.sillabus_url,
    c.description, cx.description, cp.base_price_pro, cp.base_price_est,
    cp.res_price_pro, cp.res_price_est;
"""

def build_full_cache():
    print("🔄 Iniciando generación de caché inteligente...")
    conn = psycopg2.connect(DATABASE_URL)
    cur = conn.cursor(cursor_factory=RealDictCursor)
    
    try:
        # 1. GENERAR CONFIG_CACHE.JSON
        print("📥 Descargando Configuración Global (Settings + Campañas)...")
        cur.execute(QUERY_CONFIG)
        config_data = cur.fetchone()
        
        with open("data/config_cache.json", "w", encoding="utf-8") as f:
            json.dump(config_data, f, ensure_ascii=False, indent=2)
        print("✅ data/config_cache.json generado.")

        # 2. GENERAR PRODUCTS_CACHE.JSON
        # Estructura: { "PB01": { "PEN": {...}, "USD": {...} } }
        products_map = {}

        # 2.1 Traer Soles
        print("📥 Descargando catálogo en SOLES (PEN)...")
        cur.execute(QUERY_PRODUCTS_BULK, (False,)) # False = Soles
        rows_pen = cur.fetchall()
        
        # 2.2 Traer Dólares
        print("📥 Descargando catálogo en DÓLARES (USD)...")
        cur.execute(QUERY_PRODUCTS_BULK, (True,)) # True = USD
        rows_usd = cur.fetchall()

        # 2.3 Combinar en memoria
        # Primero llenamos con PEN
        for row in rows_pen:
            code = row['version_code'].upper()
            if code not in products_map:
                products_map[code] = {}
            products_map[code]['PEN'] = row

        # Luego llenamos con USD
        for row in rows_usd:
            code = row['version_code'].upper()
            if code not in products_map:
                products_map[code] = {} # Por si hay un producto que solo tiene precio en USD
            products_map[code]['USD'] = row

        with open("data/products_cache.json", "w", encoding="utf-8") as f:
            json.dump(products_map, f, ensure_ascii=False, indent=2)
        
        print(f"✅ data/products_cache.json generado con {len(products_map)} productos.")

    except Exception as e:
        print(f"❌ Error: {e}")
    finally:
        conn.close()


def search_programs_by_vector(user_text: str):
    """
    Genera el embedding y busca en Postgres usando pgvector.
    Replica la query del nodo '2. Find Matches via Vector Search' de n8n.
    """
    # 1. Generar vector del texto del usuario
    query_vector = embeddings_model.embed_query(user_text)
    
    # 2. SQL de n8n adaptado a Python
    # Nota: Asegúrate que tu DB tenga la extensión vector activada
    sql = """
        SELECT
        p.program_id,
        pv.version_code,
        p.program_name AS program_name,
        p.link,
        c.description AS categoria,
        ca.description AS tipo,
        cs.description AS modalidad
        FROM public.programs p
        INNER JOIN public.program_versions pv 
        ON pv.program_id = p.program_id
        LEFT JOIN public."catalog" c 
        ON p.cat_category = c.catalog_id
        LEFT JOIN public."catalog" ca 
        ON p.cat_type_program = ca.catalog_id
        LEFT JOIN public."catalog" cs 
        ON p.cat_model_modality = cs.catalog_id
        WHERE
        p.active = 'Y'
        AND pv.active = 'Y'
        AND cs.alias != 'we_modality_online'
        AND EXISTS(SELECT 1 FROM public.program_pricing ppr 
                    WHERE ppr.program_version_id = pv.program_version_id)
        ORDER BY
        p.embedding <=> %s::vector, -- Distancia Coseno
        CASE cs.alias
            WHEN 'we_modality_live' THEN 1
            WHEN 'we_modality_in_person' THEN 2
            ELSE 3
        END
        LIMIT 10;
    """

    print(f"Querying with vector: {query_vector[:10]}...")
    
    # execute_query debe ser capaz de manejar listas como vectores
    # A veces hay que pasar str(query_vector) dependiendo del driver
    return execute_query(sql, (str(query_vector),))

def execute_query(sql: str, params: tuple = None):
    """Ejecuta una consulta SQL y devuelve los resultados."""
    conn = None
    cur = None
    try:
        conn = psycopg2.connect(DATABASE_URL)
        cur = conn.cursor(cursor_factory=RealDictCursor)
        cur.execute(sql, params)
        return cur.fetchall()
    except Exception as e:
        print(f"Error ejecutando query: {e}")
        return []
    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()

if __name__ == "__main__":
    os.makedirs("data", exist_ok=True)
    build_full_cache()