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
        self.path_warning = os.path.join(SOUNDS_DIR, "access_warning.wav")
        self.path_denied  = os.path.join(SOUNDS_DIR, "access_denied.wav")
        self._play_lock   = threading.Lock()
        self._active_proc = None

        self._ensure_sound_files()
        self._ensure_hdmi_sink()

    def _ensure_hdmi_sink(self):
        """Ajusta el volumen de salida al máximo limpio (0.0 dB) para máxima claridad."""
        def task():
            try:
                subprocess.run(["amixer", "-c", "1", "sset", "PCM", "100%", "unmute"], capture_output=True, timeout=2)
                subprocess.run(["amixer", "-c", "0", "sset", "PCM", "100%", "unmute"], capture_output=True, timeout=2)

                env = dict(os.environ, XDG_RUNTIME_DIR="/run/user/1000")
                res = subprocess.run(["wpctl", "status"], capture_output=True, text=True, env=env, timeout=2)
                for line in res.stdout.splitlines():
                    if "HDMI" in line and ("Audio" in line or "vc4" in line or "Audio Interno" in line):
                        parts = line.strip().replace("*", "").strip().split(".")
                        if parts and parts[0].isdigit():
                            sink_id = parts[0]
                            subprocess.run(["wpctl", "set-default", sink_id], env=env, timeout=2)
                            subprocess.run(["wpctl", "set-volume", sink_id, "1.00"], env=env, timeout=2)
                            subprocess.run(["wpctl", "set-mute", sink_id, "0"], env=env, timeout=2)
                            return

                subprocess.run(["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", "1.00"], env=env, timeout=2)
                subprocess.run(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "0"], env=env, timeout=2)
            except Exception as e:
                logger.debug(f"[AUDIO] Configurando volumen: {e}")

        threading.Thread(target=task, daemon=True).start()

    def _ensure_sound_files(self):
        """Regenera los archivos de audio con mayor volumen y presencia acústica."""
        for path in (self.path_read, self.path_granted, self.path_warning, self.path_denied):
            if os.path.exists(path):
                try:
                    os.remove(path)
                except Exception:
                    pass

        # 1. Bip de lectura: tick claro (1318 Hz, 50 ms)
        self._synthesize_safe_stereo_wav(self.path_read, [
            (1318.51, 0.050, 0.72, 3.5, True, False),
        ])

        # 2. Acceso Concedido normal: Arpegio potente y cristalino (Sol5 -> Si5 -> Re6 -> Sol6)
        self._synthesize_safe_stereo_wav(self.path_granted, [
            (783.99,  0.085, 0.88, 1.5, True, False),
            (987.77,  0.085, 0.90, 1.5, True, False),
            (1174.66, 0.095, 0.92, 1.5, True, False),
            (1567.98, 0.340, 0.95, 2.2, True, False),
        ])

        # 3. Aviso pocos días (warning): Doble toque fuerte + caída simpática "oo-oh"
        self._synthesize_safe_stereo_wav(self.path_warning, [
            (987.77,  0.110, 0.92, 1.4, True, False),
            (0.0,     0.035, 0.00, 1.0, False, False),
            (987.77,  0.110, 0.92, 1.4, True, False),
            (0.0,     0.045, 0.00, 1.0, False, False),
            (1174.66, 0.145, 0.94, 1.4, True, False),
            (783.99,  0.300, 0.95, 1.8, True, True),
        ])

        # 4. Acceso Denegado: Trombón cómico potente "wah-wah-wah-waaaah" (siempre >= 415 Hz)
        self._synthesize_safe_stereo_wav(self.path_denied, [
            (587.33, 0.175, 0.92, 1.3, True, False),
            (0.0,    0.035, 0.00, 1.0, False, False),
            (554.37, 0.175, 0.92, 1.3, True, False),
            (0.0,    0.035, 0.00, 1.0, False, False),
            (523.25, 0.175, 0.92, 1.3, True, False),
            (0.0,    0.035, 0.00, 1.0, False, False),
            (440.00, 0.480, 0.95, 1.4, True, True),
        ])

    def _synthesize_safe_stereo_wav(self, filepath, tone_specs, sample_rate=48000):
        try:
            all_frames = []
            tanh_norm = math.tanh(1.45)
            for spec in tone_specs:
                freq, duration, peak_amp, decay_rate = spec[0], spec[1], spec[2], spec[3]
                rich_harmonics = spec[4] if len(spec) > 4 else False
                vibrato = spec[5] if len(spec) > 5 else False
                n_samples = int(sample_rate * duration)
                phase = 0.0
                for i in range(n_samples):
                    t = float(i) / sample_rate
                    # Envolvente con sostenimiento firme (55%) y decaimiento suave (sin clics)
                    rel = (t / duration) if duration > 0 else 1.0
                    env = 1.0 if rel < 0.55 else math.exp(-decay_rate * ((rel - 0.55) / 0.45))
                    if t < 0.014:
                        env *= (t / 0.014)
                    elif duration - t < 0.012:
                        env *= max(0.0, (duration - t) / 0.012)

                    if freq > 0:
                        inst_freq = freq * (1.0 + 0.035 * math.sin(2.0 * math.pi * 6.5 * t)) if vibrato else freq
                        phase += 2.0 * math.pi * inst_freq / sample_rate
                        if rich_harmonics:
                            # Armónicos en medios/agudos + compresión suave para máxima sonoridad en altavoz pequeño
                            raw = (
                                0.68 * math.sin(phase)
                                + 0.22 * math.sin(2.0 * phase)
                                + 0.10 * math.sin(3.0 * phase)
                            )
                            val = math.tanh(1.45 * raw) / tanh_norm
                        else:
                            val = math.sin(phase)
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

    def play_access_warning(self):
        self._play_async(self.path_warning)

    def play_access_denied(self):
        self._play_async(self.path_denied)


if __name__ == "__main__":
    import time
    p = SoundPlayer()
    print("Probando sonido denegado...")
    p.play_access_denied()
    time.sleep(1.3)
    print("Probando sonido aviso pocos días...")
    p.play_access_warning()
    time.sleep(1.1)
    print("Probando sonido concedido...")
    p.play_access_granted()
