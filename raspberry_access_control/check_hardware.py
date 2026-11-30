import os
import socket
import requests


SERVER_BASE_URL = "http://169.58.75.52:8080"


def check_internet():
    try:
        socket.create_connection(("1.1.1.1", 53), timeout=2)
        return True
    except OSError:
        pass
    return False


def check_api():
    try:
        r = requests.head(SERVER_BASE_URL, timeout=2.5)
        return r.status_code < 500
    except Exception:
        pass
    return False


def check_rfid():
    return os.path.exists("/dev/spidev0.0") or os.path.exists("/dev/spidev0.1")


if __name__ == "__main__":
    print(f"Internet: {check_internet()}")
    print(f"API ({SERVER_BASE_URL}): {check_api()}")
    print(f"RFID: {check_rfid()}")
