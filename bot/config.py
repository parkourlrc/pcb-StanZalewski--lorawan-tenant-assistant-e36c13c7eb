import os

TELEGRAM_TOKEN        = os.getenv("TELEGRAM_TOKEN", "")
MQTT_HOST             = os.getenv("MQTT_HOST", "mqtt.example.local")
MQTT_PORT             = int(os.getenv("MQTT_PORT", "1883"))
MQTT_USER             = os.getenv("MQTT_USER", "")
MQTT_PASS             = os.getenv("MQTT_PASS", "")
CHIRPSTACK_APP_ID     = os.getenv("CHIRPSTACK_APP_ID", "")
DB_PATH               = os.getenv("DB_PATH", "/data/gate.db")
WEB_PORT              = int(os.getenv("WEB_PORT", "8082"))
ACK_TIMEOUT           = int(os.getenv("ACK_TIMEOUT", "20"))
ADMIN_CONTACT         = os.getenv("ADMIN_CONTACT", "Skontaktuj się z administratorem.")
WHATSAPP_ENABLED      = os.getenv("WHATSAPP_ENABLED", "false").lower() == "true"
WHATSAPP_PHONE_NUMBER_ID = os.getenv("WHATSAPP_PHONE_NUMBER_ID", "")
WHATSAPP_ACCESS_TOKEN   = os.getenv("WHATSAPP_ACCESS_TOKEN", "")
WHATSAPP_APP_SECRET     = os.getenv("WHATSAPP_APP_SECRET", "")
WHATSAPP_VERIFY_TOKEN   = os.getenv("WHATSAPP_VERIFY_TOKEN", "")

ANTHROPIC_API_KEY     = os.getenv("ANTHROPIC_API_KEY", "")

SMTP_HOST             = os.getenv("SMTP_HOST", "")
SMTP_PORT             = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER             = os.getenv("SMTP_USER", "")
SMTP_PASS             = os.getenv("SMTP_PASS", "")
SMTP_FROM             = os.getenv("SMTP_FROM", "")
FAULT_REPORT_EMAIL    = os.getenv("FAULT_REPORT_EMAIL", "")
