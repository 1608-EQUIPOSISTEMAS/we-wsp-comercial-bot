import json
import os

# Rutas de los archivos caché
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "data")
CONFIG_FILE = os.path.join(DATA_DIR, "config_cache.json")
PRODUCTS_FILE = os.path.join(DATA_DIR, "products_cache.json")

# Variables en Memoria (RAM)
_CONFIG = {}
_PRODUCTS = {}

def load_catalog():
    """Carga los JSONs a memoria RAM. Se debe llamar al iniciar la app."""
    global _CONFIG, _PRODUCTS
    
    try:
        if os.path.exists(CONFIG_FILE):
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                _CONFIG = json.load(f)
        
        if os.path.exists(PRODUCTS_FILE):
            with open(PRODUCTS_FILE, "r", encoding="utf-8") as f:
                _PRODUCTS = json.load(f)
                
        print(f"📦 Catálogo cargado: {len(_PRODUCTS)} productos en memoria.")
    except Exception as e:
        print(f"❌ Error cargando caché: {e}")

def get_product_complete(version_code: str, is_usd: bool = False):
    """
    Reconstruye el objeto completo (Producto + Finanzas + Campaña Global)
    para el código de versión dado.
    """
    # 1. Buscar el producto
    code = version_code.upper()
    product_data = _PRODUCTS.get(code)
    
    if not product_data:
        return None

    # 2. Determinar moneda
    currency_key = "USD" if is_usd else "PEN"
    
    # 3. Extraer partes
    common_info = product_data.get("program", {})
    pricing_info = product_data.get("pricing", {}).get(currency_key, {})
    
    # 4. Obtener datos globales (Campaña e Incentivo)
    #    Estos vienen de config_cache.json, no del producto individual.
    global_campaign = _CONFIG.get("current_campaign", {})
    global_incentive = _CONFIG.get("featured_incentive", {})

    # 5. ARMADO FINAL (La estructura exacta que pediste)
    response = {
        "program": common_info,
        "finances": {
            # Inyectamos la campaña global aquí dentro
            "incentivo": global_incentive,
            "campaign": global_campaign,
            
            # Esparcimos los precios de la moneda seleccionada
            **pricing_info 
        }
    }
    
    return response

def get_payment_settings():
    """Devuelve los métodos de pago (PAY_*) ya cacheados."""
    return _CONFIG.get("payment_methods", {})

import re
from services.catalog_service import _PRODUCTS # Asegúrate de tener acceso a la variable global

def get_program_code(text):
    """
    Busca el código del programa (XX-XX-XX) o busca por sinónimo en el CACHÉ.
    Replica la lógica de ranking del SQL original.
    """
    if not text:
        return None
        
    text_clean = text.upper().strip()

    # 1. Patrón directo (XX-XX-XX) - Prioridad Máxima
    pattern = r'\b[A-Z]{2}-[A-Z]{2}-\d{2}\b'
    match = re.search(pattern, text_clean)
    
    if match:
        code = match.group(0)
        # Verificamos si existe en nuestro caché (así validamos que esté activo)
        if code in _PRODUCTS:
            return code

    # 2. Búsqueda por Texto (Algoritmo de Ranking en Python)
    candidates = []
    
    # Preparamos el texto de búsqueda para comparaciones
    search_term = text.lower().strip()
    
    for code, data in _PRODUCTS.items():
        prog = data.get('program', {})
        
        # Filtro: Ignorar Online (según tu SQL: alias != 'we_modality_online')
        modality_alias = prog.get('modality_alias', '')
        if modality_alias == 'we_modality_online':
            continue
            
        synonyms = prog.get('synonyms', [])
        if not synonyms:
            continue
            
        # Buscar mejor coincidencia dentro de los sinónimos de este producto
        best_match_score = 0
        longest_syn_len = 0
        
        for syn in synonyms:
            syn = syn.lower().strip()
            
            # Lógica de coincidencia (LIKE %syn%)
            if syn in search_term:
                current_score = 0
                
                # Nivel 1: Coincidencia EXACTA (LOWER(syn) = LOWER(text))
                if syn == search_term:
                    current_score = 30
                
                # Nivel 2: Palabra completa (regex \b)
                # Ejemplo: busca "sql" en "curso de sql server" (match) vs "pgsql" (no match)
                elif re.search(rf'\b{re.escape(syn)}\b', search_term):
                    current_score = 20
                
                # Nivel 3: Parcial simple (substring)
                else:
                    current_score = 10
                
                # Nos quedamos con el mejor score de este sinónimo
                if current_score > best_match_score:
                    best_match_score = current_score
                    longest_syn_len = len(syn)
        
        # Si hubo alguna coincidencia, calculamos el puntaje final del producto
        if best_match_score > 0:
            # Puntaje por Modalidad (según tu SQL ORDER BY CASE cat.alias)
            modality_score = 0
            if modality_alias == 'we_modality_live':
                modality_score = 2
            elif modality_alias == 'we_modality_in_person':
                modality_score = 1
            else:
                modality_score = 0
            
            # Guardamos el candidato
            candidates.append({
                'code': code,
                'match_score': best_match_score,
                'mod_score': modality_score,
                'syn_len': longest_syn_len,
                'name': prog.get('program_name') # Solo para debug
            })

    # 3. Ordenar Candidatos
    # Equivalente a tu ORDER BY: Match Type DESC, Modality DESC, Length DESC
    if candidates:
        # Python sort es estable. Ordenamos por tuplas de prioridad.
        candidates.sort(key=lambda x: (x['match_score'], x['mod_score'], x['syn_len']), reverse=True)
        
        best = candidates[0]
        print(f"✅ Match encontrado: {best['code']} ({best['name']}) - Score: {best['match_score']}")
        return best['code']

    return None
    
# Auto-carga al importar (opcional, mejor hacerlo explícito en main.py)
load_catalog()