#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Чистая логика сортировщика фото Карена для Элит-Стом."""
from __future__ import annotations

import ast
import datetime as dt
import re
from typing import Any

KAREN_EMPLOYEE_ID = 76


def _minutes(value: str) -> int:
    hour, minute = value.split(":")[:2]
    return int(hour) * 60 + int(minute)


def _client_dict(value: Any) -> dict:
    if isinstance(value, dict):
        return value
    if isinstance(value, str) and value.lstrip().startswith("{"):
        try:
            parsed = ast.literal_eval(value)
            return parsed if isinstance(parsed, dict) else {}
        except (ValueError, SyntaxError):
            return {}
    return {}


def extract_my_appointments(day: dict, employee_id: int = KAREN_EMPLOYEE_ID) -> list[dict]:
    """Оставляет из расписания только приёмы Карена и нормализует поля."""
    result = []
    for item in day.get("appointments", []) or []:
        item_id = str(item.get("employeeID", ""))
        doctor = str(item.get("employeeName", ""))
        if item_id != str(employee_id) and "Мелоян" not in doctor:
            continue
        start = str(item.get("startTime", ""))[:5]
        end = str(item.get("endTime", ""))[:5]
        try:
            start_min, end_min = _minutes(start), _minutes(end)
        except (ValueError, AttributeError):
            continue
        client = _client_dict(item.get("client"))
        name_parts = [
            str(client.get(k, "")).strip()
            for k in ("lastname", "firstname", "patronymic")
        ]
        patient = " ".join(p for p in name_parts if p) or "Без имени"
        result.append(
            {
                "visit_id": item.get("visitID") or item.get("id"),
                "start": start,
                "end": end,
                "start_min": start_min,
                "end_min": end_min,
                "patient": patient,
                "doctor": doctor,
                "service": str(item.get("comment") or "").strip(),
            }
        )
    return sorted(result, key=lambda row: (row["start_min"], row["end_min"]))


def match_photo_to_appointment(
    minute_of_day: int,
    appointments: list[dict],
    before_min: int = 15,
    after_min: int = 30,
) -> dict | None:
    """Находит приём Карена по времени фото; чужое время возвращает None."""
    exact = [a for a in appointments if a["start_min"] <= minute_of_day <= a["end_min"]]
    if exact:
        return min(exact, key=lambda a: abs(minute_of_day - (a["start_min"] + a["end_min"]) / 2))
    nearby = [
        a
        for a in appointments
        if a["start_min"] - before_min <= minute_of_day <= a["end_min"] + after_min
    ]
    if not nearby:
        return None

    def distance(row: dict) -> int:
        if minute_of_day < row["start_min"]:
            return row["start_min"] - minute_of_day
        return minute_of_day - row["end_min"]

    return min(nearby, key=distance)


def patient_folder_name(appointment: dict) -> str:
    """Безопасное имя папки: ЧЧ-ММ_Фамилия Имя."""
    raw = f"{appointment['start'].replace(':', '-')}_{appointment['patient']}"
    safe = re.sub(r'[\\/:*?"<>|]', "_", raw)
    safe = re.sub(r"_\s+_", "_", safe)
    safe = re.sub(r"\s+", " ", safe).strip(" .")
    return safe[:120] or "Без_имени"


def parse_metadata_datetime(text: str, local_tz: dt.tzinfo | None = None) -> dt.datetime | None:
    """Парсит дату macOS mdls/exiftool и переводит в локальный часовой пояс."""
    local_tz = local_tz or dt.datetime.now().astimezone().tzinfo
    value = text.strip().replace("T", " ")
    match = re.search(
        r"(\d{4})[-:](\d{2})[-:](\d{2})\s+(\d{2}):(\d{2})(?::(\d{2}))?(?:\s*([+-]\d{4}|Z))?",
        value,
    )
    if not match:
        return None
    year, month, day, hour, minute = map(int, match.groups()[:5])
    second = int(match.group(6) or 0)
    zone = match.group(7)
    if zone == "Z":
        source_tz = dt.timezone.utc
    elif zone:
        sign = 1 if zone[0] == "+" else -1
        offset = dt.timedelta(hours=int(zone[1:3]), minutes=int(zone[3:5])) * sign
        source_tz = dt.timezone(offset)
    else:
        source_tz = local_tz
    parsed = dt.datetime(year, month, day, hour, minute, second, tzinfo=source_tz)
    return parsed.astimezone(local_tz)


def _safe(text: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\n\r\t]', " ", str(text))
    return re.sub(r"\s+", " ", cleaned).strip(" .") or ""


def _stage(row: dict) -> str:
    """Короткое название этапа из комментария приёма (осмотр / примерка / сдача ...)."""
    service = str(row.get("service") or "").strip()
    return _safe(service)[:60]


def patient_history_key(clinic: str, patient: str) -> tuple[str, str]:
    return (clinic, patient)


def build_patient_index(schedules: dict) -> dict:
    """{(клиника, пациент): [приёмы по датам]} — история визитов по каждой клинике."""
    index: dict[tuple[str, str], list[dict]] = {}
    for day, per_clinic in schedules.items():
        for clinic, rows in per_clinic.items():
            for row in rows:
                row = dict(row)
                row.setdefault("date", day)
                index.setdefault(patient_history_key(clinic, row["patient"]), []).append(row)
    for chain in index.values():
        chain.sort(key=lambda row: (row["date"], row["start_min"]))
    return index


def visit_number(row: dict, chain: list[dict]) -> int:
    for position, item in enumerate(chain, 1):
        if item is row or (
            item.get("date") == row.get("date") and item.get("start") == row.get("start")
        ):
            return position
    return 1


def visit_destination_name(row: dict, chain: list[dict]) -> str:
    """Имя папки визита: визит-N_ГГГГ-ММ-ДД_этап."""
    number = visit_number(row, chain)
    stage = _stage(row)
    parts = [f"визит-{number}", row.get("date", "без-даты")]
    if stage:
        parts.append(stage)
    name = "_".join(parts)
    return name[:120]


def patient_card_text(patient: str, chain: list[dict], clinic: str = "") -> str:
    lines = [f"КАРТА ВИЗИТОВ — {patient}" + (f" · {clinic}" if clinic else ""), "=" * 55, ""]
    for position, row in enumerate(chain, 1):
        stage = _stage(row) or "визит"
        lines.append(f"визит {position} · {row.get('date','')} · {row['start']}–{row['end']} · {stage}")
    lines.append("")
    lines.append(f"Всего визитов: {len(chain)}")
    return "\n".join(lines) + "\n"
