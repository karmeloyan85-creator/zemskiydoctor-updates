#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""🦷 КОНСТРУКТОР ПРАВИЛЬНОЙ КАРТЫ (фаза 1)
Вход:  свободный текст приёма (диктовка через Voice2Med или набранный)
Выход: карта по 14 разделам в правильных формулировках из учебных карт Карена.
Использование:
    python3 card_builder.py "текст приёма..."
    python3 card_builder.py приём.txt
    python3 card_builder.py --demo
"""
import os, re, sys, json, datetime

HERE = os.path.dirname(os.path.abspath(__file__))


def _data_file(name: str) -> str:
    """Справочники лежат рядом с программой; при отсутствии — понятная ошибка."""
    return os.path.join(HERE, name)


BANK_FILE = _data_file('шаблоны_нозологий.json')
MKBD_FILE = _data_file('мкб_с_индекс.json')

SECTION_ORDER = [
    'ЖАЛОБЫ', 'АНАМНЕЗ', 'ВНЕШНИЙ ОСМОТР', 'ОСМОТР ПОЛОСТИ РТА (ГИГИЕНА, СЛИЗИСТАЯ)',
    'ОДОНОГРАММА / ФОРМУЛА ЗУБОВ', 'ДОП. МЕТОДЫ (РЕНТГЕН)',
    'ПРЕДВАРИТЕЛЬНЫЙ ДИАГНОЗ', 'ДИФФЕРЕНЦИАЛЬНЫЙ ДИАГНОЗ', 'ОКОНЧАТЕЛЬНЫЙ ДИАГНОЗ',
    'ПЛАН ЛЕЧЕНИЯ', 'ПРОВЕДЕНО НА ПРИЁМЕ', 'РЕКОМЕНДАЦИИ',
]

MARKERS = [  # (регекс, раздел) — порядок важен: сначала специфичные
    (r'окончательный\s+диагноз', 'ОКОНЧАТЕЛЬНЫЙ ДИАГНОЗ'),
    (r'дифференц', 'ДИФФЕРЕНЦИАЛЬНЫЙ ДИАГНОЗ'),
    (r'(?:в\s+)?анамнезе\s+(?:бол|перенёс|перенес)', 'АНАМНЕЗ'),
    (r'^(?:диагноз|предварительный)', 'ПРЕДВАРИТЕЛЬНЫЙ ДИАГНОЗ'),
    (r'жалоб', 'ЖАЛОБЫ'),
    (r'внешн\w*\s+осмотр', 'ВНЕШНИЙ ОСМОТР'),
    (r'лимфоузл', 'ВНЕШНИЙ ОСМОТР'),
    (r'осмотр\s+полости', 'ОСМОТР ПОЛОСТИ РТА (ГИГИЕНА, СЛИЗИСТАЯ)'),
    (r'слизист|гигиен', 'ОСМОТР ПОЛОСТИ РТА (ГИГИЕНА, СЛИЗИСТАЯ)'),
    (r'рентген|снимок|клкт', 'ДОП. МЕТОДЫ (РЕНТГЕН)'),
    (r'формул', 'ОДОНОГРАММА / ФОРМУЛА ЗУБОВ'),
    (r'анамнез', 'АНАМНЕЗ'),
    (r'\bплан', 'ПЛАН ЛЕЧЕНИЯ'), (r'лечить', 'ПЛАН ЛЕЧЕНИЯ'), (r'рекомендуем', 'ПЛАН ЛЕЧЕНИЯ'),
    (r'проведено|сделано|налож|вылечил', 'ПРОВЕДЕНО НА ПРИЁМЕ'),
    (r'\bболит|боль\b', 'ЖАЛОБЫ'),
    (r'рекоменд', 'РЕКОМЕНДАЦИИ'),
    (r'зуб[ауеы]?', 'ОДОНОГРАММА / ФОРМУЛА ЗУБОВ'),
]


def section_for(sentence):
    low = sentence.lower()
    for pat, section in MARKERS:
        if re.search(pat, low):
            return section
    return None


def load_bank():
    try:
        with open(BANK_FILE, encoding='utf-8') as f:
            return json.load(f)
    except OSError as exc:
        raise FileNotFoundError(
            'Не найден справочник шаблонов %s — он должен лежать рядом с программой.' % os.path.basename(BANK_FILE)
        ) from exc


def detect_diagnosis(text, bank):
    """Ищем нозологию: по коду К##.## или по ключевым словам → шаблон с формулировками.

    При уверенности ниже порога шаблон НЕ подставляется (анти-галлюцинация).
    Ключевые фразы живой речи Карена учитываются (кариозная полость и т.п.)."""
    m = re.search(r'\b[КK]\d{2}\.\d{1,2}\b', text, re.IGNORECASE)
    code = m.group(0).replace('K', 'К') if m else None
    best, best_score = None, 0
    tl = text.lower().replace('ё', 'е')
    # клинические фразы → ключ к нозологии (как говорят, а не как в МКБ)
    PHRASES = {
        'кариозная полость': 'кариес',
        'кариозную полость': 'кариес',
        'кариозного зуба': 'кариес',
        'средняя глубина': 'кариес',
        'пуль пит': 'пульпит',
        'периодонтит': 'периодонтит',
        'гингивит': 'гингивит',
        'пародонтит': 'пародонтит',
        'флюс': 'периостит',
        'альвеолит': 'альвеолит',
        'киста': 'кисты',
        'клиновидн': 'клиновидный',
        'абфракц': 'клиновидный',
        'бруксизм': 'бруксизм',
        'скрежетание зубами': 'бруксизм',
        'рецесси': 'рецессия',
        'дисколор': 'дисколорит',
        'перикоронит': 'перикоронит',
    }
    for name, entry in bank.items():
        score = 0
        ecode = entry.get('диагноз_код')
        if code and ecode == code:
            score += 10
        for kw in re.split(r'[\s_]+', name.lower().replace('ё', 'е')):
            if len(kw) > 5 and kw in tl:
                score += 3
        for phrase, hint in PHRASES.items():
            if phrase in tl and hint in name.lower().replace('ё', 'е'):
                score += 4
        if score > best_score:
            best, best_score = entry, score
    if best_score < 3:
        return code, None
    return code, best


def parse_input(text):
    """Свободный текст → словарь разделов по маркерам. Двусмысленность — в предупреждения."""
    sections = {}
    warnings = []
    current = None
    for sentence in re.split(r'(?<=[.!?\n])\s+', text.replace('\n', ' ')):
        matched = section_for(sentence)
        if matched and matched != current:
            if current and len(re.findall(r'\w+', sentence.lower())) > 12:
                warnings.append(f'⚠ предложение с несколькими разделами, отнесено в «{matched}»: {sentence[:60]}…')
            current = matched
        if current:
            sections.setdefault(current, []).append(sentence.strip())
    parse_input.warnings = warnings
    return sections


def build_card(sections, template=None, diagnosis_code=None):
    now = datetime.datetime.now().strftime('%d.%m.%Y')
    out = [f'ЧЕРНОВИК ПРИЁМА · {now} — проверьте перед переносом в МИС', '=' * 56]
    out.append('Ничего не будет сохранено без вашего подтверждения. [Д] — диктовали, [Ш] — подставлено из учебной карты.')
    out.append('')
    if diagnosis_code:
        name = template.get('диагноз_название', '') if template else ''
        out.append(f'Диагноз: {diagnosis_code}. {name}'.rstrip())
    elif template and template.get('диагноз_код'):
        out.append(f"Диагноз: {template['диагноз_код']}. {template.get('диагноз_название','')}".rstrip())
    elif not template:
        out.append('Диагноз: — (нозология не распознана, формулировки из учебных карт НЕ подставлены)')
    out.append('')

    autofill_src = {}
    if template:
        autofill_src = {
            'ЖАЛОБЫ': template.get('жалобы'),
            'ОСМОТР ПОЛОСТИ РТА (ГИГИЕНА, СЛИЗИСТАЯ)': template.get('осмотр_полости_рта'),
            'ПРЕДВАРИТЕЛЬНЫЙ ДИАГНОЗ': template.get('предварительный_диагноз'),
            'ПЛАН ЛЕЧЕНИЯ': template.get('план_лечения'),
            'РЕКОМЕНДАЦИИ': template.get('рекомендации'),
        }

    filled, missing = 0, []
    for section in SECTION_ORDER:
        content = sections.get(section)
        if content:
            filled += 1
            out.append(f'{section}:')
            out.append('  ' + ' '.join(content))
            out.append('')
        elif autofill_src.get(section) and len(autofill_src[section]) > 40:
            out.append(f'{section}: [Ш — гипотеза по нозологии, проверьте]')
            out.append('  ' + autofill_src[section])
            out.append('')
        else:
            missing.append(section)
            out.append(f'{section}: — (не диктовалось)')
            out.append('')

    if missing:
        out.append('❗ НЕ ЗАПОЛНЕНО (проверьте обязательно): ' + ', '.join(missing))
        out.append('')
    out.append('=' * 56)
    out.append(f'Заполнено разделов: {filled} из {len(SECTION_ORDER)}')
    for w in getattr(parse_input, 'warnings', []):
        out.append(w)
    out.append('Черновик — перед сохранением в МИС проверьте лично.')
    return '\n'.join(out), filled


def demo():
    text = ('Пациент жалобы боли в зубе снизу справа от холодного и горячего, боль ночная. '
            'Анамнез аллергии отрицает. Осмотр полости рта гигиена удовлетворительная, слизистая без особенностей. '
            'Диагноз пульпит зуб 4.6. План лечение зуба 4.6, удаление пульпы, пломбировка каналов. '
            'Проведено анестезия инфильтрационная, наложена мышьяковистая паста, временная пломба. '
            'Рекомендации явиться через два дня.')
    code, template = detect_diagnosis(text, load_bank())
    sections = parse_input(text)
    card, filled = build_card(sections, template, code)
    print(card)


if __name__ == '__main__':
    args = sys.argv[1:]
    if not args or args[0] == '--demo':
        demo()
    elif os.path.exists(args[0]):
        text = open(args[0], encoding='utf-8').read()
        code, template = detect_diagnosis(text, load_bank())
        card, _ = build_card(parse_input(text), template, code)
        print(card)
    else:
        text = ' '.join(args)
        code, template = detect_diagnosis(text, load_bank())
        card, _ = build_card(parse_input(text), template, code)
        print(card)
