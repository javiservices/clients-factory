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
        """Ajusta el volumen de salida al 85% para máxima claridad sin sobrecargar la fuente 5V."""
        def task():
            try:
                subprocess.run(["amixer", "-c", "1", "sset", "PCM", "85%", "unmute"], capture_output=True, timeout=2)
                subprocess.run(["amixer", "-c", "0", "sset", "PCM", "85%", "unmute"], capture_output=True, timeout=2)

                env = dict(os.environ, XDG_RUNTIME_DIR="/run/user/1000")
                res = subprocess.run(["wpctl", "status"], capture_output=True, text=True, env=env, timeout=2)
                for line in res.stdout.splitlines():
                    if "HDMI" in line and ("Audio" in line or "vc4" in line or "Audio Interno" in line):
                        parts = line.strip().replace("*", "").strip().split(".")
                        if parts and parts[0].isdigit():
                            sink_id = parts[0]
                            subprocess.run(["wpctl", "set-default", sink_id], env=env, timeout=2)
                            subprocess.run(["wpctl", "set-volume", sink_id, "0.85"], env=env, timeout=2)
                            subprocess.run(["wpctl", "set-mute", sink_id, "0"], env=env, timeout=2)
                            return

                subprocess.run(["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", "0.85"], env=env, timeout=2)
                subprocess.run(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "0"], env=env, timeout=2)
            except Exception as e:
                logger.debug(f"[AUDIO] Configurando volumen: {e}")

        threading.Thread(target=task, daemon=True).start()

    def _ensure_sound_files(self):
        """Regenera sonidos claros e inequívocos (OK, Warning y Error) con consumo seguro."""
        for path in (self.path_read, self.path_granted, self.path_warning, self.path_denied):
            if os.path.exists(path):
                try:
                    os.remove(path)
                except Exception:
                    pass

        # 1. Lectura de tarjeta: micro-tick limpio
        self._synthesize_safe_stereo_wav(self.path_read, [
            (1396.91, 0.040, 0.55, 4.0, "chime"),
        ])

        # 2. OK (Acceso Concedido): Campanilla cristalina ascendente estilo Apple Pay (Do6 -> Sol6)
        self._synthesize_safe_stereo_wav(self.path_granted, [
            (1046.50, 0.080, 0.76, 3.0, "chime"),
            (0.0,     0.022, 0.00, 1.0, "sine"),
            (1567.98, 0.310, 0.80, 4.2, "chime"),
        ])

        # 3. WARNING (Pocos días / pases): Alerta bitono doble de precaución ("PI-PU ... PI-PU")
        self._synthesize_safe_stereo_wav(self.path_warning, [
            (880.00,  0.095, 0.80, 1.4, "alert"),
            (659.25,  0.115, 0.78, 1.6, "alert"),
            (0.0,     0.085, 0.00, 1.0, "sine"),
            (880.00,  0.095, 0.80, 1.4, "alert"),
            (659.25,  0.155, 0.78, 2.0, "alert"),
        ])

        # 4. ERROR (Acceso Denegado): Triple klaxon/buzzer disonante estilo alarma de error rotunda (>= 330 Hz)
        self._synthesize_safe_stereo_wav(self.path_denied, [
            ((415.30, 587.33), 0.145, 0.86, 0.8, "klaxon"),
            (0.0,              0.045, 0.00, 1.0, "sine"),
            ((415.30, 587.33), 0.145, 0.86, 0.8, "klaxon"),
            (0.0,              0.045, 0.00, 1.0, "sine"),
            ((369.99, 523.25), 0.450, 0.88, 1.0, "klaxon_drop"),
        ])

    def _synthesize_safe_stereo_wav(self, filepath, tone_specs, sample_rate=48000):
        try:
            all_frames = []
            tanh_buzz = math.tanh(1.60)
            tanh_alert = math.tanh(1.30)
            tanh_klaxon = math.tanh(2.15)
            for freq_spec, duration, peak_amp, decay_rate, timbre in tone_specs:
                n_samples = int(sample_rate * duration)
                freqs = freq_spec if isinstance(freq_spec, (tuple, list)) else (freq_spec,)
                phases = [0.0] * len(freqs)
                for i in range(n_samples):
                    t = float(i) / sample_rate
                    rel = (t / duration) if duration > 0 else 1.0

                    if timbre == "chime":
                        # Ataque rápido tipo campana y decaimiento natural limpio
                        env = math.exp(-decay_rate * rel)
                    elif timbre in ("klaxon", "klaxon_drop"):
                        # Pegada constante al 80% de la nota para que el klaxon golpee fuerte
                        env = 1.0 if rel < 0.80 else math.exp(-decay_rate * ((rel - 0.80) / 0.20))
                    else:
                        # Sostenimiento firme (60%) para alertas/buzzers claros
                        env = 1.0 if rel < 0.60 else math.exp(-decay_rate * ((rel - 0.60) / 0.40))

                    if t < 0.012:
                        env *= (t / 0.012)
                    elif duration - t < 0.012:
                        env *= max(0.0, (duration - t) / 0.012)

                    if freqs[0] > 0:
                        pitch_mul = (1.0 - 0.11 * rel) if timbre == "klaxon_drop" else 1.0
                        if timbre in ("klaxon", "klaxon_drop"):
                            # Acorde disonante con armónicos estilo bocina/klaxon saturada suavemente
                            mix = 0.0
                            for idx, f0 in enumerate(freqs):
                                phases[idx] += 2.0 * math.pi * (f0 * pitch_mul) / sample_rate
                                ph = phases[idx]
                                voice = (
                                    0.56 * math.sin(ph)
                                    + 0.26 * math.sin(2.0 * ph)
                                    + 0.12 * math.sin(3.0 * ph)
                                    + 0.06 * math.sin(4.0 * ph)
                                )
                                mix += voice / len(freqs)
                            val = math.tanh(2.15 * mix) / tanh_klaxon
                        else:
                            phases[0] += 2.0 * math.pi * freqs[0] / sample_rate
                            ph = phases[0]
                            if timbre == "chime":
                                val = (
                                    0.78 * math.sin(ph)
                                    + 0.16 * math.sin(2.0 * ph)
                                    + 0.06 * math.sin(3.0 * ph)
                                )
                            elif timbre == "alert":
                                raw = 0.72 * math.sin(ph) + 0.22 * math.sin(2.0 * ph) + 0.06 * math.sin(3.0 * ph)
                                val = math.tanh(1.30 * raw) / tanh_alert
                            elif timbre == "buzzer":
                                raw = 0.58 * math.sin(ph) + 0.28 * math.sin(2.0 * ph) + 0.14 * math.sin(3.0 * ph)
                                val = math.tanh(1.60 * raw) / tanh_buzz
                            else:
                                val = math.sin(ph)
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
