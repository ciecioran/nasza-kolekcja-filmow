#!/usr/bin/env python3
"""Tworzy kolekcja.xlsx z filmy.json (do pobrania ze strony)."""
import json, os
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
d = json.load(open(os.path.join(ROOT, 'filmy.json'), encoding='utf-8'))
SRC = {'PL': 'Polska', 'DE': 'Niemcy (FSK)', 'UK': 'Wielka Brytania (BBFC)', 'WL': 'Nasze oznaczenie'}
cols = [('Reżyser/Twórca', 'dir', 28), ('Tytuł PL', 'pl', 40), ('Tytuł ENG/ORG', 'en', 40), ('Typ', 't', 9),
        ('Gatunek', 'g', 24), ('Rok', 'y', 7), ('Nośnik', 'n', 9), ('ORG PL', 'o', 8), ('Napisy PL', 's', 10),
        ('Lektor PL', 'l', 10), ('Dubbing PL', 'd', 11), ('IMDb', 'imdb', 38), ('Ocena IMDb', 'ir', 11),
        ('Metacritic', 'mc', 11), ('Od ilu lat', 'age', 11), ('Źródło oznaczenia', 'as', 22),
        ('Czas trwania (min)', 'min', 18), ('Odcinki (sezon: liczba)', 'ss', 36)]
wb = Workbook(); ws = wb.active; ws.title = 'Filmy'
ws.append([c[0] for c in cols])
for c in ws[1]:
    c.font = Font(bold=True, color='FFFFFF'); c.fill = PatternFill('solid', fgColor='0B4FC4')
for r in sorted(d, key=lambda r: str(r.get('pl', '')).lower()):
    row = []
    for _, k, _ in cols:
        v = r.get(k, '')
        if k == 'imdb':
            v = 'https://www.imdb.com/title/%s/' % r['tt'] if r.get('tt') else ''
        elif k == 'age':
            v = '' if v in ('', None) else ('bez ograniczeń' if v == 0 else v)
        elif k == 'as':
            v = SRC.get(v, '')
        elif k == 'ss':
            v = ', '.join('S%s: %s' % (s[0], s[1]) for s in v) if v else ''
        elif k == 'ir' and v:
            v = float(v)
        row.append(v)
    ws.append(row)
for i, c in enumerate(cols, 1):
    ws.column_dimensions[get_column_letter(i)].width = c[2]
ws.freeze_panes = 'A2'; ws.auto_filter.ref = ws.dimensions
wb.save(os.path.join(ROOT, 'kolekcja.xlsx'))
print('kolekcja.xlsx:', len(d))
