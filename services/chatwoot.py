import httpx
import os

CHATWOOT_API_TOKEN = os.getenv("CHATWOOT_API_TOKEN", "mock-cw-token")
CHATWOOT_BASE_URL = os.getenv("CHATWOOT_BASE_URL", "https://app.chatwoot.com")


def _headers():
    return {"api_access_token": CHATWOOT_API_TOKEN}


def _is_mock():
    return CHATWOOT_API_TOKEN == "mock-cw-token"


async def send_chatwoot_message(account_id: str, conversation_id: str, content: str, private: bool = True):
    if _is_mock():
        return

    url = f"{CHATWOOT_BASE_URL}/api/v1/accounts/{account_id}/conversations/{conversation_id}/messages"
    payload = {"content": content, "private": private, "message_type": "outgoing"}

    async with httpx.AsyncClient() as client:
        try:
            await client.post(url, json=payload, headers=_headers())
        except Exception as e:
            print(f"Error sending to Chatwoot: {e}")


async def set_chatwoot_conversation_label(account_id: str, conversation_id: str, label: str):
    if _is_mock():
        print(f"[CHATWOOT MOCK] Label '{label}' no enviada (mock activo).")
        return

    url = f"{CHATWOOT_BASE_URL}/api/v1/accounts/{account_id}/conversations/{conversation_id}/labels"
    payload = {"labels": [label.lower()]}
    print(f"[CHATWOOT] POST {url} | payload={payload}")

    async with httpx.AsyncClient() as client:
        try:
            response = await client.post(url, json=payload, headers=_headers())
            print(f"[CHATWOOT] Label response: HTTP {response.status_code} | {response.text[:200]}")
            response.raise_for_status()
        except httpx.HTTPStatusError as e:
            print(f"[CHATWOOT] Error label: HTTP {e.response.status_code} | {e.response.text[:200]}")
        except Exception as e:
            print(f"[CHATWOOT] Error label (exc): {e}")


async def set_chatwoot_conversation_status(account_id: str, conversation_id: str, status: str):
    """
    Cambia el status de una conversación en Chatwoot.
    status: 'pending' | 'open' | 'resolved' | 'snoozed'
    """
    if _is_mock():
        print(f"[CHATWOOT MOCK] Status '{status}' no enviado (mock activo).")
        return

    url = f"{CHATWOOT_BASE_URL}/api/v1/accounts/{account_id}/conversations/{conversation_id}/toggle_status"
    payload = {"status": status}
    print(f"[CHATWOOT] POST {url} | payload={payload}")

    async with httpx.AsyncClient() as client:
        try:
            response = await client.post(url, json=payload, headers=_headers())
            print(f"[CHATWOOT] Status response: HTTP {response.status_code} | {response.text[:200]}")
            response.raise_for_status()
        except httpx.HTTPStatusError as e:
            print(f"[CHATWOOT] Error status: HTTP {e.response.status_code} | {e.response.text[:200]}")
        except Exception as e:
            print(f"[CHATWOOT] Error status (exc): {e}")