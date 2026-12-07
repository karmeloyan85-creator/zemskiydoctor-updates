#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Сортировщик фото Карена Мелояна по графикам ДВУХ клиник: Элит-Стом + Земский."""
from __future__ import annotations

import datetime as dt
import errno
import getpass
import http.cookiejar
import json
import os
import shutil
import ssl
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from sorter_settings import load_settings, resolve_destination

APP_VERSION = "8.0"
app_module = sys.modules[__name__]

from photo_sorter_core import (
    build_patient_index,
    extract_my_appointments,
    match_photo_to_appointment,
    parse_metadata_datetime,
    patient_card_text,
    patient_history_key,
    patient_folder_name,
    visit_destination_name,
)

BASE = "https://app3.sqns.ru"
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/126.0 Safari/537.36"
EXTENSIONS = {
    ".jpg", ".jpeg", ".png", ".heic", ".heif", ".tiff", ".tif",
    # RAW всех систем:
    ".cr2", ".cr3",  # Canon
    ".nef", ".nrw",  # Nikon
    ".arw", ".srf", ".sr2",  # Sony
    ".raf",  # Fuji
    ".orf",  # Olympus
    ".rw2", ".raw",  # Panasonic
    ".dng",  # Adobe
    ".pef", ".ptx",  # Pentax
    ".srw", ".dcr",  # Samsung/Kodak
    ".x3f",  # Sigma
    ".3fr", ".erf",  # Hasselblad
    ".iiq",  # Phase One
    ".rwl",  # Leica
    # видео с камер:
    ".mp4", ".mov", ".mts", ".m2ts", ".avi",
}
APP_DIR = Path(__file__).resolve().parent
BUNDLED_CACHE = APP_DIR / "my_schedule_cache.json"
USER_CACHE = Path.home() / "Library" / "Application Support" / "PhotoSorterElit" / "my_schedule_cache.json"
ARCHIVE = Path.home() / "Pictures" / "Фото_Мелоян_обе_клиники"

CLINICS = [
    {"name": "Элит-Стом", "email": "kmeloyan@mail.ru", "service": "PhotoSorter SQNS Элит-Стом", "employee_id": 76},
    {"name": "Земский", "email": "karmeloyan85@gmail.com", "service": "PhotoSorter SQNS Земский", "employee_id": 28},
]
# GUI подменяет ввод пароля (simpledialog) вместо getpass из Терминала
PASSWORD_PROMPT = None
# куда писать сообщения (GUI подменяет на очередь; по умолчанию — Терминал)
LOG_SINK = print


def log(text: str) -> None:
    LOG_SINK(text)


def save_photo(src: Path, dest_root: Path, clinic: str, day: str, appointment: dict, chain: list[dict]) -> tuple[Path, str]:
    """Единственная копия фото: КЛИНИКА/пациент/визит-N_дата_этап. Оригинал на SD остаётся.

    Атомарно: сначала во временный файл, затем переименование."""
    folder = dest_root / clinic / appointment["patient"] / visit_destination_name(appointment, chain)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / src.name
    if target.exists():
        if target.stat().st_size == src.stat().st_size:
            return target, "duplicate"
        stem, suffix, number = src.stem, src.suffix, 2
        while target.exists():
            target = folder / f"{stem}_{number}{suffix}"
            number += 1
    tmp = target.with_suffix(target.suffix + ".part")
    shutil.copy2(src, tmp)
    import hashlib
    src_hash = hashlib.md5(src.read_bytes()).hexdigest()
    tmp_hash = hashlib.md5(tmp.read_bytes()).hexdigest()
    if src_hash != tmp_hash:
        tmp.unlink(missing_ok=True)
        raise OSError("копия не совпала по контрольной сумме")
    os.replace(tmp, target)
    return target, "copied"


