# sound_player.py
# Reproductor de audio de bajo consumo para evitar caídas de tensión (brownout) en la pantalla.
# Utiliza frecuencias optimizadas con rampa de ataque suave (anti-pico de corriente) y volumen moderado.

import os
import subprocess
import threading
import wave
import struct
import math
import logging

logger = logging.getLogger(__name__)

SOUNDS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sounds")


class SoundPlayer:
    """Gestiona y reproduce efectos sonoros con control de potencia eléctrica."""

    def __init__(self):
        os.makedirs(SOUNDS_DIR, exist_ok=True)
        self.path_read    = os.path.join(SOUNDS_DIR, "card_read.wav")
        self.path_granted = os.path.join(SOUNDS_DIR, "access_granted.wav")
        self.path_denied  = os.path.join(SOUNDS_DIR, "access_denied.wav")
        self._play_lock   = threading.Lock()
        self._active_proc = None

        self._ensure_sound_files()
        self._ensure_hdmi_sink()

    def _ensure_hdmi_sink(self):
        """Ajusta el volumen a un nivel seguro (~60%) para no sobrecargar la fuente de 5V."""
        def task():
            try:
                # Ajustar volumen ALSA a 60%
                subprocess.run(["amixer", "-c", "1", "sset", "PCM", "60%"], capture_output=True, timeout=2)

                env = dict(os.environ, XDG_RUNTIME_DIR="/run/user/1000")
                res = subprocess.run(["wpctl", "status"], capture_output=True, text=True, env=env, timeout=2)
                for line in res.stdout.splitlines():
                    if "HDMI" in line and ("Audio" in line or "vc4" in line):
                        parts = line.strip().split(".")
                        if parts and parts[0].isdigit():
                            sink_id = parts[0]
                            subprocess.run(["wpctl", "set-default", sink_id], env=env, timeout=2)
                            subprocess.run(["wpctl", "set-volume", sink_id, "0.60"], env=env, timeout=2)
                            subprocess.run(["wpctl", "set-mute", sink_id, "0"], env=env, timeout=2)
                            return

                subprocess.run(["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", "0.60"], env=env, timeout=2)
                subprocess.run(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "0"], env=env, timeout=2)
            except Exception as e:
                logger.debug(f"[AUDIO] Configurando volumen seguro: {e}")

        threading.Thread(target=task, daemon=True).start()

    def _ensure_sound_files(self):
        """Regenera los archivos de audio con formas de onda suaves y bajo consumo."""
        # Forzar regeneración
        for path in (self.path_read, self.path_granted, self.path_denied):
            if os.path.exists(path):
                try: os.remove(path)
                except Exception: pass

        # 1. Bip de lectura: 1046 Hz, corto y suave (volumen 0.35)
        self._synthesize_safe_stereo_wav(self.path_read, [
            (1046.5, 0.05, 0.35, 8.0),
        ])

        # 2. Acceso Concedido: Acorde ascendente claro (784 Hz -> 1046 Hz, volumen 0.45)
        self._synthesize_safe_stereo_wav(self.path_granted, [
            (783.99, 0.12, 0.40, 4.0),
            (1046.50, 0.28, 0.45, 3.5),
        ])

        # 3. Acceso Denegado: Dos tonos medios sin graves pesados (440 Hz -> silencio -> 349 Hz, volumen 0.45)
        # Se evitan frecuencias <300Hz que causan picos de corriente excesivos en conos pequeños.
        self._synthesize_safe_stereo_wav(self.path_denied, [
            (440.0, 0.12, 0.45, 3.5),
            (0.0,   0.05, 0.00, 1.0),
            (349.2, 0.22, 0.45, 3.0),
        ])

    def _synthesize_safe_stereo_wav(self, filepath, tone_specs, sample_rate=48000):
        try:
            all_frames = []
            for (freq, duration, peak_amp, decay_rate) in tone_specs:
                n_samples = int(sample_rate * duration)
                for i in range(n_samples):
                    t = float(i) / sample_rate
                    # Envolvente con rampa de ataque de 20 ms para evitar picos de corriente (anti-pop)
                    env = math.exp(-decay_rate * (t / duration)) if duration > 0 else 0
                    if t < 0.020:
                        env *= (t / 0.020)

                    if freq > 0:
                        # Onda senoidal pura suave
                        val = math.sin(2.0 * math.pi * freq * t)
                    else:
                        val = 0.0

                    sample_val = int(32767.0 * peak_amp * env * val)
                    sample_val = max(-32768, min(32767, sample_val))
                    all_frames.append(struct.pack('<hh', sample_val, sample_val))

            with wave.open(filepath, 'wb') as wf:
                wf.setnchannels(2)
                wf.setsampwidth(2)
                wf.setframerate(sample_rate)
                wf.writeframes(b''.join(all_frames))

            logger.info(f"[AUDIO] Audio seguro generado: {filepath}")
        except Exception as e:
            logger.error(f"[AUDIO] Error generando {filepath}: {e}")

    def _play_async(self, filepath):
        def run():
            if not os.path.exists(filepath):
                return
            env = dict(os.environ, XDG_RUNTIME_DIR="/run/user/1000")
            with self._play_lock:
                # Cortar sonido previo (ej. beep de lectura) si aún está sonando
                if self._active_proc and self._active_proc.poll() is None:
                    try:
                        self._active_proc.terminate()
                        self._active_proc.wait(timeout=0.3)
                    except Exception:
                        pass
                try:
                    proc = subprocess.Popen(
                        ["aplay", "-q", "-D", "sysdefault:CARD=vc4hdmi", filepath],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                    self._active_proc = proc
                except Exception:
                    proc = None

            if proc is not None:
                ret = proc.wait(timeout=3)
                if ret != 0:
                    subprocess.run(
                        ["pw-play", filepath],
                        env=env,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=3,
                    )

        threading.Thread(target=run, daemon=True).start()

    def play_card_read(self):
        self._play_async(self.path_read)

    def play_access_granted(self):
        self._play_async(self.path_granted)

    def play_access_denied(self):
        self._play_async(self.path_denied)


if __name__ == "__main__":
    import time
    p = SoundPlayer()
    print("Probando sonido seguro de denegado...")
    p.play_access_denied()
    time.sleep(1)
    print("Probando sonido seguro de concedido...")
    p.play_access_granted()
