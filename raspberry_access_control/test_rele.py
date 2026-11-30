#!/usr/bin/env python3
import tkinter as tk
import RPi.GPIO as GPIO

PIN = 17  

GPIO.setmode(GPIO.BCM)
GPIO.setwarnings(False)

# MODO "ALTA IMPEDANCIA" para apagar el relé 5V de manera segura y total
GPIO.setup(PIN, GPIO.IN) 

rele_abierto = False

def toggle():
    global rele_abierto
    rele_abierto = not rele_abierto
    if rele_abierto:
        # ACTIVAR: Pin como SALIDA y enviamos 0V (Conecta a Tierra)
        GPIO.setup(PIN, GPIO.OUT)
        GPIO.output(PIN, GPIO.LOW)  
        btn.config(text="🔓  RELÉ ACTIVADO\n\nClick para cerrar", bg="#22c55e", fg="white")
        estado.config(text="Estado: ACTIVADO (Pin en LOW)", fg="#22c55e")
    else:
        # DESACTIVAR: Pin como ENTRADA (Corta el circuito al 100%, 0 corriente)
        GPIO.setup(PIN, GPIO.IN)   
        btn.config(text="🔒  RELÉ DESACTIVADO\n\nClick para abrir", bg="#ef4444", fg="white")
        estado.config(text="Estado: DESACTIVADO (Pin en Floating)", fg="#ef4444")

def on_close():
    GPIO.setup(PIN, GPIO.IN)
    GPIO.cleanup()
    root.destroy()

root = tk.Tk()
root.title("Test Relé 5V en RPi 3.3V")
root.geometry("400x300")
root.configure(bg="#0d1421")
root.protocol("WM_DELETE_WINDOW", on_close)

estado = tk.Label(root, text="Estado: DESACTIVADO (Pin Floating)", font=("Helvetica", 12), bg="#0d1421", fg="#ef4444")
estado.pack(pady=20)

btn = tk.Button(root, text="🔒  RELÉ DESACTIVADO\n\nClick para abrir",
                font=("Helvetica", 14, "bold"), bg="#ef4444", fg="white",
                width=22, height=4, cursor="hand2", command=toggle)
btn.pack(pady=30)

root.mainloop()
