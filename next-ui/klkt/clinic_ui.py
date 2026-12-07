"""Неоновая тема «Земский доктор» v3 — Inter, светлее фон, современные кнопки и ползунки.
Совет 17.12.2026 + правки владельца: не бордо, не слишком темно, Inter вместо системных шрифтов."""
import tkinter as tk
from tkinter import font, ttk

VOID = '#131A33'       # фон окна (посветлее)
PANEL = '#202C5C'      # панели, шапка
PANEL_DEEP = '#182040'
RAISED = '#2C3868'     # поля ввода, вторичные кнопки
RAISED_HOVER = '#34427A'
BORDER = '#3C4B80'     # обычные рамки
CYAN = '#00E5FF'       # главный неон
HOVER = '#33E8FF'      # hover главной кнопки
GLOW_BASE = '#0A3B4D'  # внешний слой ореола
GLOW_MID = '#0E6E8C'   # средний слой
VIOLET = '#A78BFA'     # вторая неон-линия, крупные метки
SUCCESS = '#00E676'
WARN = '#FFC400'
ERROR = '#FF3D5A'
INK = '#EEF3FF'        # основной текст
MUTED = '#A5B2CE'      # вторичный текст
SCREEN = '#000000'     # канвас КЛКТ — нейтральный чёрный
MARKUP = '#FFFFFF'
GOLD = CYAN
LINE = BORDER
PAPER = VOID
SURFACE = PANEL
WASH = RAISED
WINE = VIOLET

FONT_PREFERENCE = ('Inter', 'SF Pro Text', 'SF Pro Display', 'Helvetica Neue', 'Segoe UI')