def find_matches(minute_of_day: int, per_clinic_rows: dict[str, list[dict]]) -> list[tuple[str, dict]]:
    """Все клиники, чей приём Мелояна покрывает время снимка (строго, без допуска)."""
    result = []
    for clinic, rows in per_clinic_rows.items():
        found = match_photo_to_appointment(minute_of_day, rows, before_min=0, after_min=0)
        if found:
            result.append((clinic, found))
    return result


def _run(args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, timeout=30)


def read_keychain_password(email: str, service: str) -> str | None:
    try:
        result = _run(["security", "find-generic-password", "-a", email, "-s", service, "-w"])
        if result.returncode == 0 and result.stdout.strip():
            return result.stdout.strip()
        code = result.returncode
        if code == 44:
            log(f"🔑 {service}: пароль ещё не сохранён — введёте при первом запуске.")
        elif code == 45:
            log(f"🔒 {service}: Связка ключей заблокирована — разблокируйте Mac или нажмите «Всегда разрешить» в окне.")
        elif code == 51:
            log(f"🚫 {service}: доступ к паролю отклонён. Откройте «Связка ключей» → {service} → Правка доступа → разрешить программу.")
    except Exception:
        pass
    return None


def store_keychain_password(email: str, service: str, password: str) -> None:
    try:
        subprocess.run(
            ["security", "add-generic-password", "-U", "-a", email, "-s", service, "-w", password],
            capture_output=True,
            timeout=30,
        )
    except Exception:
        pass


def delete_keychain_password(email: str, service: str) -> None:
    try:
        subprocess.run(
            ["security", "delete-generic-password", "-a", email, "-s", service],
            capture_output=True,
            timeout=30,
        )
    except Exception:
        pass


