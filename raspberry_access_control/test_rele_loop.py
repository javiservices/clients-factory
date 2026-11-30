#!/usr/bin/env python3
import time
import sys
import RPi.GPIO as GPIO

PIN = 17
GPIO.setmode(GPIO.BCM)
GPIO.setwarnings(False)

print('====================================================')
print('  TEST CONTINUO DE RELÉ (GPIO 17) - SANTAMARÍA GYM')
print('====================================================')
print('Vamos a alternar entre LOW (0V) y HIGH (3.3V)')
print('para ver con cuál de las dos señales se enciende el LED verde y suena el clic.\n')

try:
    for i in range(1, 4):
        print(f'--- CICLO {i} de 3 ---')
        
        print('1) Probando SEÑAL LOW (0V) durante 3 segundos...')
        GPIO.setup(PIN, GPIO.OUT)
        GPIO.output(PIN, GPIO.LOW)
        time.sleep(3)
        
        print('   Pausa 1s (en reposo / floating)...')
        GPIO.setup(PIN, GPIO.IN)
        time.sleep(1)
        
        print('2) Probando SEÑAL HIGH (3.3V) durante 3 segundos...')
        GPIO.setup(PIN, GPIO.OUT)
        GPIO.output(PIN, GPIO.HIGH)
        time.sleep(3)
        
        print('   Pausa 1s (en reposo / floating)...\n')
        GPIO.setup(PIN, GPIO.IN)
        time.sleep(1)
finally:
    GPIO.setup(PIN, GPIO.IN)
    print('====================================================')
    print('Test finalizado. Pin devuelto a reposo.')
    print('====================================================')
