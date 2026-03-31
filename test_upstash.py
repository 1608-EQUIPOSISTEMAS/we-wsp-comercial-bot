# test_upstash.py
import sys
import os

# Aseguramos que Python encuentre los módulos del proyecto
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from services.redis import push_to_queue

def send_test():
    wa_id = "+51922495159" # Tu número de prueba
    
    payload = {
        "phone": wa_id,
        "message_body": "Hola, info  power bi dias",
        "platform": "whatsapp"
    }
    
    print(f"📤 Enviando mensaje a Upstash para el usuario {wa_id}...")
    
    # Usamos tu función existente. 
    # Nota: No hacemos json.dumps aquí porque tu función 'push_to_queue' ya lo hace.
    push_to_queue(wa_id, payload)
    
    print("✅ Mensaje enviado a Upstash (Dirty Set + User Queue).")
    print("👉 Revisa la terminal donde corre 'worker.py' para ver si lo procesa.")

if __name__ == "__main__":
    send_test()