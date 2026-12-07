#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""🖼 Оконный интерфейс сортировщика фото «Фото Мелояна» (tkinter, без установок).

Правила потоков (строго):
- Tkinter трогаем ТОЛЬКО из главного потока; парольные диалоги — тоже.
- Рабочий поток ничего не знает про Tk: общается через queue.
- Подключения к SQNS создаются в главном потоке ДО запуска потока.
"""
from __future__ import annotations

import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, simpledialog, ttk
from pathlib import Path

import photo_sorter_app as core
from photo_export import ExportError, export_archive_to_disk, list_volumes
from update_ui import update_button
from sorter_settings import DEFAULT_SETTINGS_PATH, load_settings, resolve_destination, save_settings

from clinic_ui import ClinicUI, BORDER, INK, MUTED

DEFAULT_ARCHIVE = Path.home() / "Pictures" / "Фото_Мелоян_обе_клиники"

LOG = "log"       # элементы очереди
DONE = "done"
FAIL = "fail"
EXPORT_DONE = "export_done"


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.q: queue.Queue = queue.Queue()
        self.working = False
        self.exporting = False
        self.clients: dict | None = None
        ui = ClinicUI(root)
        root.geometry("920x735")
        root.minsize(580, 660)
        sidebar_bar, update_slot, settings_slot = ui.sidebar(root, "Фото Мелояна")
        self.update_btn = update_button(update_slot, root, Path(__file__).resolve().parent,
                                        ready=lambda: not self.working and not self.exporting,
                                        **ui.sidebar_update_style())
        self.update_btn.pack(fill="x")
        ui.sidebar_button(settings_slot, "⚙  Настройки",
                          lambda: ui.settings_dialog(root, "Фото Мелояна", "подключён"))
        actions = ui.header(root, "Фото Мелояна")
        self.status = ui.status(root)


        panel_halo = ui.panel(root)
        panel = panel_halo.body
        panel_halo.pack(fill="x", padx=18, pady=(12, 0))
        panel.columnconfigure(0, weight=1)
        ui.label(panel, "Откуда и куда", bold=True, size=13).grid(
            row=0, column=0, columnspan=2, sticky="ew", padx=13, pady=(8, 0))
        ui.label(panel, "Элит-Стом и Земский • оригиналы остаются на карте", fg=MUTED, size=9).grid(
            row=1, column=0, columnspan=2, sticky="ew", padx=13, pady=(0, 3))
        ui.label(panel, "SD-карта", bold=True, size=10).grid(row=2, column=0, sticky="w", padx=13, pady=(4, 0))
        self.card_var = tk.StringVar(value="— вставьте карту —")
        self.card_box = ttk.Combobox(panel, textvariable=self.card_var, state="readonly", width=24,
                                     font=ui.type(11), style="Clinic.TCombobox")
        self.card_box.grid(row=3, column=0, sticky="ew", padx=(13, 7), pady=(2, 3))
        ui.button(panel, "Найти SD-карту", self.refresh_cards).grid(row=3, column=1, sticky="ew", padx=(0, 13), pady=(2, 3))
        ui.label(panel, "Папка архива", bold=True, size=10).grid(row=4, column=0, sticky="w", padx=13)
        self.dest_var = tk.StringVar()
        self.dest_entry = tk.Entry(panel, textvariable=self.dest_var, font=ui.type(11), width=24,
                                   bg="#1A2332", fg=INK, relief="flat", insertbackground="#00E5FF",
                                   highlightbackground=BORDER, highlightcolor="#00E5FF", highlightthickness=1)
        self.dest_entry.grid(row=5, column=0, sticky="ew", ipady=5, padx=(13, 7), pady=(2, 8))
        ui.button(panel, "Выбрать папку…", self.choose_dest).grid(row=5, column=1, sticky="ew", padx=(0, 13), pady=(2, 8))

        self._sort_frame, self.sort_btn = ui.primary(root, "Разложить фото", self.start)
        self._sort_frame.pack(fill="x", padx=18, pady=8)
        export_halo = ui.panel(root)
        export = export_halo.body
        export_halo.pack(fill="x", padx=18)
        export.columnconfigure(0, weight=1)
        ui.label(export, "Резервная копия", bold=True, size=12).grid(
            row=0, column=0, columnspan=2, sticky="ew", padx=13, pady=(7, 0))
        ui.label(export, "Весь архив можно скопировать на внешний диск", size=9, fg=MUTED).grid(
            row=1, column=0, columnspan=2, sticky="ew", padx=13)
        self.export_var = tk.StringVar(value="— вставьте внешний диск —")
        self.export_box = ttk.Combobox(export, textvariable=self.export_var, state="readonly", width=24,
                                       font=ui.type(11), style="Clinic.TCombobox")
        self.export_box.grid(row=2, column=0, sticky="ew", padx=(13, 7), pady=(3, 4))
        ui.button(export, "Найти диски", self.refresh_volumes).grid(row=2, column=1, sticky="ew", padx=(0, 13), pady=(3, 4))
        self.export_btn = ui.button(export, "Скопировать архив на диск", self.start_export)
        self.export_btn.grid(row=3, column=0, columnspan=2, sticky="ew", padx=13, pady=(0, 8))

        journal_halo = ui.panel(root)
        journal = journal_halo.body
        journal_halo.pack(fill="both", expand=True, padx=18, pady=(8, 3))
        ui.label(journal, "Журнал работы", bold=True, size=11).pack(fill="x", padx=12, pady=(7, 3))
        log_frame, self.log = ui.scrolled_text(journal, height=3, state="disabled", **ui.text_style(10))
        log_frame.pack(fill="both", expand=True, padx=10, pady=(0, 8))

        settings = load_settings()
        self.dest_var.set(resolve_destination(settings, DEFAULT_ARCHIVE))
        root.after_idle(self.dest_entry.xview_moveto, 1.0)
        self.refresh_cards()
        self.refresh_volumes()
        root.after(120, self._drain_queue)
        root.after(2500, self._auto_refresh_cards)

    # — интерфейс —
    def log_write(self, text: str):
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def _drain_queue(self):
        """Единственная точка контакта потоков: main-thread читает очередь."""
        try:
            while True:
                kind, payload = self.q.get_nowait()
                if kind == LOG:
                    self.log_write(payload)
                elif kind == DONE:
                    self._done(payload)
                elif kind == FAIL:
                    self._fail(payload)
                elif kind == EXPORT_DONE:
                    self._export_done(payload)
        except queue.Empty:
            pass
        self.root.after(120, self._drain_queue)

    def _auto_refresh_cards(self):
        """Ищем карту, пока не найдём — SD можно вставить и позже."""
        if not self.working:
            cards = core.find_cards()
            names = [str(p) for p in cards]
            current = self.card_var.get()
            if names and current not in names:
                self.card_var.set(names[0])
                self.log_write(f"📷 Найдена карта: {names[0]}")
                self.card_box["values"] = names
            elif not names and self.card_box["values"] != ("— вставьте карту —",):
                self.card_box["values"] = ["— вставьте карту —"]
                self.card_var.set("— вставьте карту —")
        self.root.after(2500, self._auto_refresh_cards)

    def refresh_cards(self):
        cards = core.find_cards()
        names = [str(p) for p in cards] or ["— вставьте карту —"]
        self.card_box["values"] = names
        if cards:
            self.card_var.set(names[0])

    def choose_dest(self):
        chosen = filedialog.askdirectory(title="Куда сохранять фото", initialdir=self.dest_var.get() or str(Path.home()))
        if chosen:
            self.dest_var.set(chosen)
            self.root.after_idle(self.dest_entry.xview_moveto, 1.0)
            save_settings(DEFAULT_SETTINGS_PATH, {**load_settings(), "destination": chosen})
            self.log_write(f"📁 Папка сохранена: {chosen}")

    def refresh_volumes(self):
        vols = [str(v) for v in list_volumes()]
        if vols:
            self.export_box["values"] = vols
            if self.export_var.get() not in vols:
                self.export_var.set(vols[-1])
        else:
            self.export_box["values"] = ["— вставьте внешний диск —"]
            self.export_var.set("— вставьте внешний диск —")

    def start_export(self):
        if self.exporting:
            return
        if self.working:
            messagebox.showwarning("Выгрузка", "Дождитесь окончания сортировки — одновременно вести её и выгрузку нельзя.")
            return
        src = self.dest_var.get().strip()
        dst = self.export_var.get().strip()
        if not src or not Path(src).is_dir():
            messagebox.showwarning("Выгрузка", f"Папка архива «{src}» не найдена — возможно, переименована или диск отключён. Проверьте поле «Куда сохранять».")
            return
        if not dst or dst.startswith("—"):
            messagebox.showwarning("Выгрузка", "Внешний диск не вставлен. Вставьте диск и нажмите «Найти диски».")
            return
        if not load_settings().get("export_warned"):
            if not messagebox.askokcancel(
                    "Выгрузка архива",
                    f"На диск «{dst}» скопируется архив с ФИО пациентов и врачебной тайной.\n\n"
                    "• Доступ к диску — только у уполномоченных лиц, храните его вне доступа посторонних\n"
                    "• Выгрузка на съёмный носитель — по внутреннему порядку клиники\n"
                    "• При утере диска сразу сообщите в клинику\n\n"
                    "Скопировать архив на этот диск?"):
                return
            save_settings(DEFAULT_SETTINGS_PATH, {**load_settings(), "export_warned": True})
        self.exporting = True
        self.export_btn.config(state="disabled", text="Копирую…")
        self.set_status("Копирую архив на внешний диск…")
        self.log_write(f"📤 Выгрузка: {src} → {dst}")
        threading.Thread(target=self._export_worker, args=(src, dst), daemon=True).start()

    def _export_worker(self, src, dst):
        last = {"done": 0}

        def prog(done, total):
            if done - last["done"] >= 20 or done == total:
                last["done"] = done
                self.q.put((LOG, f"… скопировано {done} из {total}"))

        try:
            stats = export_archive_to_disk(src, dst, log=lambda t: self.q.put((LOG, t)), progress=prog)
        except ExportError as exc:
            self.q.put((FAIL, str(exc)))
            self.q.put((EXPORT_DONE, None))
            return
        except Exception as exc:
            self.q.put((FAIL, f"Неожиданная ошибка выгрузки ({type(exc).__name__}). "
                              f"Уже скопированное осталось на диске. Напишите Атому."))
            self.q.put((EXPORT_DONE, None))
            return
        self.q.put((EXPORT_DONE, stats))

    def _export_done(self, stats):
        self.exporting = False
        self.export_btn.config(state="normal", text="Скопировать архив на диск")
        if stats is None:
            self.set_status("Выгрузка прервана — подробности в журнале.")
            return
        gb = stats["bytes"] / 10 ** 9
        self.set_status(f"Готово: новых {stats['copied']}, уже было на диске {stats['skipped']}, "
                        f"ошибок {stats['errors']} ({gb:.1f} ГБ). Копия архива на диске обновлена. "
                        f"Ничего не удалено — диск извлекайте через безопасное извлечение (⏏ в Finder).")

    def set_status(self, text: str):
        self.status.configure(text=text)

    # — подключение клиник: ТОЛЬКО главный поток (диалоги Tk) —
    def gui_password(self, clinic: dict, attempt: int) -> str:
        return simpledialog.askstring(
            f"Пароль · {clinic['name']}",
            f"Клиника «{clinic['name']}»\n\n"
            f"Введите пароль от расписания этой клиники (попытка {attempt} из 3).\n\n"
            "• Ввод невидимый — просто наберите и нажмите OK\n"
            "• Лучше скопируйте пароль из Заметок и вставьте Cmd+V\n"
            "• Забыли пароль — спросите у администратора клиники\n"
            "• Если три раза не получится — клинику пропустим, Ваши фото не пропадут",
            parent=self.root, show="•",
        ) or ""

    def connect_all(self) -> dict:
        core.PASSWORD_PROMPT = self.gui_password
        clients = {}
        for clinic in core.CLINICS:
            self.set_status(f"Подключаю {clinic['name']}…")
            self.root.update_idletasks()
            try:
                clients[clinic["name"]] = core.connect_clinic(clinic)
            except Exception as exc:
                self.log_write(f"⚠️ {clinic['name']}: {exc}")
                clients[clinic["name"]] = None
        core.PASSWORD_PROMPT = None
        return clients

    # — запуск —
    def start(self):
        if self.working:
            return
        if self.exporting:
            messagebox.showwarning("Сортировка", "Дождитесь окончания выгрузки на внешний диск — одновременно вести её и сортировку нельзя.")
            return
        card = Path(self.card_var.get())
        if not card.exists() or card.name.startswith("—"):
            messagebox.showwarning("Карта", "Подключите SD-карту — программа найдёт её сама.\nЕсли уже вставили, подождите пару секунд.")
            return
        dest = Path(self.dest_var.get().strip() or DEFAULT_ARCHIVE)
        if not dest.is_dir():
            messagebox.showwarning("Папка", "Папки назначения не существует. Выберите существующую.")
            return
        save_settings(DEFAULT_SETTINGS_PATH, {**load_settings(), "destination": str(dest)})

        # 1) Подключения и пароли — в главном потоке (Tk-диалоги безопасны только здесь)
        self.set_status("Подключаюсь к SQNS (введите пароли в окнах)…")
        self.log_write("🔐 Подключение к клиникам — при необходимости появятся окна паролей.")
        self.clients = self.connect_all()

        online = any(self.clients.values())
        if not online:
            if not messagebox.askyesno(
                "Нет сети",
                "Интернета сейчас нет — разложить по сохранённому графику?\n\n"
                "Ничего не потеряется: свежие фото всегда можно пересортировать позже.",
            ):
                self.set_status("Сортировка отменена")
                return
        self.log_write("🚀 Запускаю сортировку…")

        # 2) Тяжёлая работа — в отдельном потоке, без Tk
        self.working = True
        self.sort_btn.configure(state="disabled", text="⏳ Раскладываю фото…")
        self.set_status("Читаю карту и раскладываю…")
        threading.Thread(target=self._worker, args=(card, dest, self.clients), daemon=True).start()

    def _worker(self, card: Path, dest: Path, clients: dict):
        try:
            summary = core.sort_all(card, dest, log=lambda text: self.q.put((LOG, text)), clients=clients)
            self.q.put((DONE, summary))
        except Exception as exc:
            self.q.put((FAIL, f"{type(exc).__name__}: {exc}"))

    def _done(self, summary: dict):
        self.working = False
        self.sort_btn.configure(state="normal", text="Разложить фото")
        if summary.get("empty"):
            self.set_status("Фото на карте не найдены")
            messagebox.showinfo("Готово", "Фото не найдены.")
            return
        self.set_status(f"Готово: {summary['copied']} новых, {summary['unmatched']} осталось на карте")
        messagebox.showinfo(
            "Готово ✅",
            f"Разложено: {summary['copied']}\n"
            f"Дубликаты: {summary['duplicates']}\n\n"
            f"Не совпало с Вашим графиком: {summary['unmatched']}\n"
            f"(они сохранены в папке «РАЗОБРАТЬ_вручную», оригиналы остались на карте — ничего не удалено)\n\n"
            f"Архив:\n{summary['archive']}"
        )

    def _fail(self, text: str):
        self.working = False
        self.sort_btn.configure(state="normal", text="Разложить фото")
        self.set_status("Ошибка. Подробности — в журнале работы")
        messagebox.showerror("Ошибка", text + "\n\n(подробности — в журнале работы)")


def main():
    root = tk.Tk()
    try:
        root.iconphoto(False, tk.PhotoImage(file=Path(__file__).resolve().parent / "icon.png"))
    except Exception:
        pass  # иконка добавим в следующем обновлении

    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