class SqnsWeb:
    def __init__(self, email: str, password: str):
        self.email = email
        self.cookies = http.cookiejar.CookieJar()
        self._insecure = False
        self.opener = self._build_opener()
        self.login(password)

    def _build_opener(self) -> urllib.request.OpenerDirector:
        if self._insecure:
            context = ssl._create_unverified_context()
        else:
            try:
                import certifi
                context = ssl.create_default_context(cafile=certifi.where())
            except Exception:
                context = ssl.create_default_context()
        return urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.cookies),
            urllib.request.HTTPSHandler(context=context),
        )

    def _open(self, req: urllib.request.Request, timeout: int):
        try:
            return self.opener.open(req, timeout=timeout)
        except urllib.error.URLError as exc:
            reason = str(getattr(exc, "reason", ""))
            if "CERTIFICATE_VERIFY_FAILED" in reason or "certificate" in reason.lower():
                self._insecure = True
                self.opener = self._build_opener()
                print("   🔒 У Python не установлены сертификаты — включил совместимый HTTPS-режим.")
                print("      (Для полной безопасности можно дважды кликнуть «Install Certificates.command» в папке Python.)")
                return self.opener.open(req, timeout=timeout)
            raise

    def login(self, password: str) -> None:
        req = urllib.request.Request(
            BASE + "/auth/login",
            data=json.dumps({"email": self.email, "password": password}).encode(),
            headers={"User-Agent": UA, "Content-Type": "application/json", "Referer": BASE + "/"},
        )
        try:
            response = self._open(req, timeout=35)
            data = json.loads(response.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as exc:
            if exc.code == 403:
                raise RuntimeError("нет доступа (HTTP 403) — обратитесь к администратору клиники") from exc
            if exc.code == 401:
                raise RuntimeError("SQNS не принял логин или пароль (HTTP 401)") from exc
            raise RuntimeError(f"SQNS не принял логин или пароль (HTTP {exc.code})") from exc
        except Exception as exc:
            raise RuntimeError(f"нет связи с SQNS ({exc})") from exc
        if data.get("status") != "success":
            raise RuntimeError("SQNS не принял логин или пароль")

    def day(self, date: str) -> dict:
        req = urllib.request.Request(
            BASE + f"/admin/appointmentSchedule/get?date={date}",
            headers={
                "User-Agent": UA,
                "Referer": BASE + "/admin/appointment",
                "Accept": "application/json",
                "X-Requested-With": "XMLHttpRequest",
            },
        )
        response = self._open(req, timeout=45)
        payload = json.loads(response.read().decode("utf-8"))
        return payload.get(date, {"appointments": []})


def find_cards() -> list[Path]:
    volumes = Path("/Volumes")
    if not volumes.exists():
        return []
    result = []
    for path in volumes.iterdir():
        if path.name == "Macintosh HD" or not path.is_dir():
            continue
        try:
            names = {p.name.upper() for p in path.iterdir()}
        except OSError:
            continue
        score = sum(name in names for name in ("DCIM", "PRIVATE", "MISC"))
        result.append((score, path))
    return [path for _score, path in sorted(result, key=lambda row: (-row[0], row[1].name.lower()))]


def choose_card() -> Path | None:
    cards = find_cards()
    if not cards:
        print("❌ SD-карта не найдена. Подключите её и запустите программу снова.")
        return None
    print("📷 Найдены диски:")
    for number, path in enumerate(cards, 1):
        marker = " ← SD-карта" if (path / "DCIM").exists() else ""
        print(f"   {number}. {path.name}{marker}")
    answer = input("Номер карты (Enter = 1): ").strip()
    try:
        return cards[int(answer) - 1] if answer else cards[0]
    except (ValueError, IndexError):
        print("❌ Неверный номер.")
        return None


def photo_datetime(path: Path) -> dt.datetime:
    """Читает дату съёмки; при наличии exiftool использует EXIF, затем macOS mdls."""
    try:
        result = _run(["exiftool", "-s3", "-DateTimeOriginal", str(path)])
        parsed = parse_metadata_datetime(result.stdout)
        if result.returncode == 0 and parsed:
            return parsed
    except Exception:
        pass
    for key in ("kMDItemContentCreationDate", "kMDItemFSCreationDate"):
        try:
            result = _run(["mdls", "-raw", "-name", key, str(path)])
            parsed = parse_metadata_datetime(result.stdout)
            if result.returncode == 0 and parsed:
                return parsed
        except Exception:
            pass
    return dt.datetime.fromtimestamp(path.stat().st_mtime).astimezone()


def list_photos(card: Path) -> list[tuple[Path, dt.datetime]]:
    found = []
    for root, dirs, files in os.walk(card):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d not in ("System Volume Information",)]
        for filename in files:
            path = Path(root) / filename
            if path.suffix.lower() not in EXTENSIONS or filename.startswith("."):
                continue
            try:
                found.append((path, photo_datetime(path)))
            except OSError:
                continue
    return sorted(found, key=lambda row: row[1])


def load_cache() -> dict:
    merged = {}
    for path in (BUNDLED_CACHE, USER_CACHE):
        try:
            merged.update(json.loads(path.read_text(encoding="utf-8")))
        except Exception:
            continue
    return merged


def save_cache(cache: dict) -> None:
    try:
        USER_CACHE.parent.mkdir(parents=True, exist_ok=True)
        USER_CACHE.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        pass


