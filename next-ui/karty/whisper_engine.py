"""Локальный движок распознавания (faster-whisper, офлайн)."""
from pathlib import Path

import numpy as np

MODEL_DIR = Path(__file__).resolve().parent / "models" / "small"
MODEL_FILES = ("model.bin", "config.json", "tokenizer.json", "vocabulary.txt")


def require_local_model(path=None):
    path = Path(path) if path is not None else MODEL_DIR
    for name in MODEL_FILES:
        file = path / name
        if not file.is_file() or not file.stat().st_size:
            raise FileNotFoundError(name)
    return path

DENTAL_PROMPT = (
    "Стоматологический протокол: кариес, кариозная полость, дентин, эмаль, "
    "пульпа, пульпарная камера, гиперемированная, бледно-розового цвета, "
    "зубной налёт, зубной камень, пародонтит, гингивит, периодонтит, "
    "периапикальный, рентген, ОПТГ, свищ, анестезия, коффердам, "
    "эндодонтическая обработка, пломбирование, фотополимер, гутаперча, "
    "коронка, имплантат, абатмент, синус-лифтинг, удаление зуба, "
    "резец, клык, премоляр, моляр."
)


class Engine:
    def __init__(self, model_dir=None, compute_type="int8", language="ru",
                 prompt=DENTAL_PROMPT):
        self.model_dir = model_dir
        self.compute_type = compute_type
        self.language = language
        self.prompt = prompt
        self._model = None

    @property
    def model(self):
        if self._model is None:
            from faster_whisper import WhisperModel
            model = require_local_model(self.model_dir)
            self._model = WhisperModel(str(model), device="cpu",
                                       compute_type=self.compute_type,
                                       local_files_only=True)
        return self._model

    def transcribe(self, audio_int16, sample_rate=16000):
        if audio_int16 is None or len(audio_int16) == 0:
            return ""
        audio = audio_int16.astype(np.float32) / 32768.0
        segments, _info = self.model.transcribe(
            audio, language=self.language, beam_size=5, vad_filter=True,
            vad_parameters={"min_silence_duration_ms": 500},
            initial_prompt=self.prompt or None)
        return " ".join(seg.text.strip() for seg in segments).strip()
