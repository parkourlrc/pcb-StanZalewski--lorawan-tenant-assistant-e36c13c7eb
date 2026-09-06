import asyncio
import json
import base64
import logging
from datetime import datetime
import paho.mqtt.client as mqtt
from config import MQTT_HOST, MQTT_PORT, MQTT_USER, MQTT_PASS, CHIRPSTACK_APP_ID, ACK_TIMEOUT

log = logging.getLogger(__name__)

# Topic templates
def _down_topic(dev_eui: str) -> str:
    return f"application/{CHIRPSTACK_APP_ID}/device/{dev_eui}/command/down"

def _ack_topic(dev_eui: str) -> str:
    return f"application/{CHIRPSTACK_APP_ID}/device/{dev_eui}/event/ack"


async def send_downlink_and_wait_ack(dev_eui: str, payload_b64: str, fport: int = 1, confirmed: bool = True) -> bool:
    """
    Publishes a downlink to ChirpStack via MQTT and waits up to ACK_TIMEOUT seconds
    for an acknowledgement uplink. Returns True if ACK received, False on timeout.
    """
    loop = asyncio.get_event_loop()
    ack_event = asyncio.Event()

    client = mqtt.Client(client_id=f"gate-bot-{dev_eui}-{datetime.utcnow().timestamp()}")
    if MQTT_USER:
        client.username_pw_set(MQTT_USER, MQTT_PASS)

    ack_topic = _ack_topic(dev_eui)

    def on_connect(c, userdata, flags, rc):
        if rc == 0:
            c.subscribe(ack_topic)
            log.info(f"MQTT connected, subscribed to {ack_topic}")
        else:
            log.error(f"MQTT connect failed rc={rc}")

    def on_message(c, userdata, msg):
        log.info(f"MQTT msg on {msg.topic}: {msg.payload[:200]}")
        loop.call_soon_threadsafe(ack_event.set)

    client.on_connect = on_connect
    client.on_message = on_message

    try:
        client.connect(MQTT_HOST, MQTT_PORT, keepalive=30)
        client.loop_start()

        # Give connect + subscribe time to complete
        await asyncio.sleep(1.5)

        payload = {
            "devEui":    dev_eui,
            "confirmed": confirmed,
            "fPort":     fport,
            "data":      payload_b64,
        }
        down_topic = _down_topic(dev_eui)
        result = client.publish(down_topic, json.dumps(payload), qos=1)
        log.info(f"Published downlink to {down_topic}, mid={result.mid}")

        try:
            await asyncio.wait_for(ack_event.wait(), timeout=ACK_TIMEOUT)
            log.info("ACK received")
            return True
        except asyncio.TimeoutError:
            log.warning(f"No ACK within {ACK_TIMEOUT}s")
            return False
    except Exception as e:
        log.exception(f"MQTT error: {e}")
        return False
    finally:
        client.loop_stop()
        client.disconnect()