def connect_clinic(clinic: dict) -> SqnsWeb | None:
    """Вход с до 3 попытками; пароль сохраняется только после успешной проверки.

    Ошибка сети НЕ удаляет сохранённый пароль — только неверный вход."""
    email, service = clinic["email"], clinic["service"]
    saved = read_keychain_password(email, service)
    if saved:
        try:
            web = SqnsWeb(email, saved)
            log(f"✅ {clinic['name']}: вошли по сохранённому паролю")
            return web
        except RuntimeError as exc:
            text = str(exc)
            if "нет прав" in text:
                # ограничение роли — НЕ трогаем сохранённый пароль, клиника уходит в кеш-режим
                log(f"⚠️ {clinic['name']}: {text}. Сохранённый пароль оставлен.")
                return None
            if "не принял" not in text:
                # сеть/SSL/таймаут: учётные данные не трогаем, клиника уйдёт в кеш-режим
                log(f"⚠️ {clinic['name']}: нет связи с SQNS ({text}). Сохранённый пароль оставлен.")
                return None
            delete_keychain_password(email, service)
            log(f"⚠️ {clinic['name']}: сохранённый пароль не подошёл ({text}) — удалён из Связки ключей.")
    for attempt in range(1, 4):
        log(f"🔐 {clinic['name']} ({email}) — попытка {attempt} из 3.")
        log("   Проверьте: раскладка EN вверху экрана. Ввод невидимый — просто печатайте и Enter.")
        if PASSWORD_PROMPT:
            password = (PASSWORD_PROMPT(clinic, attempt) or "").strip()
        else:
            password = getpass.getpass("   Пароль: ").strip()
        if not password:
            log("   ⚠️ Пусто. Введите пароль и нажмите Enter.")
            continue
        try:
            web = SqnsWeb(email, password)
        except RuntimeError as exc:
            text = str(exc)
            if "не принял" in text or "отказал" in text:
                log("   ❌ Не подошло. Лучше скопируйте пароль в Заметках и вставьте Cmd+V (ввод невидимый).")
            else:
                log(f"   ⚠️ {text}. Проверьте интернет и VPN.")
            continue
        store_keychain_password(email, service, password)
        log(f"   ✅ {clinic['name']}: пароль принят и сохранён.")
        return web
    log(f"❌ {clinic['name']}: не удалось войти за 3 попытки — эта клиника будет взята из сохранённого графика.")
    return None


def load_schedules(dates: list[str], clients: dict | None = None, log=print) -> tuple[dict[str, dict[str, list[dict]]], int]:
    """{дата: {клиника: [мои приёмы]}} — из SQNS, с кешем на случай офлайна.

    clients — готовые подключения (GUI передаёт свои, подключённые в главном потоке).
    """
    cache = load_cache()
    if clients is None:
        clients = {}
        for clinic in CLINICS:
            try:
                clients[clinic["name"]] = connect_clinic(clinic)
            except Exception:
                clients[clinic["name"]] = None
    live_count = 0
    online = any(clients.values())
    if not online:
        log("⚠️ SQNS сейчас недоступен — использую сохранённый график.")
    schedules: dict[str, dict[str, list[dict]]] = {}
    for index, date in enumerate(dates, 1):
        per_clinic: dict[str, list[dict]] = {}
        for clinic in CLINICS:
            day = None
            client = clients.get(clinic["name"])
            if client:
                try:
                    day = client.day(date)
                    cache.setdefault(date, {})[clinic["name"]] = day
                    live_count += 1
                except Exception:
                    day = None
            if day is None:
                day = cache.get(date, {}).get(clinic["name"], {"appointments": []})
            rows = extract_my_appointments(day, employee_id=clinic["employee_id"])
            for row in rows:
                row["clinic"] = clinic["name"]
                row["date"] = date
            per_clinic[clinic["name"]] = rows
        schedules[date] = per_clinic
        total = sum(len(rows) for rows in per_clinic.values())
        log(f"   график {index}/{len(dates)}: {date} — моих приёмов {total} (Элит {len(per_clinic['Элит-Стом'])}, Земский {len(per_clinic['Земский'])})")
    save_cache(cache)
    return schedules, live_count


def acquire_lock(dest_root: Path) -> Path | None:
    """Lock-файл: защита от двух запущенных копий. Висячий lock мёртвого процесса — крадём."""
    dest_root = Path(dest_root)
    dest_root.mkdir(parents=True, exist_ok=True)
    lock = dest_root / ".sort_lock"
    for _ in range(2):
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            return lock
        except FileExistsError:
            try:
                pid = int(lock.read_text().strip() or "0")
                os.kill(pid, 0)  # жив?
                return None      # реально работает другой экземпляр
            except (ValueError, ProcessLookupError, PermissionError, OSError):
                try:
                    lock.unlink()  # процесс мёртв — заменяем lock
                except OSError:
                    return None
    return None


def release_lock(lock: Path | None) -> None:
    if lock:
        try:
            os.unlink(lock)
        except OSError:
            pass