class ClinicUI:
    def __init__(self, root):
        root.configure(bg=VOID)
        families = set(font.families(root))
        self.family = next((f for f in FONT_PREFERENCE if f in families),
                           font.nametofont('TkDefaultFont', root=root).actual('family'))
        self.style = ttk.Style(root)
        if 'clam' in self.style.theme_names():
            self.style.theme_use('clam')
        # Современный тонкий ползунок: тёмный жёлоб, циановый бегунок
        self.style.configure('Neon.Horizontal.TScale', troughcolor=RAISED,
                             background=CYAN, lightcolor=CYAN, darkcolor=CYAN,
                             bordercolor=BORDER, guttercolor='#141C38', sliderlength=20)
        self.style.map('Neon.Horizontal.TScale', background=[('disabled', MUTED)])
        self.style.configure('Clinic.Violet.TButton', font=self.type(10, True),
                             padding=(12, 7), borderwidth=1,
                             background='#7C3AED', foreground='#F4F0FF',
                             bordercolor='#7C3AED', focuscolor=VIOLET)
        self.style.map('Clinic.Violet.TButton',
                       background=[('pressed', '#6A2BD4'), ('active', '#8B4CF2')],
                       foreground=[('disabled', MUTED)])
        self.style.configure('Clinic.TCombobox', padding=(6, 6), background=RAISED,
                             fieldbackground=RAISED, foreground=INK, arrowcolor=CYAN,
                             bordercolor=BORDER, selectbackground=CYAN, selectforeground=VOID)
        self.style.map('Clinic.TCombobox', fieldbackground=[('readonly', RAISED)],
                       foreground=[('readonly', INK)])
        self.style.configure('Neon.Vertical.TScrollbar', background=RAISED, troughcolor=PANEL,
                             bordercolor=BORDER, arrowcolor=CYAN, grippercolor=CYAN,
                             lightcolor=RAISED, darkcolor=RAISED, arrowsize=12)
        self.style.map('Neon.Vertical.TScrollbar', background=[('active', '#34427A')])
        self.style.configure('Clinic.Mode.TRadiobutton', background=PANEL,
                             foreground=INK, font=self.type(10), padding=(8, 6), focuscolor=CYAN)
        self.style.map('Clinic.Mode.TRadiobutton',
                       background=[('active', PANEL)],
                       foreground=[('selected', CYAN), ('active', HOVER)])

    def type(self, size=11, bold=False):
        return self.family, size, 'bold' if bold else 'normal'

    def label(self, parent, text, *, size=11, bold=False, bg=PANEL, fg=INK, **options):
        return tk.Label(parent, text=text, font=self.type(size, bold), bg=bg, fg=fg,
                        anchor='w', justify='left', **options)

    def _hover(self, button, normal_bg, hover_bg, normal_border):
        button.bind('<Enter>', lambda _e: (not _disabled(button)) and button.configure(
            bg=hover_bg, highlightbackground=CYAN))
        button.bind('<Leave>', lambda _e: (not _disabled(button)) and button.configure(
            bg=normal_bg, highlightbackground=normal_border))
        def track(_event=None):
            button.configure(bg=hover_bg if _disabled(button) is False and str(button['state']) == 'normal' else normal_bg)
        button.bind('<Button-1>', track, add='+')

    def button(self, parent, text, command, *, primary=False):
        """Современная плоская кнопка. primary — неоновая с ореолом."""
        if primary:
            frame, button = self.primary(parent, text, command)
            frame.button = button
            return frame
        button = tk.Button(parent, text=text, command=command,
                           bg=RAISED, fg=INK, activebackground=RAISED_HOVER, activeforeground=HOVER,
                           disabledforeground=MUTED, relief='flat', bd=0,
                           padx=14, pady=7, takefocus=True, cursor='hand2',
                           font=self.type(10, True), highlightthickness=1,
                           highlightbackground=BORDER, highlightcolor=CYAN)
        self._hover(button, RAISED, RAISED_HOVER, BORDER)
        return button

    def primary(self, parent, text, command):
        """Главная кнопка: трёхслойный ореол + неоновая подсветка снизу."""
        outer = tk.Frame(parent, bg=GLOW_BASE, padx=2, pady=2)
        halo = tk.Frame(outer, bg=GLOW_MID, padx=2, pady=2)
        glow = tk.Frame(halo, bg=CYAN, padx=1, pady=1)
        button = tk.Button(glow, text=text, command=command,
                           bg=CYAN, fg='#062033', activebackground=HOVER, activeforeground='#062033',
                           disabledforeground='#26445C', relief='flat', bd=0,
                           padx=18, pady=7, takefocus=True, cursor='hand2',
                           font=self.type(11, True), highlightthickness=0)
        button.pack(fill='x', padx=8)
        glow.pack(fill='x')
        halo.pack(fill='x')
        outer.button = button
        return outer, button

    def header(self, root, title):
        root.title(title)
        top = tk.Frame(root, bg=PANEL)
        top.pack(fill='x')
        # Вертикальный градиент: тёмно-синий -> тёмно-фиолетовый (полосы 4 px)
        stops = ('#1B2447', '#1B2349', '#1C224C', '#1D214E', '#1D1F4F', '#1E1D4F',
                 '#1E1B4E', '#1D194C', '#1C174A', '#191341')
        for color in stops:
            tk.Frame(top, bg=color, height=4).pack(side='bottom', fill='x')
        left = tk.Frame(top, bg=PANEL)
        left.pack(side='left', padx=20, pady=9)
        self.label(left, 'Земский доктор', size=10, bg=PANEL, fg=VIOLET).pack(anchor='w')
        self.label(left, title, size=21, bold=True, bg=PANEL, fg=CYAN).pack(anchor='w')
        actions = tk.Frame(top, bg=PANEL)
        actions.pack(side='right', padx=18, pady=10)
        tk.Frame(root, bg=CYAN, height=2).pack(fill='x')
        tk.Frame(root, bg=VIOLET, height=1).pack(fill='x')
        return actions

    def update_style(self):
        return dict(bg=RAISED, fg='#DFF3FF', activebackground=RAISED_HOVER, activeforeground=HOVER,
                    disabledforeground=MUTED, relief='flat', bd=0, padx=13, pady=8,
                    highlightthickness=1, highlightbackground=BORDER, highlightcolor=CYAN,
                    takefocus=True, font=self.type(10, True))

    def panel(self, parent):
        """Панель с тонким неоновым контуром. Возвращает внешний Frame; рабочее поле — .body"""
        halo = tk.Frame(parent, bg='#1B3A5E', padx=1, pady=1)
        body = tk.Frame(halo, bg=PANEL)
        body.pack(fill='both', expand=True)
        halo.body = body
        return halo

    def text_style(self, size=11):
        return dict(bg=RAISED, fg=INK, relief='flat', borderwidth=0, wrap='word',
                    font=self.type(size), insertbackground=CYAN, spacing1=2, spacing3=2,
                    selectbackground=CYAN, selectforeground=VOID, padx=10, pady=7,
                    highlightthickness=1, highlightbackground=BORDER, highlightcolor=CYAN)

    def scrolled_text(self, parent, **kw):
        """Текстовое поле с неон-скроллбаром. Возвращает (frame, text)."""
        frame = tk.Frame(parent, bg=PANEL)
        widget = tk.Text(frame, **kw)
        bar = ttk.Scrollbar(frame, orient='vertical', command=widget.yview,
                            style='Neon.Vertical.TScrollbar', takefocus=False)
        widget.configure(yscrollcommand=bar.set)
        bar.pack(side='right', fill='y', padx=(6, 0))
        widget.pack(side='left', fill='both', expand=True)
        frame.text = widget
        return frame, widget

    SIDEBAR_BG = '#0C1233'
    SIDEBAR_ITEM = '#141D45'

    def sidebar_update_style(self):
        return dict(bg=self.SIDEBAR_ITEM, fg=CYAN, activebackground='#1A2A5E', activeforeground=HOVER,
                    disabledforeground=MUTED, relief='flat', bd=0, padx=11, pady=8, anchor='w',
                    highlightthickness=0, takefocus=True, cursor='hand2', font=self.type(10, True))

    def sidebar_button(self, bar, text, command):
        b = tk.Button(bar, text=text, command=command,
                      bg=self.SIDEBAR_BG, fg=INK, activebackground='#1A2A5E', activeforeground=CYAN,
                      relief='flat', bd=0, padx=11, pady=7, anchor='w', takefocus=True,
                      cursor='hand2', font=self.type(10), highlightthickness=0)
        b.pack(fill='x', padx=10, pady=1)
        b.bind('<Enter>', lambda _e: b.configure(bg='#1A2A5E'))
        b.bind('<Leave>', lambda _e: b.configure(bg=self.SIDEBAR_BG))
        return b

    def sidebar(self, root, app_name):
        """Боковая неон-панель: логотип, слот кнопки обновления, настройки, версия."""
        bar = tk.Frame(root, bg=self.SIDEBAR_BG, width=216)
        bar.pack(side='left', fill='y')
        bar.pack_propagate(False)
        logo = tk.Frame(bar, bg=self.SIDEBAR_BG)
        logo.pack(side='top', fill='x', pady=(16, 4))
        tk.Label(logo, text='◆', bg=self.SIDEBAR_BG, fg=CYAN, font=self.type(17, True)).pack(side='left', padx=(14, 6))
        cap = tk.Frame(logo, bg=self.SIDEBAR_BG)
        cap.pack(side='left')
        tk.Label(cap, text='ЗЕМСКИЙ', bg=self.SIDEBAR_BG, fg=INK, font=self.type(9, True), anchor='w').pack(fill='x')
        tk.Label(cap, text='ДОКТОР', bg=self.SIDEBAR_BG, fg=VIOLET, font=self.type(9, True), anchor='w').pack(fill='x')
        tk.Frame(bar, bg='#26315E', height=1).pack(fill='x', padx=12, pady=(10, 0))
        tk.Label(bar, text=app_name.upper(), bg=self.SIDEBAR_BG, fg=CYAN,
                 font=self.type(9, True), anchor='w', wraplength=176).pack(fill='x', padx=14, pady=(10, 2))
        update_slot = tk.Frame(bar, bg=self.SIDEBAR_BG)
        update_slot.pack(fill='x', padx=5, pady=(4, 2))
        settings_slot = tk.Frame(bar, bg=self.SIDEBAR_BG)
        settings_slot.pack(fill='x', padx=8)
        tk.Frame(bar, bg='#26315E', height=1).pack(fill='x', padx=12, pady=10)
        ver = tk.Label(bar, text='версия — тестовая сборка\nобновления: atlas', bg=self.SIDEBAR_BG,
                       fg=MUTED, font=self.type(8), anchor='w', justify='left', wraplength=176)
        ver.pack(side='bottom', fill='x', padx=14, pady=(6, 12))
        glow_strip = tk.Frame(bar, bg=CYAN, height=2)
        glow_strip.pack(side='bottom', fill='x')
        violet_strip = tk.Frame(bar, bg=VIOLET, height=1)
        violet_strip.pack(side='bottom', fill='x')
        for color in ('#191341', '#1C174A', '#1E1B4E'):
            tk.Frame(bar, bg=color, height=4).pack(side='bottom', fill='x')
        bar.update_slot = update_slot
        bar.settings_slot = settings_slot
        return bar, update_slot, settings_slot

    def settings_dialog(self, root, app_name, channel_note):
        win = tk.Toplevel(root)
        win.title('Настройки')
        win.configure(bg=VOID)
        win.resizable(False, False)
        self.label(win, f'{app_name} · настройки', size=14, bold=True, bg=VOID, fg=CYAN).pack(
            fill='x', padx=18, pady=(16, 8))
        rows = (('Программа', app_name), ('Канал обновлений', channel_note),
                ('Оформление', 'Неон · тёмная тема'), ('Проверка обновлений', 'кнопка ◄ в боковой панели'))
        for key, value in rows:
            line = tk.Frame(win, bg=VOID)
            line.pack(fill='x', padx=18)
            self.label(line, key, size=10, bg=VOID, fg=MUTED).pack(side='left')
            self.label(line, value, size=10, bg=VOID, fg=INK).pack(side='right')
            tk.Frame(win, bg=BORDER, height=1).pack(fill='x', padx=18, pady=3)
        self.button(win, 'Закрыть', win.destroy).pack(pady=12)

    def status(self, parent, *, text='Готов к работе'):
        """Статусная строка с неон-маркером. Возвращает row, упакует вызывающий код."""
        row = tk.Frame(parent, bg=VOID)
        dot = tk.Label(row, text='●', bg=VOID, fg=CYAN, font=self.type(9))
        dot.pack(side='left')
        def fit(event):
            width = max(120, event.width - 24)
            if str(bar.cget('wraplength')) != str(width):
                bar.configure(wraplength=width)
        bar = self.label(row, text, size=10, bg=VOID, fg=MUTED, pady=2)
        bar.pack(side='left', padx=(7, 0))
        bar.bind('<Configure>', fit, add='+')
        row.pack(side='bottom', fill='x', padx=19, pady=(1, 6))
        return bar


def _disabled(button):
    try:
        return str(button['state']) == 'disabled'
    except (tk.TclError, KeyError):
        return False
