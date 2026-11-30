import os
import socket
import requests

def check_internet():
    try:
        socket.create_connection(("1.1.1.1", 53), timeout=2)
        return True
    except OSError:
        pass
    return False

def check_api():
    try:
        r = requests.head("http://89.167.18.11", timeout=2)
        return True
    except Exception:
        pass
    return False

def check_rfid():
    return os.path.exists('/dev/spidev0.0') or os.path.exists('/dev/spidev0.1')

if __name__ == "__main__":
    print(f"Internet: {check_internet()}")
    print(f"API: {check_api()}")
    print(f"RFID: {check_rfid()}")