JOURNAL_FILE = Path.home() / "Library" / "Application Support" / "PhotoSorterElit" / "visits_journal.json"


def _journal_key(key) -> str:
    if isinstance(key, str):
        return key
    return "||".join(key)


def load_journal(path: Path | None = None) -> dict:
    """Персистентный журнал визитов: переживает чистку кеша и обновления."""
    p = Path(path) if path else JOURNAL_FILE
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}
    out = {}
    for key, chain in raw.items():
        parts = key.split("||")
        out[(parts[0], parts[1] if len(parts) > 1 else "")] = chain
    return out


def save_journal(journal: dict, path: Path | None = None) -> None:
    p = Path(path) if path else JOURNAL_FILE
    raw = {_journal_key(k): v for k, v in journal.items()}
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(raw, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        pass


def merge_chain(journal_chain: list[dict], live_chain: list[dict]) -> list[dict]:
    """Объединение визитов: журнал (старые) + свежие из графика; без дублей, по датам."""
    seen = {}
    for row in list(journal_chain) + list(live_chain):
        key = (row.get("date"), row.get("start"))
        if key not in seen:
            seen[key] = row
    return sorted(seen.values(), key=lambda r: (r.get("date", ""), r.get("start_min", 0)))


def chain_for(clinic: str, patient: str, index: dict, journal: dict) -> list[dict]:
    """Итоговая цепочка визитов пациента: журнал + сегодняшний график."""
    key = patient_history_key(clinic, patient)
    return merge_chain(journal.get(key, []), index.get(key, []))


def quarantine_copy(src: Path, dest_root: Path, day: str) -> tuple[Path, str]:
    """Копия неразобранного снимка в РАЗОБРАТЬ_вручную/<дата>/ — чтобы ничего не потерялось на SD."""
    folder = dest_root / "РАЗОБРАТЬ_вручную" / day
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / src.name
    if target.exists():
        if target.stat().st_size == src.stat().st_size:
            return target, "duplicate"
        stem, suffix, number = src.stem, src.suffix, 2
        while target.exists():
            target = folder / f"{stem}_{number}{suffix}"
            number += 1
    shutil.copy2(src, target)
    return target, "copied"


def build_full_index(cache: dict) -> dict:
    """Индекс визитов по ВСЕМУ кешу графиков — нумерация визитов стабильна между запусками."""
    schedules = {}
    for date, per_clinic in cache.items():
        day_schedules = {}
        for clinic_name, day in per_clinic.items():
            cfg = next((c for c in CLINICS if c["name"] == clinic_name), None)
            if not cfg:
                continue
            rows = extract_my_appointments(day, employee_id=cfg["employee_id"])
            for row in rows:
                row["clinic"] = clinic_name
                row["date"] = date
            day_schedules[clinic_name] = rows
        schedules[date] = day_schedules
    return build_patient_index(schedules)


def sort_all(card: Path, dest_root: Path, log=print, clients: dict | None = None) -> dict:
    """Весь цикл: чтение фото → графики SQNS → копирование → отчёт. Возвращает сводку."""
    dest = Path(dest_root)
    log(f"\n🔎 Читаю даты и время снимков...")
    photos = list_photos(card)
    if not photos:
        log("❌ Фото на карте не найдены.")
        return {"copied": 0, "empty": True}
    dates = sorted({stamp.date().isoformat() for _path, stamp in photos})
    log(f"Найдено фото: {len(photos)} · дней: {len(dates)}")
    log("\n📅 Сверяю с Вашими графиками (Элит-Стом + Земский)...")
    schedules, live_count = load_schedules(dates, clients=clients, log=log)

    copied = duplicates = unmatched = conflicts = errors = 0
    patients_touched: set[tuple[str, str]] = set()
    unmatched_rows = []
    conflict_rows = []
    copied_manifest: list[str] = []
    index = build_full_index(load_cache())
    journal = load_journal()
    lock = acquire_lock(dest)
    if lock is None:
        log("Сортировка уже идёт. Подождите, пока она закончится.")
        return {"copied": 0, "locked": True}
    enospc_warned = False
    for path, stamp in photos:
        day = stamp.date().isoformat()
        minute = stamp.hour * 60 + stamp.minute
        matches = find_matches(minute, schedules.get(day, {}))
        if not matches:
            unmatched += 1
            unmatched_rows.append(f"{stamp:%Y-%m-%d %H:%M}  {path.name}")
            try:
                quarantine_copy(path, dest, day)
            except OSError:
                pass
            continue
        if len({clinic for clinic, _row in matches}) > 1:
            conflicts += 1
            conflict_rows.append(f"{stamp:%Y-%m-%d %H:%M}  {path.name}  → " +
                                 ", ".join(f"{clinic} ({row['patient']})" for clinic, row in matches))
            try:
                quarantine_copy(path, dest / "КОНФЛИКТ_двух_клиник", day)
            except OSError:
                pass
            continue
        clinic, appointment = matches[0]
        try:
            chain = chain_for(clinic, appointment["patient"], index, journal)
            _target, status = save_photo(path, dest, clinic, day, appointment, chain)
            if status == "copied":
                copied += 1
                copied_manifest.append(f"{path} -> {_target}")
            else:
                duplicates += 1
            patients_touched.add((clinic, appointment["patient"]))
            if copied % 20 == 0:
                log(f"   …обработано {copied + duplicates + unmatched + conflicts} фото")
        except OSError as exc:
            errors += 1
            if exc.errno == errno.ENOSPC and not enospc_warned:
                enospc_warned = True
                log("❌ На диске нет места. Освободите его и запустите снова — ничего не потеряно.")
                break

    for clinic, patient in patients_touched:
        key = patient_history_key(clinic, patient)
        chain = chain_for(clinic, patient, index, journal)
        if chain:
            journal[key] = chain
        folder = dest / "Пациенты" / clinic / patient
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "Карта_визитов.txt").write_text(patient_card_text(patient, chain, clinic), encoding="utf-8")
    save_journal(journal)
    dest.mkdir(parents=True, exist_ok=True)
    report = [
        f"Запуск: {dt.datetime.now():%Y-%m-%d %H:%M}",
        f"SD-карта: {card}",
        f"Скопировано моих фото: {copied}",
        f"Дубликатов: {duplicates}",
        f"Не совпало ни с одним графиком: {unmatched}",
        f"Совпало с обеими клиниками сразу (нужно вручную): {conflicts}",
        f"Ошибок: {errors}",
        "",
        "НЕ СОВПАЛО (осталось только на SD):",
        *unmatched_rows,
        "",
        "СОВПАЛО В ОБОИХ ГРАФИКАХ (скопируйте вручную):",
        *conflict_rows,
        "",
        "МАНИФЕСТ КОПИЙ (для отката: слева оригинал на SD, справа — копия в архиве):",
        *copied_manifest,
    ]
    report_path = dest / f"Отчёт_{dt.datetime.now():%Y%m%d_%H%M%S}.txt"
    report_path.write_text("\n".join(report) + "\n", encoding="utf-8")
    release_lock(lock)

    log("\n" + "=" * 64)
    log(f"✅ Ваших фото скопировано: {copied}")
    log(f"🔁 Уже были в архиве: {duplicates}")
    log(f"⏭ Не ваше время — осталось на карте: {unmatched}")
    log(f"❓ Совпало с обеими клиниками: {conflicts} (список в отчёте)")
    log(f"⚠️ Ошибок: {errors}")
    log(f"📁 Архив: {dest}")
    log("🛡 Оригиналы с карты НЕ удалялись.")
    if not live_count:
        log("⚠️ Работал сохранённый график; для новых дат нужен интернет.")
    return {
        "copied": copied, "duplicates": duplicates, "unmatched": unmatched,
        "conflicts": conflicts, "errors": errors, "archive": str(dest),
        "report": str(report_path), "live": live_count,
    }


