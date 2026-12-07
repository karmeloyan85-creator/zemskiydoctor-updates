"""cbct_gui.py — КЛКТ-Вьюер «Земский доктор» v1 (Фаза 1+2).
Плоскости · Панорама · мм-линейки · Имплант-шаблоны. Палитра Карена."""
import os
import sys
import threading
from pathlib import Path
from queue import Empty, SimpleQueue

import numpy as np
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageTk

import cbct_core as core
from update_ui import update_button

from clinic_ui import ClinicUI, CYAN, INK, MARKUP, MUTED, PANEL, SCREEN

BONE_WC, BONE_WW = 500, 1800
ZOOM = 4  # отображение: пиксель среза = ZOOM px (вьюер сам масштабирует)

PLANES_RU = {"axial": "Аксиально", "coronal": "Коронально", "sagittal": "Сагиттально"}


class App:
    def __init__(self, root):
        self.root = root
        self.ui = ClinicUI(root)
        root.geometry("1190x712")
        root.minsize(720, 550)
        self.vol = None
        self.plane = tk.StringVar(value="axial")
        self.idx = tk.IntVar(value=0)
        self.wc, self.ww = tk.DoubleVar(value=BONE_WC), tk.DoubleVar(value=BONE_WW)
        self.ruler_pts = []
        self._study_thread = None
        self._study_results = SimpleQueue()
        self._build()

    # ---------- интерфейс ----------
    def _build(self):
        ui = self.ui
        sidebar_bar, update_slot, settings_slot = ui.sidebar(self.root, "КЛКТ-Вьюер")
        self.update_btn = update_button(update_slot, self.root, Path(__file__).resolve().parent,
                                        ready=lambda: self._study_thread is None,
                                        **ui.sidebar_update_style())
        self.update_btn.pack(fill="x")
        ui.sidebar_button(settings_slot, "⚙  Настройки",
                          lambda: ui.settings_dialog(self.root, "КЛКТ-Вьюер", self._channel_note()))
        actions = ui.header(self.root, "КЛКТ-Вьюер")
        study_halo = ui.panel(self.root)
        study = study_halo.body
        study_halo.pack(fill="x", padx=18, pady=(14, 8))
        context = tk.Frame(study, bg=PANEL)
        context.pack(side="left", fill="x", expand=True, padx=14, pady=8)
        ui.label(context, "Исследование", size=11, bold=True).pack(fill="x")
        self.patient_lbl = ui.label(context, "Выберите папку со срезами DICOM", size=10, fg=MUTED)
        self.patient_lbl.pack(fill="x", pady=(2, 0))
        self._open_frame, self.open_btn = ui.primary(study, "Открыть томографию…", self.open_study)
        self._open_frame.pack(side="right", padx=12, pady=8, before=context)

        toolbar_halo = ui.panel(self.root)
        toolbar = toolbar_halo.body
        toolbar_halo.pack(fill="x", padx=18, pady=(0, 7))
        tabs = tk.Frame(toolbar, bg=PANEL)
        tabs.pack(fill="x", padx=8, pady=(5, 3))
        self.study_controls = []
        for key, label in list(PLANES_RU.items()) + [("pano", "Панорама"), ("impl", "Имплант")]:
            mode = ttk.Radiobutton(tabs, text=label, variable=self.plane, value=key,
                                   command=self.redraw, style="Clinic.Mode.TRadiobutton", state="disabled")
            mode.pack(side="left", padx=2)
            self.study_controls.append((mode, "normal"))
        tk.Frame(toolbar, height=1, bg=PANEL).pack(fill="x", padx=10)
        mid = tk.Frame(toolbar, bg=PANEL)
        mid.pack(fill="x", padx=13, pady=(3, 5))
        mid.columnconfigure(1, weight=3)
        mid.columnconfigure(3, weight=2)
        ui.label(mid, "Срез", size=10).grid(row=0, column=0, sticky="w")
        slider_style = dict(orient="horizontal", showvalue=True, state="disabled", bd=0,
                            relief="flat", highlightthickness=0, width=12, sliderrelief="flat",
                            sliderlength=32, font=self.ui.type(9), fg=INK,
                            command=lambda _v: self.redraw(), troughcolor="#141C38",
                            bg=PANEL, activebackground=CYAN)
        self.slider = tk.Scale(mid, from_=0, to=1, variable=self.idx, length=150, **slider_style)
        self.slider.grid(row=0, column=1, sticky="ew", padx=(6, 14))
        ui.label(mid, "Контраст", size=10).grid(row=0, column=2, sticky="w")
        contrast = tk.Scale(mid, from_=100, to=2000, variable=self.ww, length=100, **slider_style)
        contrast.grid(row=0, column=3, sticky="ew", padx=(6, 14))
        ui.label(mid, "Размер импланта, мм", size=10).grid(row=0, column=4, sticky="w")
        self.implant_var = tk.StringVar(value="4.1×10")
        implant = ttk.Combobox(mid, textvariable=self.implant_var, width=8, state="disabled",
                               style="Clinic.TCombobox", values=[f"{d}×{l}" for d, l in core.IMPLANTS])
        implant.grid(row=0, column=5, padx=(8, 0))
        self.study_controls.extend(((self.slider, "normal"), (contrast, "normal"), (implant, "readonly")))

        self.status = ui.status(self.root)

        viewport = tk.Frame(self.root, bg="#0A3B4D", padx=1, pady=1)
        viewport.pack(fill="both", expand=True, padx=18, pady=(0, 5))
        self.canvas = tk.Canvas(viewport, bg=SCREEN, width=860, height=530,
                                highlightthickness=1, highlightbackground="#00E5FF")
        self.canvas.pack(fill="both", expand=True, padx=1, pady=1)
        self.canvas.bind("<Button-1>", self._click)
        self.canvas.bind("<MouseWheel>", self._wheel)
        self.canvas.bind("<Configure>", self._empty_view)

    def _empty_view(self, event):
        if self.vol is None:
            self.canvas.delete("empty")
            x, y = event.width // 2, event.height // 2
            self.canvas.create_text(x, y - 11, text="Нет открытого исследования",
                                    fill=INK, font=self.ui.type(16, True), tags="empty")
            self.canvas.create_text(x, y + 17, text="Откройте папку DICOM, чтобы увидеть срезы",
                                    fill=MUTED, font=self.ui.type(10), tags="empty")

    def _channel_note(self):
        marker = Path(__file__).resolve().parent / "update-channel.json"
        return "подключён" if marker.is_file() else "не подключён"

    def _say(self, text):
        self.status.config(text=text)

    # ---------- загрузка ----------
    def open_study(self):
        if self._study_thread is not None:
            return
        path = filedialog.askdirectory(title="Папка DICOM-срезов томографа")
        if not path:
            return
        self._say("Открываю исследование…")
        self.open_btn.configure(state="disabled")
        self._study_thread = threading.Thread(target=self._load, args=(path,), daemon=True)
        self._study_thread.start()
        self.root.after(25, self._apply_study)

    def _load(self, path):
        try:
            self._study_results.put((True, core.load_dicom_volume(path)))
        except Exception as exc:
            self._study_results.put((False, str(exc)))

    def _apply_study(self):
        try:
            ok, value = self._study_results.get_nowait()
        except Empty:
            self.root.after(25, self._apply_study)
            return
        try:
            if not ok:
                self._say("Не удалось открыть выбранное исследование")
                messagebox.showerror("Исследование не открылось", f"Не удалось прочитать DICOM:\n{value}", parent=self.root)
                return
            self.vol = value
            self._auto_curve = None
            self.ruler_pts.clear()
            self.plane.set("axial")
            n = value.a.shape[0]
            self.slider.config(to=n - 1)
            for control, state in self.study_controls:
                control.configure(state=state)
            self.idx.set(n // 2)
            self.patient_lbl.configure(text=f"{value.meta.get('patient') or 'Исследование без имени'} · {n} срезов")
            self.redraw()
        finally:
            self._study_thread = None
            self.open_btn.configure(state="normal")

    # ---------- взаимодействие ----------
    def _wheel(self, event):
        if self.vol is None or self.plane.get() in ("pano", "impl"):
            return
        step = 1 if event.delta > 0 else -1
        limit = self.vol.a.shape[0] - 1
        self.idx.set(max(0, min(limit, self.idx.get() + step)))

    def _click(self, event):
        if self.vol is None:
            return
        if self.plane.get() == "pano":
            self._say("Для измерения выберите плоскость среза.")
            return
        if self.plane.get() == "impl":
            self._place_implant(event.x, event.y)
            return
        # линейка: две точки
        self.ruler_pts.append((event.x, event.y))
        if len(self.ruler_pts) == 2:
            (x1, y1), (x2, y2) = self.ruler_pts
            p1 = (y1 // ZOOM, x1 // ZOOM)
            p2 = (y2 // ZOOM, x2 // ZOOM)
            mm = core.measure_mm(self.vol, self.plane.get(), p1, p2)
            self.canvas.create_line(x1, y1, x2, y2, fill=MARKUP, width=2)
            self.canvas.create_text((x1 + x2) / 2, (y1 + y2) / 2 - 14, text=f"{mm:.1f} мм",
                                    fill=MARKUP, font=("Helvetica", 12, "bold"))
            self._say(f"Расстояние: {mm:.1f} мм")
            self.ruler_pts = []
        else:
            self.canvas.create_oval(event.x - 3, event.y - 3, event.x + 3, event.y + 3,
                                    fill=MARKUP, outline=MARKUP)
            self._say("Вторая точка линейки — кликните ещё раз")

    # ---------- имплант ----------
    def _place_implant(self, px, py):
        x_px = int(px // ZOOM)
        y_center = int(py // ZOOM)
        cs = core.cross_section(self.vol, x_px=x_px, y_center_px=y_center, height_mm=50)
        if cs.size == 0:
            self._say("Точка вне объёма")
            return
        rows, cols = cs.shape
        # кость: первая сверху строка с плотностью > 300 HU
        bone_rows = np.where(cs.mean(axis=1) > 300)[0]
        top_row = int(bone_rows[0]) if bone_rows.size else rows // 3
        diag, length = (float(v) for v in self.implant_var.get().split("×"))
        scale = 1 / self.vol.spacing[1]  # px на мм (по y)
        half_w = diag / 2 * scale
        depth = length * scale
        # масштаб отображения под canvas
        k = max(1, int(min(720 / max(rows, 1), 860 / max(cols, 1))))
        x0 = self.canvas.winfo_width() // 2 - int(cols * k) // 2
        y0 = 40
        img = core.window_slice(cs, self.wc.get(), self.ww.get())
        im = Image.fromarray(img).resize((cols * k, rows * k))
        self._photo = ImageTk.PhotoImage(im)
        self.canvas.delete("all")
        self.canvas.create_image(x0, y0, anchor="nw", image=self._photo)
        cx = x0 + cols * k // 2
        ty = y0 + top_row * k
        by = ty + depth * k
        self.canvas.create_rectangle(cx - half_w * k, ty, cx + half_w * k, by,
                                     outline=MARKUP, width=2)
        self.canvas.create_line(cx, ty - 14, cx, ty, fill=MARKUP, width=1, dash=(3, 2))
        verdict = core.implant_fits(cs, (self.vol.spacing[1], self.vol.spacing[0]),
                                    top_row, top_row + depth, half_w)
        self._say(f"Имплант {diag}×{length} мм · кортекс на {top_row * self.vol.spacing[1]:.1f} мм · {verdict}")

    # ---------- отрисовка среза ----------
    def redraw(self):
        if self.vol is None:
            return
        mode = self.plane.get()
        if mode == "impl":
            return
        if mode == "pano":
            self._draw_panorama()
            return
        plane = mode
        limit = {"axial": self.vol.a.shape[0] - 1,
                 "coronal": self.vol.a.shape[1] - 1,
                 "sagittal": self.vol.a.shape[2] - 1}[plane]
        i = max(0, min(int(limit), self.idx.get()))
        img = core.window_slice(core.get_slice(self.vol, plane, i), self.wc.get(), self.ww.get())
        h, w = img.shape
        im = Image.fromarray(img).resize((w * ZOOM, h * ZOOM))
        self._photo = ImageTk.PhotoImage(im)
        self.canvas.delete("all")
        self.canvas.create_image(20, 20, anchor="nw", image=self._photo)
        self._say(f"{PLANES_RU[plane]} · срез {i + 1}/{limit + 1} · линейка: 2 клика")

    def _draw_panorama(self):
        if self.vol is None:
            return
        nz, ny, nx = self.vol.a.shape
        # автодуга: на каждом аксиальном срезе — колонка с макс. средней плотностью в центре
        band = self.vol.a[:, :, nx // 4: 3 * nx // 4]
        curve = (band.mean(axis=1).argmax(axis=1) + nx // 4).astype(int)
        pan = core.panorama_simple(self.vol, curve)
        img = core.window_slice(pan, self.wc.get(), self.ww.get())
        h, w = img.shape
        k = max(1, min(800 // max(w, 1), 560 // max(h, 1)))
        im = Image.fromarray(img).resize((w * k, h * k))
        self._photo = ImageTk.PhotoImage(im)
        self.canvas.delete("all")
        self.canvas.create_image(30, 40, anchor="nw", image=self._photo)
        self._say("Панорама построена по дуге")


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
