#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""🦷 Конструктор карт — окно для Карена: вставил диктовку → готовая карта по разделам."""
from __future__ import annotations

import datetime as dt
from queue import Empty, SimpleQueue
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, ttk
from pathlib import Path

import card_builder
from update_ui import update_button
from card_builder import SECTION_ORDER
from dictation import Dictation, apply_dictionary, load_dictionary

from clinic_ui import ClinicUI, MUTED

SAVE_DIR = Path.home() / "Documents" / "Карты_конструктор"


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        ui = ClinicUI(root)
        root.geometry("1160x725")
        root.minsize(810, 640)
        root.minsize(720, 550)
        sidebar_bar, update_slot, settings_slot = ui.sidebar(root, "Конструктор карт")
        self.update_btn = update_button(update_slot, root, Path(__file__).resolve().parent,
                                        ready=self._update_ready, **ui.sidebar_update_style())
        self.update_btn.pack(fill="x")
        ui.sidebar_button(settings_slot, "⚙  Настройки",
                          lambda: ui.settings_dialog(root, "Конструктор карт", "не подключён"))
        actions = ui.header(root, "Конструктор карт")
        self._dictation_events = SimpleQueue()
        self._dictation_busy = False
        self._built_input = self._saved_input = self._saved_card = ""
        self.last_card = ""
        self.d = Dictation(on_text=lambda text: self._dictation_events.put(("text", text)),
                           on_state=lambda state: self._dictation_events.put(("state", state)),
                           on_error=lambda text: self._dictation_events.put(("error", text)))
        root.protocol("WM_DELETE_WINDOW", self._close)

        self.status = ui.status(root)

        body = tk.Frame(root, bg=root.cget("bg"))
        body.pack(fill="both", expand=True, padx=18, pady=(14, 4))
        body.columnconfigure(0, weight=3, minsize=375)
        body.columnconfigure(1, weight=2, minsize=230)
        body.rowconfigure(0, weight=2)
        body.rowconfigure(2, weight=3)
        left_halo = ui.panel(body)
        left = left_halo.body
        left_halo.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        ui.label(left, "Текст приёма", size=13, bold=True).pack(fill="x", padx=12, pady=(8, 2))
        ui.label(left, "Введите текст или начните диктовку с F9", fg=MUTED, size=9).pack(fill="x", padx=12)
        input_frame, self.input = ui.scrolled_text(left, height=6, undo=True, **ui.text_style())
        input_frame.pack(fill="both", expand=True, padx=10, pady=(6, 9))

        side_halo = ui.panel(body)
        side = side_halo.body
        side_halo.grid(row=0, column=1, sticky="nsew")
        ui.label(side, "Подсказки для диктовки", size=12, bold=True, wraplength=190).pack(fill="x", padx=12, pady=(8, 5))
        HINTS = (
            "Примеры фраз по разделам. Говорите по порядку.\n"
            " 1. ЖАЛОБЫ — «жалобы на боль в зубе снизу слева от холодного и горячего»\n"
            " 2. АНАМНЕЗ — «анамнез: аллергии отрицает, общее состояние удовлетворительное»\n"
            " 3. ВНЕШНИЙ ОСМОТР — «внешний осмотр: кожные покровы чистые, лимфоузлы не увеличены»\n"
            " 4. ОСМОТР ПОЛОСТИ РТА — «слизистая без особенностей, гигиена удовлетворительная»\n"
            " 5. ОДОНОГРАММА — «зуб 2.4 кариозная полость на жевательной поверхности»\n"
            " 6. ДОП. МЕТОДЫ (РЕНТГЕН) — «на снимке очаг деструкции у корня зуба 3.6»\n"
            " 7. ПРЕДВАРИТЕЛЬНЫЙ ДИАГНОЗ — «предварительный диагноз кариес дентина зуб 2.4»\n"
            " 8. ДИФ. ДИАГНОЗ — «дифференциальный диагноз: пульпит, глубокий кариес»\n"
            " 9. ОКОНЧАТЕЛЬНЫЙ ДИАГНОЗ — «окончательный диагноз К02.1 кариес дентина»\n"
            "10. ПЛАН ЛЕЧЕНИЯ — «план: лечение зуба 2.4, постановка пломбы»\n"
            "11. ПРОВЕДЕНО — «проведено: анестезия, обработка полости, реставрация»\n"
            "12. РЕКОМЕНДАЦИИ — «рекомендации: явиться через неделю»"
        )
        hints_frame, self.hints = ui.scrolled_text(side, height=7, **ui.text_style(10))
        self.hints.insert("1.0", HINTS)
        self.hints.configure(state="disabled")
        hints_frame.pack(fill="both", expand=True, padx=10, pady=(0, 9))

        row = tk.Frame(body, bg=root.cget("bg"))
        row.grid(row=1, column=0, columnspan=2, sticky="ew", pady=8)
        self._build_frame, self.build_btn = ui.primary(row, "Собрать карту", self.build)
        self._build_frame.pack(side="left")
        self.dict_btn = ttk.Button(row, text="Диктовать (F9)", command=self.d.toggle,
                                   style="Clinic.Violet.TButton", takefocus=True)
        self.dict_btn.pack(side="left", padx=8)
        ui.button(row, "Сохранить карту", self.save).pack(side="right")
        root.bind("<F9>", lambda e: self.d.toggle() if str(self.dict_btn["state"]) != "disabled" else None)

        draft_halo = ui.panel(body)
        draft = draft_halo.body
        draft_halo.grid(row=2, column=0, columnspan=2, sticky="nsew")
        ui.label(draft, "Черновик карты", size=13, bold=True).pack(fill="x", padx=12, pady=(8, 2))
        ui.label(draft, "[Ш] — подсказка из шаблона, проверьте её.  [—] — не было в тексте приёма.",
                 size=9, fg=MUTED, wraplength=625).pack(fill="x", padx=12)
        output_frame, self.output = ui.scrolled_text(draft, height=7, state="disabled", **ui.text_style())
        output_frame.pack(fill="both", expand=True, padx=10, pady=(6, 9))
        root.after(40, self._drain_dictation_events)

    def build(self):
        text = self.input.get("1.0", "end").strip()
        if not text:
            messagebox.showwarning("Пусто", "Вставьте или наберите текст приёма.")
            return
        code, template = card_builder.detect_diagnosis(text, card_builder.load_bank())
        sections = card_builder.parse_input(text)
        card, filled = card_builder.build_card(sections, template, code)
        self.last_card = card
        self._built_input = text
        self.output.configure(state="normal")
        self.output.delete("1.0", "end")
        self.output.insert("1.0", card)
        self.output.configure(state="disabled")
        self.set_status(f"Готово: заполнено разделов {filled} из {len(SECTION_ORDER)}. Проверьте [Ш] и «не диктовалось».")

    def _close(self):
        self.d.cancel()
        self.root.destroy()

    def _drain_dictation_events(self):
        self.d.finish_if_full()
        while True:
            try:
                kind, value = self._dictation_events.get_nowait()
            except Empty:
                break
            if kind == "state":
                self._on_dictation_state(value)
            elif kind == "text":
                self._on_dictation_text(value)
            elif kind == "error":
                self._on_dictation_error(value)
            else:
                self.set_status(value)
        self.root.after(40, self._drain_dictation_events)

    def _on_dictation_state(self, state):
        self._dictation_busy = state != "idle"
        titles = {"record": "Остановить запись (F9)",
                  "busy": "Распознаю речь…",
                  "idle": "Диктовать (F9)"}
        self.dict_btn.config(text=titles[state], state="disabled" if state == "busy" else "normal")
        self.set_status({"record": "Идёт запись, до двух минут на один фрагмент.",
                         "busy": "Распознавание на этом компьютере…",
                         "idle": "Готов к работе"}[state])

    def _on_dictation_text(self, text):
        if self.input.get("1.0", "end-1c").strip():
            self.input.insert("end-1c", "\n")
        self.input.insert("end-1c", text)
        self.input.see("end")
        self.set_status("Диктовка добавлена. Проверьте текст перед сборкой карты.")

    def _on_dictation_error(self, text):
        self.set_status(text)
        messagebox.showwarning("Диктовка", text, parent=self.root)

    def _update_ready(self):
        text = self.input.get("1.0", "end-1c").strip()
        return (not self._dictation_busy and not self.d.recording and self._dictation_events.empty()
                and text == self._saved_input and self.last_card == self._saved_card)

    def save(self):
        if not self.last_card:
            messagebox.showinfo("Сначала соберите", "Нажмите «Собрать карту», затем сохраните её.")
            return
        SAVE_DIR.mkdir(parents=True, exist_ok=True)
        name = f"Карта_{dt.datetime.now():%Y-%m-%d_%H%M}.txt"
        path = filedialog.asksaveasfilename(
            title="Сохранить карту", initialdir=SAVE_DIR, initialfile=name,
            defaultextension=".txt", filetypes=[("Текст", "*.txt")])
        if path:
            Path(path).write_text(self.last_card, encoding="utf-8")
            self._saved_input = self._built_input
            self._saved_card = self.last_card
            self.set_status(f"Сохранено: {path}")

    def set_status(self, text: str):
        self.status.configure(text=text)


def main():
    root = tk.Tk()    # статус внизу окна
    app = App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