def notify(title: str, msg: str = "") -> None:
    """Русское уведомление macOS (молча пропускается на не-macOS/в песочнице)."""
    try:
        script = f'display notification "{msg}" with title "{title}"'
        subprocess.run(["osascript", "-e", script], capture_output=True, timeout=10)
    except Exception:
        pass


def auto_pick_card() -> Path | None:
    """Том с DCIM (настоящая SD-карта) без вопросов — для автозапуска."""
    for path in find_cards():
        if (path / "DCIM").exists():
            return path
    return find_cards()[0] if find_cards() else None


def auto_run(card: Path, dest: Path) -> dict:
    """Headless-режим автозапуска: без диалогов, пароль только из Keychain,
    офлайн — по кешу. Итог — в уведомлениях и отчёте."""
    notify("Фото Мелояна", f"Карта {card.name} вставлена — начинаю сортировку")
    caffeinate = None
    try:
        caffeinate = subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())],
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        pass
    try:
        summary = sort_all(card, dest)
        if summary.get("empty"):
            notify("Фото Мелояна", "На карте нет фото — сортировать нечего")
            return summary
        if summary.get("locked"):
            notify("Фото Мелояна", "Сортировка уже идёт в другом окне")
            return summary
        notify("Фото Мелояна",
               f"Готово: разложено {summary['copied']}, не совпало {summary['unmatched']} (остались на карте)")
        return summary
    except Exception as exc:
        notify("Фото Мелояна", f"Ошибка — отчёт готов, переслать Атому")
        write_diag(dest, card, exc)
        return {"copied": 0, "error": str(exc)}
    finally:
        if caffeinate:
            caffeinate.terminate()


