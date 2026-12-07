"""Общий интерфейс обновления настольных программ клиники."""
import threading
import tkinter as tk
from pathlib import Path
from queue import Empty, SimpleQueue
from tkinter import messagebox

import updater


def update_button(parent, root, resources, *, ready=lambda: True, **style):
    """Нажатие не затрагивает рабочие файлы, не устанавливает без подтверждения."""
    resources = Path(resources)
    results = SimpleQueue()

    def launch(job, done, label):
        def work():
            try:
                results.put((True, job()))
            except Exception as exc:
                results.put((False, updater.readable_error(exc)))

        def poll():
            try:
                ok, value = results.get_nowait()
            except Empty:
                root.after(100, poll)
                return
            button.configure(text='Обновить программу', state='normal')
            if ok:
                done(value)
            else:
                messagebox.showwarning('Обновление', value, parent=root)

        button.configure(text=label, state='disabled')
        threading.Thread(target=work, daemon=True).start()
        root.after(100, poll)

    def installed(path):
        if not ready():
            messagebox.showinfo('Обновление', 'Пакет загружен, но работа ещё не завершена. Сохраните изменения и снова нажмите «Обновить программу».', parent=root)
            return
        try:
            updater.open_macos_installer(path)
        except Exception as exc:
            messagebox.showwarning('Обновление', updater.readable_error(exc), parent=root)

    def selection(channel, release, *, repair):
        if release is None:
            if not repair and messagebox.askyesno(
                'Обновление', 'Более новой версии нет. Восстановить файлы установленной версии, если она доступна?', parent=root
            ):
                check(channel, repair=True)
            elif repair:
                messagebox.showinfo('Обновление', 'Нужной версии для восстановления сейчас нет.', parent=root)
            return
        if not ready():
            messagebox.showinfo('Обновление', 'Сначала завершите текущую работу и сохраните изменения.', parent=root)
            return
        if messagebox.askokcancel(
            'Обновление',
            f'Установлена версия {channel.installed_version}. Доступна версия {release.version}.\n\n'
            'Загрузить её и открыть установщик macOS? Перед установкой закройте программу.',
            parent=root
        ):
            cache = Path.home() / 'Library' / 'Caches' / channel.app_id / 'Updates'
            launch(lambda: updater.prepare_installer(release, cache), installed, 'Загружаю и проверяю…')

    def check(channel, *, repair=False):
        launch(lambda: updater.check_for_update(channel, repair=repair),
               lambda release: selection(channel, release, repair=repair), 'Проверяю обновления…')

    def click():
        if not ready():
            messagebox.showinfo('Обновление', 'Сначала завершите текущую работу и сохраните изменения.', parent=root)
            return
        try:
            channel = updater.load_channel(resources)
        except Exception as exc:
            messagebox.showwarning('Обновление', updater.readable_error(exc), parent=root)
            return
        if channel is None:
            messagebox.showinfo('Обновление', 'Канал обновлений ещё не подключён. Текущая версия не изменена.', parent=root)
            return
        check(channel)

    button = tk.Button(parent, text='Обновить программу', command=click, **style)
    return button
