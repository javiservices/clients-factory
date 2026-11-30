#!/usr/bin/env python3
import time
import sys
import RPi.GPIO as GPIO

PIN = 17
GPIO.setmode(GPIO.BCM)
GPIO.setwarnings(False)

print('==================================================')
print('   TEST DE RELÉ - SANTAMARÍA GYM (GPIO 17)')
print('==================================================')

cycles = int(sys.argv[1]) if len(sys.argv) > 1 else 3

for i in range(1, cycles + 1):
    print(f'\n[Ciclo {i}/{cycles}]')
    print('  ▶ ACTIVANDO RELÉ (GPIO 17 -> LOW)')
    print('    (El LED del relé debe encenderse y escucharse CLIC)')
    GPIO.setup(PIN, GPIO.OUT)
    GPIO.output(PIN, GPIO.LOW)
    time.sleep(1.5)
    
    print('  ⏹ DESACTIVANDO RELÉ (GPIO 17 -> INPUT / Alta Impedancia)')
    print('    (El LED debe apagarse y escucharse de nuevo CLIC)')
    GPIO.setup(PIN, GPIO.IN)
    time.sleep(1.0)

print('\n==================================================')
print('✅ Test completado con éxito. Relé en reposo.')
print('==================================================')
