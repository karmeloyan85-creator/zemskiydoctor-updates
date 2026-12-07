"""Локальная диктовка Конструктора карт, без установки пакетов при работе."""
import csv
import logging
import os
import re
import threading
from pathlib import Path

SAMPLE_RATE = 16000
MAX_SECONDS = 120
DICT_CSV = os.path.join(os.path.dirname(__file__), "словарь_диктовки.csv")
USER_DICT = Path.home() / "Library" / "Application Support" / "Конструктор карт" / "словарь_диктовки.csv"


def load_dictionary(path=DICT_CSV):
    terms = {}
    paths = [path, USER_DICT] if path == DICT_CSV else [path]
    for source in paths:
        try:
            with open(source, encoding="utf-8-sig", newline="") as f:
                for row in csv.reader(f, delimiter=";"):
                    if len(row) == 2 and row[0].strip() and row[1].strip():
                        terms[row[0].strip().lower()] = row[1].strip()
        except (OSError, UnicodeError):
            pass
    return list(terms.items())


def apply_dictionary(text, terms=None):
    terms = load_dictionary() if terms is None else terms
    corrections = {w.lower().replace("ё", "е"): r for w, r in terms}
    if not corrections:
        return text
    patterns = ["".join("[её]" if c == "е" else re.escape(c) for c in w)
                for w in sorted(corrections, key=len, reverse=True)]

    def correct(m):
        old = m[0]
        new = corrections[old.lower().replace("ё", "е")]
        if old.isupper():
            return new.upper()
        if old[0].isupper():
            return new[:1].upper() + new[1:]
        return new

    return re.sub(r"(?<!\w)(?:" + "|".join(patterns) + r")(?!\w)", correct, text, flags=re.IGNORECASE)


class Dictation:
    """Старт/стоп в главном потоке. Обработчики результата пишут в очередь GUI."""

    def __init__(self, on_text, on_state, on_error=None):
        self.on_text = on_text
        self.on_state = on_state
        self.on_error = on_error or (lambda _: None)
        self._audio = []
        self._frames = 0
        self._stream = None
        self._thread = None
        self._engine = None
        self.recording = False

    def toggle(self):
        if self._thread is not None and self._thread.is_alive():
            return
        if self.recording:
            self._stop()
        else:
            self._start()

    def _start(self):
        try:
            import sounddevice as sd
            from whisper_engine import require_local_model
            # Проверяем комплект до включения микрофона, а не после диктовки.
            require_local_model()
        except Exception as exc:
            logging.warning("Диктовка недоступна: %s", type(exc).__name__)
            self.on_error(f"Комплект диктовки не загрузился ({type(exc).__name__}). Текст можно набрать вручную.")
            return
        self._audio = []
        self._frames = 0
        try:
            self._stream = sd.InputStream(samplerate=SAMPLE_RATE, channels=1,
                                          dtype="int16", callback=self._callback)
            self.recording = True
            self._stream.start()
        except Exception as exc:
            self.cancel()
            logging.warning("Микрофон недоступен: %s", type(exc).__name__)
            self.on_error("Микрофон недоступен. Проверьте разрешение в настройках macOS → Конфиденциальность и безопасность → Микрофон.")
            return
        self.on_state("record")

    def _callback(self, indata, frames, time_info, status):
        count = min(frames, SAMPLE_RATE * MAX_SECONDS - self._frames)
        if self.recording and count > 0:
            self._audio.append(indata[:count].copy())
            self._frames += count

    def finish_if_full(self):
        if self.recording and self._frames >= SAMPLE_RATE * MAX_SECONDS:
            self._stop()

    def _close_stream(self):
        self.recording = False
        stream, self._stream = self._stream, None
        if stream is not None:
            try:
                stream.close()
            except Exception as exc:
                logging.warning("Закрытие микрофона: %s", type(exc).__name__)

    def cancel(self):
        self._close_stream()
        self._audio = []

    def _stop(self):
        self.on_state("busy")
        self._close_stream()
        audio, self._audio = self._audio, []
        self._thread = threading.Thread(target=self._transcribe, args=(audio,), daemon=True)
        self._thread.start()

    def _transcribe(self, audio_chunks):
        text, error = "", None
        try:
            if audio_chunks:
                import numpy as np
                from whisper_engine import Engine
                if self._engine is None:
                    self._engine = Engine()
                pcm = np.concatenate(audio_chunks, axis=0).reshape(-1)[:SAMPLE_RATE * MAX_SECONDS]
                text = apply_dictionary(self._engine.transcribe(pcm, sample_rate=SAMPLE_RATE)).strip()
        except Exception as exc:
            self._engine = None
            logging.warning("Сбой распознавания: %s", type(exc).__name__)
            error = "Речь не удалось распознать. Уже набранный текст сохранён в поле."
        self.on_state("idle")
        if text:
            self.on_text(text)
        else:
            self.on_error(error or "Речь не распознана. Подойдите ближе к микрофону и попробуйте снова.")
