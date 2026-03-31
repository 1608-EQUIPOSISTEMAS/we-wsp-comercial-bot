import re

def clean_phone_number(phone: str) -> str:
    """Elimina caracteres no numéricos del teléfono."""
    return re.sub(r'[^0-9]', '', phone)

def format_currency(amount: float) -> str:
    """Formatea moneda en soles."""
    return f"S/ {amount:.2f}"
