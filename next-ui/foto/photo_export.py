"""Выгрузка фотоархива на внешний диск: только копирование, ничего не удаляется."""
import errno
import os
import shutil
from pathlib import Path

LOCK_NAME = ".export_lock"


class ExportError(Exception):
    """Понятная владельцу ошибка выгрузки."""


def list_volumes() -> list[Path]:
    """Смонтированные внешние тома (для выбора в меню)."""
    vols = Path("/Volumes")
    if not vols.is_dir():
        return []
    return sorted(p for p in vols.iterdir() if p.is_dir())


def _acquire_lock(dst: Path) -> None:
    """Атомарный захват замка (O_EXCL); висячий замок мёртвого процесса забираем."""
    lock = dst / LOCK_NAME
    try:
        pid = int(lock.read_text(encoding="utf-8").strip() or "0")
    except (OSError, ValueError):
        pid = 0
    if pid:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            try:
                lock.unlink()
            except OSError:
                pass
        except OSError:
            raise ExportError("На этом диске уже идёт другая выгрузка. Дождитесь её окончания.")
    while True:
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        except FileExistsError:
            try:
                old = int(lock.read_text(encoding="utf-8").strip() or "0")
                os.kill(old, 0)
            except (OSError, ValueError):
                try:
                    lock.unlink()
                    continue
                except OSError:
                    pass
            raise ExportError("На этом диске уже идёт другая выгрузка. Дождитесь её окончания.")
        except OSError as exc:
            if exc.errno == errno.EROFS:
                raise ExportError(
                    "Диск открыт только для чтения (так бывает с NTFS на Mac без драйвера записи). "
                    "Для выгрузки нужен диск с возможностью записи, например exFAT или APFS."
                ) from exc
            if exc.errno == errno.ENOSPC:
                raise ExportError("На диске нет места даже для служебных файлов. Освободите место и попробуйте снова.") from exc
            if exc.errno == errno.EACCES:
                raise ExportError("Нет прав на запись на этот диск. Проверьте его формат и права.") from exc
            raise ExportError(f"Не удалось начать запись на диск: {exc.strerror or exc}") from exc
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(str(os.getpid()))
        return


def _release_lock(dst: Path) -> None:
    lock = dst / LOCK_NAME
    try:
        if int(lock.read_text(encoding="utf-8").strip() or "0") == os.getpid():
            lock.unlink()
    except (OSError, ValueError):
        pass


def export_archive_to_disk(src, dst, *, log, progress=None) -> dict:
    """Зеркалирует архив src на диск dst: та же структура папок, без удаления лишнего.

    Дубль = совпадение имени и размера (пропускается). Файл того же размера,
    но с другим содержимым, обновляется. Возвращает {copied, skipped, errors, bytes}.
    """
    src, dst = Path(src).resolve(), Path(dst)
    if not src.is_dir():
        raise ExportError(f"Папка архива не найдена: {src}")
    if not dst.is_dir():
        raise ExportError("Внешний диск не подключён. Вставьте его и попробуйте снова.")
    if src == dst or dst in src.parents or src in dst.parents:
        raise ExportError("Диск не должен быть внутри папки архива (или содержать её).")

    all_files = sorted(p for p in src.rglob("*") if p.is_file() and not p.is_symlink())
    if not all_files:
        log("В папке архива нет файлов — выгружать нечего.")
        return {"copied": 0, "skipped": 0, "errors": 0, "bytes": 0}

    # План: только то, что реально нужно скопировать (дубли не считаем в место)
    plan, skipped = [], 0
    for p in all_files:
        rel = p.relative_to(src)
        target = dst / rel
        try:
            fresh = target.exists() and target.stat().st_size == p.stat().st_size
        except OSError:
            fresh = False
        if fresh:
            skipped += 1
        else:
            plan.append((p, target))
    stats = {"copied": 0, "skipped": skipped, "errors": 0, "bytes": 0}

    if not plan:
        log(f"Всё уже на диске ({skipped} файлов совпадают) — копировать нечего.")
        return stats

    needed = sum(p.stat().st_size for p, _ in plan)
    free = shutil.disk_usage(dst).free
    if free < needed:
        need_gb, free_gb = needed / 10 ** 9, free / 10 ** 9
        raise ExportError(
            f"На диске не хватает места: нужно ещё {need_gb:.1f} ГБ, свободно {free_gb:.1f} ГБ. "
            "Освободите место или возьмите диск большего объёма. Ничего не скопировано."
        )

    _acquire_lock(dst)
    log(f"Выгружаю {len(plan)} новых файлов ({needed / 10 ** 9:.1f} ГБ) на {dst}; "
        f"{skipped} уже на диске")
    try:
        for i, (p, target) in enumerate(plan, 1):
            rel = p.relative_to(src)
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                part = target.with_name(target.name + ".part")
                shutil.copyfile(p, part)
                os.replace(part, target)
                stats["copied"] += 1
                stats["bytes"] += p.stat().st_size
            except OSError as exc:
                code = exc.errno
                if code == errno.ENOSPC:
                    raise ExportError(
                        f"На диске закончилось место: скопировано {stats['copied']} из {len(plan)} файлов. "
                        "Уже скопированное осталось на диске, ничего не потеряно. "
                        "Освободите место и запустите выгрузку снова — она продолжит с места остановки."
                    ) from exc
                if code == errno.EROFS:
                    raise ExportError(
                        "Диск открыт только для чтения (так бывает с NTFS на Mac без драйвера записи). "
                        "Для выгрузки нужен диск с возможностью записи, например exFAT или APFS."
                    ) from exc
                if code == errno.EFBIG:
                    raise ExportError(
                        "На диске не поместился файл больше 4 ГБ — похоже, это FAT32: такие диски "
                        "не принимают большие файлы. Переформатируйте диск в exFAT/APFS "
                        "(уже скопированные файлы не потеряны)."
                    ) from exc
                if code in (errno.EIO, errno.ENODEV):
                    raise ExportError(
                        f"Диск отключился или перестал отвечать: скопировано {stats['copied']} из {len(plan)}. "
                        "Уже скопированное осталось на диске. Подключите диск снова и запустите выгрузку — "
                        "она продолжит с места остановки."
                    ) from exc
                stats["errors"] += 1
                log(f"⚠️ Не удалось скопировать {rel.name}: {exc.strerror or exc}")
            if progress is not None:
                progress(stats["copied"] + stats["skipped"], len(all_files))
        if stats["errors"]:
            raise ExportError(
                f"Не удалось скопировать {stats['errors']} из {len(plan)} файлов (диск отключался "
                f"или файлы были заняты). Скопировано {stats['copied']}, уже были на диске {skipped}. "
                "Подключите диск и запустите выгрузку снова — она продолжит с места остановки."
            )
        log(f"Готово: скопировано {stats['copied']}, уже были {skipped}. Ничего не удалено.")
    finally:
        _release_lock(dst)
    return stats