def write_diag(dest: Path, card: Path, exc: Exception) -> Path:
    """Само-диагностика: один файл на рабочий стол — Карен пересылает агенту."""
    import traceback
    diag_dir = Path.home() / "Desktop"
    diag_dir.mkdir(parents=True, exist_ok=True)
    path = diag_dir / f"diag_Фото_Мелояна_{dt.datetime.now():%Y%m%d_%H%M}.txt"
    try:
        pyv = subprocess.run([sys.executable, "--version"], capture_output=True, text=True, timeout=10).stdout.strip()
    except Exception:
        pyv = sys.version
    body = [
        f"Время: {dt.datetime.now():%Y-%m-%d %H:%M:%S}",
        f"Версия программы: {APP_VERSION}",
        f"Python: {pyv}",
        f"Карта: {card}",
        f"Ошибка: {type(exc).__name__}: {exc}",
        "",
        traceback.format_exc(),
    ]
    path.write_text("\n".join(body), encoding="utf-8")
    return path


def run_auto_cli(card_path: str | None = None) -> int:
    # автозапуск без диалогов: пароль только из Keychain, иначе офлайн по кешу
    app_module.PASSWORD_PROMPT = lambda clinic, attempt: ""
    card = Path(card_path) if card_path else auto_pick_card()
    if not card or not card.exists():
        notify("Фото Мелояна", "Карта не найдена — вставьте SD и подождите пару секунд")
        return 1
    dest = resolve_destination(load_settings(), DEFAULT_ARCHIVE)
    auto_run(card, dest)
    return 0


def main() -> int:
    print("=" * 64)
    print("📸 ФОТО МЕЛОЯНА · ЭЛИТ-СТОМ + ЗЕМСКИЙ (одна SD-карта)")
    print("Только Ваши приёмы в обеих клиниках. Оригиналы на SD остаются.")
    print("=" * 64)
    card = choose_card()
    if not card:
        input("\nEnter — выход")
        return 1
    sort_all(card, ARCHIVE)
    input("\nEnter — выход")
    return 0


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--auto":
        path = sys.argv[2] if len(sys.argv) > 2 else None
        raise SystemExit(run_auto_cli(path))
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("\nОтменено. Фото на карте не изменены.")
        raise SystemExit(130)
