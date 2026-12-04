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
SOUND_ENABLED = False  # Desactivado para evitar apagados/caídas de tensión en la pantalla por consumo de audio


class SoundPlayer:
    """Gestiona y reproduce efectos sonoros (desactivable vía SOUND_ENABLED)."""

    def __init__(self, enabled: bool = SOUND_ENABLED):
        self.enabled      = enabled
        self.path_read    = os.path.join(SOUNDS_DIR, "card_read.wav")
        self.path_granted = os.path.join(SOUNDS_DIR, "access_granted.wav")
        self.path_warning = os.path.join(SOUNDS_DIR, "access_warning.wav")
        self.path_denied  = os.path.join(SOUNDS_DIR, "access_denied.wav")
        self._play_lock   = threading.Lock()
        self._active_proc = None

        if self.enabled:
            os.makedirs(SOUNDS_DIR, exist_ok=True)
            self._ensure_sound_files()
            self._ensure_hdmi_sink()
        else:
            self._mute_all()
            logger.info("[AUDIO] Audio desactivado (modo silencioso para proteger la pantalla).")

    def _mute_all(self):
        """Silencia las salidas de audio HDMI/jack para evitar consumo eléctrico del altavoz."""
        def task():
            try:
                subprocess.run(["amixer", "-c", "1", "sset", "PCM", "0%", "mute"], capture_output=True, timeout=2)
                subprocess.run(["amixer", "-c", "0", "sset", "PCM", "0%", "mute"], capture_output=True, timeout=2)
                env = dict(os.environ, XDG_RUNTIME_DIR="/run/user/1000")
                subprocess.run(["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", "0.00"], env=env, capture_output=True, timeout=2)
                subprocess.run(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "1"], env=env, capture_output=True, timeout=2)
            except Exception as e:
                logger.debug(f"[AUDIO] Silenciando salidas: {e}")

        threading.Thread(target=task, daemon=True).start()

    def _ensure_hdmi_sink(self):
        """Ajusta el volumen de salida al 80% para buena potencia sin provocar caídas de tensión."""
        def task():
            try:
                subprocess.run(["amixer", "-c", "1", "sset", "PCM", "80%", "unmute"], capture_output=True, timeout=2)
                subprocess.run(["amixer", "-c", "0", "sset", "PCM", "80%", "unmute"], capture_output=True, timeout=2)

                env = dict(os.environ, XDG_RUNTIME_DIR="/run/user/1000")
                res = subprocess.run(["wpctl", "status"], capture_output=True, text=True, env=env, timeout=2)
                for line in res.stdout.splitlines():
                    if "HDMI" in line and ("Audio" in line or "vc4" in line or "Audio Interno" in line):
                        parts = line.strip().replace("*", "").strip().split(".")
                        if parts and parts[0].isdigit():
                            sink_id = parts[0]
                            subprocess.run(["wpctl", "set-default", sink_id], env=env, timeout=2)
                            subprocess.run(["wpctl", "set-volume", sink_id, "0.80"], env=env, timeout=2)
                            subprocess.run(["wpctl", "set-mute", sink_id, "0"], env=env, timeout=2)
                            return

                subprocess.run(["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", "0.80"], env=env, timeout=2)
                subprocess.run(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "0"], env=env, timeout=2)
            except Exception as e:
                logger.debug(f"[AUDIO] Configurando volumen: {e}")

        threading.Thread(target=task, daemon=True).start()

    def _ensure_sound_files(self):
        """Regenera sonidos claros (OK, Warning y Error) con formas de onda ligeras anti-brownout."""
        for path in (self.path_read, self.path_granted, self.path_warning, self.path_denied):
            if os.path.exists(path):
                try:
                    os.remove(path)
                except Exception:
                    pass

        # 1. Lectura de tarjeta: micro-tick limpio
        self._synthesize_safe_stereo_wav(self.path_read, [
            (1396.91, 0.040, 0.52, 4.0, "chime"),
        ])

        # 2. OK (Acceso Concedido): Campanilla cristalina ascendente (Do6 -> Sol6)
        self._synthesize_safe_stereo_wav(self.path_granted, [
            (1046.50, 0.080, 0.74, 3.0, "chime"),
            (0.0,     0.022, 0.00, 1.0, "sine"),
            (1567.98, 0.300, 0.78, 4.2, "chime"),
        ])

        # 3. WARNING (Pocos días / pases): Alerta bitono doble de precaución ("PI-PU ... PI-PU")
        self._synthesize_safe_stereo_wav(self.path_warning, [
            (880.00,  0.090, 0.74, 2.2, "alert"),
            (659.25,  0.110, 0.72, 2.5, "alert"),
            (0.0,     0.080, 0.00, 1.0, "sine"),
            (880.00,  0.090, 0.74, 2.2, "alert"),
            (659.25,  0.145, 0.72, 3.0, "alert"),
        ])

        # 4. ERROR (Acceso Denegado): Triple pulso descendente disonante (>= 523 Hz, decaimiento rápido anti-brownout)
        self._synthesize_safe_stereo_wav(self.path_denied, [
            (739.99,  0.095, 0.70, 2.6, "error_chime"),
            (0.0,     0.055, 0.00, 1.0, "sine"),
            (622.25,  0.095, 0.70, 2.6, "error_chime"),
            (0.0,     0.055, 0.00, 1.0, "sine"),
            (523.25,  0.220, 0.72, 3.2, "error_chime"),
        ])

    def _synthesize_safe_stereo_wav(self, filepath, tone_specs, sample_rate=48000):
        try:
            all_frames = []
            for freq, duration, peak_amp, decay_rate, timbre in tone_specs:
                n_samples = int(sample_rate * duration)
                phase = 0.0
                for i in range(n_samples):
                    t = float(i) / sample_rate
                    rel = (t / duration) if duration > 0 else 1.0

                    # Decaimiento exponencial suave en todos los sonidos para minimizar consumo pico RMS
                    env = math.exp(-decay_rate * rel)
                    if t < 0.016:
                        env *= (t / 0.016)
                    elif duration - t < 0.014:
                        env *= max(0.0, (duration - t) / 0.014)

                    if freq > 0:
                        phase += 2.0 * math.pi * freq / sample_rate
                        if timbre == "chime":
                            val = 0.78 * math.sin(phase) + 0.16 * math.sin(2.0 * phase) + 0.06 * math.sin(3.0 * phase)
                        elif timbre == "error_chime":
                            # Armónico impar suave para carácter áspero de error sin compresión ni subgraves
                            val = 0.72 * math.sin(phase) + 0.20 * math.sin(2.0 * phase) + 0.08 * math.sin(3.0 * phase)
                        elif timbre == "alert":
                            val = 0.76 * math.sin(phase) + 0.24 * math.sin(2.0 * phase)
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
        if not self.enabled:
            return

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
