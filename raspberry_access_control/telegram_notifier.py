#!/usr/bin/env python3
"""
telegram_notifier.py — Utilidad para enviar alertas y configurar el bot de Telegram
del control de acceso de Santamaría Gym.

Las credenciales se leen desde variables de entorno o desde `telegram.env`
(archivo local en la Raspberry Pi excluido de Git).
"""

import os
import requests

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ENV_FILE = os.path.join(BASE_DIR, "telegram.env")


def load_telegram_credentials() -> tuple[str, str]:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()

    if (not token or not chat_id) and os.path.exists(ENV_FILE):
        with open(ENV_FILE, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k = k.strip()
                v = v.strip().strip('"').strip("'")
                if k == "TELEGRAM_BOT_TOKEN" and not token:
                    token = v
                elif k == "TELEGRAM_CHAT_ID" and not chat_id:
                    chat_id = v

    if not token or not chat_id:
        raise RuntimeError(
            f"Faltan TELEGRAM_BOT_TOKEN o TELEGRAM_CHAT_ID (revisa {ENV_FILE})."
        )
    return token, chat_id


def telegram_api_call(method: str, payload: dict, timeout: float = 10.0) -> dict:
    token, _ = load_telegram_credentials()
    url = f"https://api.telegram.org/bot{token}/{method}"
    resp = requests.post(url, json=payload, timeout=timeout)
    resp.raise_for_status()
    data = resp.json()
    if not data.get("ok"):
        raise RuntimeError(f"Telegram API error ({method}): {data}")
    return data


def send_telegram_message(text: str, parse_mode: str = "HTML", silent: bool = False) -> dict:
    _, chat_id = load_telegram_credentials()
    return telegram_api_call(
        "sendMessage",
        {
            "chat_id": chat_id,
            "text": text,
            "parse_mode": parse_mode,
            "disable_web_page_preview": True,
            "disable_notification": silent,
        },
    )


def configure_bot_profile() -> dict:
    """Configura nombre, descripción corta y descripción completa del bot en Telegram."""
    results = {}
    results["setMyName"] = telegram_api_call(
        "setMyName",
        {"name": "Torno Santamaría Gym"},
    )
    results["setMyShortDescription"] = telegram_api_call(
        "setMyShortDescription",
        {
            "short_description": (
                "Monitor 24/7 del control de acceso y torno de Santamaría Gym."
            )
        },
    )
    results["setMyDescription"] = telegram_api_call(
        "setMyDescription",
        {
            "description": (
                "Bot oficial de supervisión del torno de Santamaría Gym.\n\n"
                "Comprueba automáticamente cada hora:\n"
                "• Servicio Kiosko y proceso de acceso\n"
                "• Lector RFID (MFRC522 / SPI)\n"
                "• Estado eléctrico del relé (GPIO 24)\n"
                "• Conexión Wi-Fi y servidor/API\n"
                "• Temperatura CPU, alimentación, RAM y disco\n\n"
                "Envía alertas inmediatas si detecta cualquier incidencia y avisa "
                "cuando el sistema se recupera."
            )
        },
    )
    results["deleteMyCommands"] = telegram_api_call("deleteMyCommands", {})
    results["getMe"] = telegram_api_call("getMe", {})
    return results
