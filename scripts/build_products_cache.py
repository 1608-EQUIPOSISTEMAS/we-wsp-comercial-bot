import os
import json
import decimal
import psycopg2
from psycopg2.extras import RealDictCursor
from dotenv import load_dotenv

load_dotenv()
DATABASE_URL = os.getenv("DATABASE_URL")

# Clase para manejar Decimales (precios)
class DecimalEncoder(json.JSONEncoder):
    def default(self, obj):
        if isinstance(obj, decimal.Decimal):
            return float(obj)
        return super(DecimalEncoder, self).default(obj)

# 1. QUERY DE CONFIGURACIÓN (Igual que antes)
QUERY_CONFIG = """
WITH bot_config AS (
    SELECT 
        MAX(CASE WHEN setting_key = 'CURRENT_CAMPAIGN_ID' THEN setting_value END)::int AS campaign_id,
        MAX(CASE WHEN setting_key = 'FEATURED_INCENTIVE_ID' THEN setting_value END)::int AS promo_id
    FROM public.bot_settings
)
SELECT 
    (SELECT json_build_object(
            'nombre', ci.name,
            'inicio', fecha_es(ci.start_date::date),
            'fin', fecha_es(ci.end_date::date)
        )
     FROM public.marketing_campaigns ci, bot_config bc
     WHERE ci.campaign_id = bc.campaign_id AND ci.active = 'Y'
    ) AS current_campaign,
    (SELECT json_build_object(
            'titulo', ci.title,
            'descripcion', ci.description,
            'condicion', ci.condition_text,
            'fecha_evento', fecha_es(event_date::date) || ' a las ' || to_char(event_date, 'HH12') || lower(to_char(event_date, 'AM'))
        )
     FROM public.campaign_incentives ci, bot_config bc
     WHERE ci.campaign_id = bc.campaign_id AND ci.incentive_id = bc.promo_id AND ci.active = true
    ) AS featured_incentive,
    (SELECT json_object_agg(setting_key, json_build_object('val', setting_value, 'extra', promo_text))
     FROM public.bot_settings WHERE setting_key LIKE 'PAY_%'
    ) AS payment_methods;
"""

# 2. QUERY DE PRODUCTOS (Igual que antes)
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
      AND pp.active = 'Y'
    GROUP BY pp.program_version_id
),
best_discounts AS (
    SELECT DISTINCT ON (d.cat_payment_method)
        d.cat_payment_method, d.value AS discount_value, d.marketing_label
    FROM public.discounts d
    INNER JOIN public."catalog" c_type ON d.cat_discount_type = c_type.catalog_id 
    CROSS JOIN bot_config bc
    WHERE d.campaign_id = bc.campaign_id AND d.active = true
      AND c_type.alias = 'we_discount_type_percentage'
    ORDER BY d.cat_payment_method, d.value DESC
)
SELECT
    pro.program_id, pro.program_name, pv.version_code, pv.brochure_url,
    pro.benefits, pro.link, pro.presentation, pv.post_url as presentation_url,
    pro.profile_student, pro.profile_professional, pv.example_certification_url,
    c.description AS type_program, cx.description AS modality_program, pv.sillabus_url,
    cx.alias AS modality_alias,
    COALESCE(NULLIF(pro.synonyms, ''), '[]')::json AS synonyms,
    cp.base_price_pro AS precio_lista_pro,
    cp.base_price_est AS precio_lista_est,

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
WHERE pv.active = 'Y'
GROUP BY
    pro.program_id, pro.program_name, pv.program_version_id, pv.version_code,
    pv.brochure_url, pv.example_certification_url, pv.sillabus_url,
    c.description, cx.description, cp.base_price_pro, cp.base_price_est,
    cp.res_price_pro, cp.res_price_est,cx.alias, 
    pro.synonyms;;
"""

# Lista de columnas que son EXCLUSIVAS de precio (para moverlas a 'pricing')
PRICE_KEYS = [
    'precio_lista_pro', 'precio_lista_est',
    'opcion_contado_pro', 'opcion_cuotas_pro',
    'opcion_contado_est', 'opcion_cuotas_est'
]

def build_full_cache():
    print("🔄 Iniciando generación de caché inteligente...")
    conn = psycopg2.connect(DATABASE_URL)
    cur = conn.cursor(cursor_factory=RealDictCursor)
    
    try:
        # 1. Config Global
        print("📥 Descargando Configuración Global...")
        cur.execute(QUERY_CONFIG)
        config_data = cur.fetchone()
        with open("data/config_cache.json", "w", encoding="utf-8") as f:
            json.dump(config_data, f, cls=DecimalEncoder, ensure_ascii=False, indent=2)

        # 2. Productos
        products_map = {}

        # Función auxiliar para procesar filas
        def process_rows(rows, currency_code):
            for row in rows:
                code = row['version_code'].upper()
                
                # Si el producto no existe en el mapa, lo creamos con la data COMÚN
                if code not in products_map:
                    # Copiamos todo excepto las llaves de precio
                    common_data = {k: v for k, v in row.items() if k not in PRICE_KEYS}
                    products_map[code] = {
                        "program": common_data,
                        "pricing": {}
                    }
                
                # Extraemos solo la data de precio
                price_data = {k: row[k] for k in PRICE_KEYS}
                
                # Agregamos al diccionario pricing bajo la moneda correspondiente
                products_map[code]["pricing"][currency_code] = price_data

        # Traer Soles
        print("📥 Procesando PEN...")
        cur.execute(QUERY_PRODUCTS_BULK, (False,))
        process_rows(cur.fetchall(), "PEN")

        # Traer Dólares
        print("📥 Procesando USD...")
        cur.execute(QUERY_PRODUCTS_BULK, (True,))
        process_rows(cur.fetchall(), "USD")

        # Guardar
        with open("data/products_cache.json", "w", encoding="utf-8") as f:
            json.dump(products_map, f, cls=DecimalEncoder, ensure_ascii=False, indent=2)
        
        print(f"✅ data/products_cache.json generado optimizado ({len(products_map)} programas).")

    except Exception as e:
        print(f"❌ Error: {e}")
    finally:
        conn.close()

if __name__ == "__main__":
    os.makedirs("data", exist_ok=True)
    build_full_cache()