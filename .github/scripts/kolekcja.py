#!/usr/bin/env python3
"""Dodawanie i usuwanie filmów z kolekcji na podstawie zgłoszenia (issue) z formularza.

Uruchamiane przez GitHub Actions. Zmienne środowiskowe:
  TMDB_KEY  - klucz API TMDB (v3)
  OMDB_KEY  - klucz OMDb (opcjonalnie: oceny IMDb/Metacritic/RT)
  GITHUB_TOKEN, GITHUB_REPOSITORY, ISSUE_NUMBER, ISSUE_BODY, ISSUE_LABELS
"""
import json, os, re, sys, unicodedata, urllib.error, urllib.parse, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DATA = os.path.join(ROOT, 'filmy.json')
SITE = 'https://ciecioran.github.io/nasza-kolekcja-filmow/'
TMDB_KEY = os.environ.get('TMDB_KEY', '').strip()
OMDB_KEY = os.environ.get('OMDB_KEY', '').strip()

GENRES = {'Action': ['Akcja'], 'Adventure': ['Przygodowy'], 'Animation': ['Animacja'], 'Comedy': ['Komedia'],
          'Crime': ['Kryminał'], 'Documentary': ['Dokumentalny'], 'Drama': ['Dramat'], 'Family': ['Familijny'],
          'Fantasy': ['Fantasy'], 'History': ['Historyczny'], 'Horror': ['Horror'], 'Music': ['Musical'],
          'Mystery': ['Thriller'], 'Romance': ['Romans'], 'Science Fiction': ['Sci-Fi'], 'Thriller': ['Thriller'],
          'War': ['Wojenny'], 'Western': ['Western'], 'Action & Adventure': ['Akcja', 'Przygodowy'],
          'Kids': ['Familijny'], 'Sci-Fi & Fantasy': ['Sci-Fi', 'Fantasy'], 'War & Politics': ['Wojenny'],
          'Soap': ['Obyczajowy']}
GB = {'U': 0, 'PG': 7, '12': 12, '12A': 12, '15': 15, '18': 18}


def get(url, params=None):
    if params:
        url += ('&' if '?' in url else '?') + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={'User-Agent': 'nasza-kolekcja-filmow', 'Accept': 'application/json'})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def tmdb(path, **params):
    params['api_key'] = TMDB_KEY
    return json.loads(get('https://api.themoviedb.org/3/' + path, params))


def gh(method, path, body=None):
    req = urllib.request.Request('https://api.github.com/repos/%s/%s' % (os.environ['GITHUB_REPOSITORY'], path),
                                 data=json.dumps(body).encode() if body is not None else None, method=method,
                                 headers={'Authorization': 'Bearer ' + os.environ['GITHUB_TOKEN'],
                                          'Accept': 'application/vnd.github+json', 'User-Agent': 'nasza-kolekcja-filmow'})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def reply(text, close=False):
    n = os.environ.get('ISSUE_NUMBER')
    if not n:
        print(text)
        return
    gh('POST', 'issues/%s/comments' % n, {'body': text})
    if close:
        gh('PATCH', 'issues/%s' % n, {'state': 'closed', 'state_reason': 'completed'})


def line(v):
    """Pierwsza niepusta linia (pola tekstowe w formularzu są jednoliniowe)."""
    for x in (v or '').splitlines():
        if x.strip():
            return x.strip()
    return ''


def form(body):
    out = {}
    for m in re.finditer(r'^###\s+(.+?)\s*\n(.*?)(?=^###\s|\Z)', body or '', flags=re.M | re.S):
        v = m.group(2).strip()
        out[m.group(1).strip()] = '' if v == '_No response_' else v
    return out


def norm(s):
    s = unicodedata.normalize('NFD', str(s).lower().replace('ł', 'l'))
    s = ''.join(c for c in s if unicodedata.category(c) != 'Mn')
    return ' '.join(re.sub(r'[^a-z0-9]+', ' ', s).split())


def load():
    with open(DATA, encoding='utf-8') as f:
        return json.load(f)


def save(d):
    # Nasze ręczne kategorie wiekowe (as == 'WL') są nienaruszalne: żaden automat ich nie nadpisuje.
    if os.path.exists(DATA):
        own = {(r.get('tt') or r.get('pl'), r.get('n')): (r.get('age'), r['as']) for r in load() if r.get('as') == 'WL'}
        for r in d:
            k = (r.get('tt') or r.get('pl'), r.get('n'))
            if k in own:
                r['age'], r['as'] = own[k]
    with open(DATA, 'w', encoding='utf-8') as f:
        f.write('[\n' + ',\n'.join(json.dumps(r, ensure_ascii=False) for r in d) + '\n]\n')


def age_from(certs):
    """certs: dict kraj -> lista oznaczeń. Zwraca (wiek, źródło)."""
    for c in certs.get('PL', []):
        c = c.strip().lower()
        if c in ('b.o.', 'bo', 'al', 'bez ograniczeń'):
            return 0, 'PL'
        m = re.match(r'^(\d+)\+?$', c)
        if m:
            return int(m.group(1)), 'PL'
    for c in certs.get('DE', []):
        m = re.match(r'^(\d+)$', c.strip())
        if m:
            return int(m.group(1)), 'DE'
    for c in certs.get('GB', []):
        if c.strip().upper() in GB:
            return GB[c.strip().upper()], 'UK'
    return None, None


def parse_seasons(s):
    m = re.match(r'^\s*(\d+)\s*(?:[-–]\s*(\d+))?\s*$', s or '')
    return (int(m.group(1)), int(m.group(2) or m.group(1))) if m else None


def find(title, year, imdb):
    if imdb:
        tt = re.search(r'tt\d+', imdb)
        if tt:
            f = tmdb('find/' + tt.group(0), external_source='imdb_id')
            if f.get('movie_results'):
                return 'movie', f['movie_results'][0]['id']
            if f.get('tv_results'):
                return 'tv', f['tv_results'][0]['id']
    res = []
    for lang in ('pl-PL', 'en-US'):
        r = tmdb('search/multi', query=title, language=lang, include_adult='false')
        res = [x for x in r.get('results', []) if x.get('media_type') in ('movie', 'tv')]
        if res:
            break
    if not res:
        return None
    if year:
        def yr(x):
            return (x.get('release_date') or x.get('first_air_date') or '')[:4]
        exact = [x for x in res if yr(x) == str(year)]
        near = [x for x in res if yr(x).isdigit() and abs(int(yr(x)) - int(year)) <= 1]
        res = exact or near or res
    nt = norm(title)
    best = sorted(res, key=lambda x: (-(norm(x.get('title') or x.get('name') or '') == nt or
                                        norm(x.get('original_title') or x.get('original_name') or '') == nt),
                                      -x.get('popularity', 0)))[0]
    return best['media_type'], best['id']


def imdb_only(t):
    return bool(re.fullmatch(r'\s*(https?://\S*imdb\S*|tt\d+)\s*', t or ''))


def add(f, over=None):
    title = line(f.get('Tytuł', ''))
    year = re.sub(r'\D', '', line(f.get('Rok produkcji (jeśli wiesz)', '')))[:4]
    imdb = line(f.get('Link do IMDb (jeśli wiesz)', ''))
    nosnik = line(f.get('Nośnik', '')) or 'Inne'
    wer = ' '.join(re.findall(r'-\s*\[[xX]\]\s*(\w+)', f.get('Wersja polska', '')))
    seasons = parse_seasons(line(f.get('Sezony (tylko seriale, np. 1 albo 1-3)', '')))
    if not title and not imdb:
        reply('Nie widzę tytułu. Wpisz tytuł w zgłoszeniu (edytuj je), a spróbuję jeszcze raz.')
        return False
    hit = find(title, year, imdb)
    if not hit:
        reply('Nie znalazłem „%s” w bazie TMDB. Sprawdź pisownię albo dodaj link do IMDb (edytuj zgłoszenie), '
              'a spróbuję jeszcze raz.' % title)
        return False
    kind, tid = hit
    extra = 'external_ids,videos,credits,' + ('release_dates' if kind == 'movie' else 'content_ratings')
    pl = tmdb('%s/%s' % (kind, tid), language='pl-PL', append_to_response=extra, include_video_language='pl,en,null')
    en = tmdb('%s/%s' % (kind, tid), language='en-US')
    tt = (pl.get('external_ids') or {}).get('imdb_id') or pl.get('imdb_id') or ''
    rec = {}
    if kind == 'movie':
        rec['dir'] = ', '.join(c['name'] for c in pl.get('credits', {}).get('crew', []) if c.get('job') == 'Director')
        rec['pl'] = pl.get('title') or en.get('title')
        rec['en'] = en.get('title') or pl.get('original_title')
        rec['t'] = 'Film'
        rec['y'] = int((pl.get('release_date') or '0')[:4] or 0) or (int(year) if year else '')
    else:
        rec['dir'] = ', '.join(c['name'] for c in pl.get('created_by', []))
        rec['pl'] = pl.get('name') or en.get('name')
        rec['en'] = en.get('name') or pl.get('original_name')
        rec['t'] = 'Serial'
        rec['y'] = int((pl.get('first_air_date') or '0')[:4] or 0) or (int(year) if year else '')
    # TMDB bez polskiego tłumaczenia zwraca tytuł oryginalny (np. grecki); wtedy bierzemy tytuł wpisany w zgłoszeniu
    orig = pl.get('original_title') or pl.get('original_name') or ''
    if title and not imdb_only(title) and rec['pl'] == orig and pl.get('original_language') != 'pl' and norm(title) != norm(orig):
        rec['pl'] = title
    g = []
    for x in en.get('genres', []):
        for y in GENRES.get(x['name'], []):
            if y not in g:
                g.append(y)
    rec['g'] = ', '.join(g[:3])
    if year and kind == 'movie':
        rec['y'] = int(year)  # rok podany przez Was ma pierwszeństwo
    rec['n'] = nosnik if nosnik in ('Blu-ray', 'DVD') else 'Inne'
    rec['o'] = 'tak' if (pl.get('original_language') == 'pl') else ''
    rec['s'] = 'tak' if 'napisy' in wer else ''
    rec['l'] = 'tak' if 'lektor' in wer else ''
    rec['d'] = 'tak' if 'dubbing' in wer else ''
    if tt:
        rec['tt'] = tt
    # oceny z OMDb
    if tt and OMDB_KEY:
        try:
            o = json.loads(get('https://www.omdbapi.com/', {'i': tt, 'apikey': OMDB_KEY}))
            if o.get('imdbRating') not in (None, 'N/A'):
                rec['ir'] = o['imdbRating']
            for r in o.get('Ratings', []):
                if r.get('Source') == 'Rotten Tomatoes':
                    rec['rt'] = r['Value']
            if o.get('Metascore') not in (None, 'N/A'):
                rec['mc'] = o['Metascore']
        except Exception as e:  # oceny są dodatkiem
            print('OMDb:', e)
    # wiek
    certs = {}
    if kind == 'movie':
        for c in pl.get('release_dates', {}).get('results', []):
            certs[c['iso_3166_1']] = [x.get('certification', '') for x in c.get('release_dates', []) if x.get('certification')]
    else:
        for c in pl.get('content_ratings', {}).get('results', []):
            if c.get('rating'):
                certs[c['iso_3166_1']] = [c['rating']]
    a, src = age_from(certs)
    if a is not None:
        rec['age'], rec['as'] = a, src
    # zwiastun
    vids = [v for v in pl.get('videos', {}).get('results', []) if v.get('site') == 'YouTube' and v.get('type') in ('Trailer', 'Teaser')]
    vids.sort(key=lambda v: -((100 if v.get('iso_639_1') == 'pl' else 50 if v.get('iso_639_1') == 'en' else 0) +
                              (20 if v['type'] == 'Trailer' else 10) + (5 if v.get('official') else 0)))
    if vids:
        rec['tr'], rec['trl'] = vids[0]['key'], vids[0].get('iso_639_1') or ''
    # długość / sezony
    if kind == 'movie':
        if pl.get('runtime'):
            rec['min'] = pl['runtime']
    else:
        ss = []
        for s in pl.get('seasons', []):
            n = s.get('season_number')
            if not n or (seasons and not seasons[0] <= n <= seasons[1]):
                continue
            sd = tmdb('tv/%s/season/%s' % (tid, n))
            eps = sd.get('episodes', [])
            if not eps:
                continue
            rts = [e['runtime'] for e in eps if e.get('runtime')]
            ss.append([n, len(eps), round(sum(rts) / len(rts)) if rts else 0, sum(rts), (s.get('air_date') or '')[:4]])
        if ss:
            rec['ss'] = ss
            if seasons:
                a1, a2 = ss[0][0], ss[-1][0]
                if a1 == a2:
                    rec['pl'] += ': Sezon %d' % a1
                    rec['en'] += ': Season %d' % a1
                else:
                    rec['pl'] += ': Sezony %d-%d' % (a1, a2)
                    rec['en'] += ': Seasons %d-%d' % (a1, a2)
                rec['y'] = int(ss[0][4]) if str(ss[0][4]).isdigit() else rec['y']
    # plakat
    if pl.get('poster_path') or en.get('poster_path'):
        pid = tt or 'tmdb%s%s' % (kind[0], tid)
        img = get('https://image.tmdb.org/t/p/w185' + (pl.get('poster_path') or en.get('poster_path')))
        os.makedirs(os.path.join(ROOT, 'p'), exist_ok=True)
        with open(os.path.join(ROOT, 'p', pid + '.jpg'), 'wb') as fh:
            fh.write(img)
        rec['p'] = 1
        if not tt:
            rec['pu'] = 'p/%s.jpg' % pid
    for k, v in (over or {}).items():
        rec[k] = v  # wartości podane ręcznie (np. tytuł z okładki płyty) mają pierwszeństwo
    d = load()
    for r in d:
        if norm(r.get('pl')) == norm(rec['pl']) and r.get('n') == rec['n']:
            reply('**„%s” już jest w kolekcji** (%s, %s). Nic nie dodaję.' % (r['pl'], r.get('y', ''), r.get('n', '')), close=True)
            return False
    d.append(rec)
    save(d)
    lines = ['Dodane: **%s**' % rec['pl']]
    if rec.get('en') and norm(rec['en']) != norm(rec['pl']):
        lines.append('Tytuł oryginalny/angielski: %s' % rec['en'])
    lines.append('Rok: %s · %s · %s · nośnik: %s' % (rec.get('y', '?'), rec['t'], rec.get('g') or 'gatunek nieznany', rec['n']))
    lines.append('Od ilu lat: %s' % (('bez ograniczeń' if rec.get('age') == 0 else '%s+' % rec['age']) if 'age' in rec else 'brak oznaczenia'))
    lines.append('IMDb: %s · plakat: %s · zwiastun: %s' % (rec.get('ir', 'brak'), 'tak' if rec.get('p') else 'brak', 'tak' if rec.get('tr') else 'brak'))
    if tt:
        lines.append('https://www.imdb.com/title/%s/' % tt)
    lines.append('')
    lines.append('Na stronie pojawi się za ok. minutę: %s' % SITE)
    lines.append('Jeśli to nie ten film, załóż zgłoszenie „Usuń film” i dodaj go jeszcze raz z linkiem do IMDb.')
    reply('\n'.join(lines), close=True)
    return True


def remove(f):
    title = line(f.get('Tytuł (tak jak na stronie)', ''))
    year = re.sub(r'\D', '', line(f.get('Rok produkcji', '')))[:4]
    nos = line(f.get('Nośnik (gdy macie kilka wydań)', ''))
    if nos not in ('Blu-ray', 'DVD', 'Inne'):
        nos = ''
    d = load()
    nt = norm(title)
    hits = [r for r in d if norm(r.get('pl')) == nt or norm(r.get('en')) == nt]
    if year:
        hits = [r for r in hits if str(r.get('y')) == year]
    if nos:
        hits = [r for r in hits if r.get('n') == nos]
    if len(hits) != 1:
        if len(hits) > 1:
            msg = 'Pasuje kilka pozycji: ' + '; '.join('„%s” (%s, %s)' % (r['pl'], r.get('y', ''), r.get('n', '')) for r in hits)
            msg += '. Wybierz nośnik w zgłoszeniu (edytuj je), a spróbuję jeszcze raz.'
        else:
            cand = [r for r in d if nt and nt in norm(r.get('pl', '') + ' ' + r.get('en', ''))][:10]
            msg = 'Nie znalazłem „%s”%s.' % (title, ' z roku %s' % year if year else '')
            if cand:
                msg += ' Podobne: ' + '; '.join('„%s” (%s, %s)' % (r['pl'], r.get('y', ''), r.get('n', '')) for r in cand) + '.'
            msg += ' Popraw tytuł albo rok w zgłoszeniu (edytuj je).'
        reply(msg)
        return False
    r = hits[0]
    d.remove(r)
    save(d)
    reply('Usunięte z kolekcji: **%s** (%s, %s). Strona zaktualizuje się za ok. minutę.' % (r['pl'], r.get('y', ''), r.get('n', '')), close=True)
    return True


def yt_ok(key):
    """Czy film na YouTube istnieje i da się go osadzić na stronie."""
    try:
        get('https://www.youtube.com/oembed', {'url': 'https://www.youtube.com/watch?v=' + key, 'format': 'json'})
        return True
    except urllib.error.HTTPError as e:
        return e.code not in (400, 401, 403, 404)  # inne błędy: nie ruszamy
    except Exception:
        return True


def trailers_for(tt):
    """Zwiastuny z TMDB dla tytułu (od najlepszego): lista (klucz, język)."""
    f = tmdb('find/' + tt, external_source='imdb_id')
    if f.get('tv_results') and not f.get('movie_results'):
        kind, tid = 'tv', f['tv_results'][0]['id']
    elif f.get('movie_results'):
        kind, tid = 'movie', f['movie_results'][0]['id']
    else:
        return []
    v = tmdb('%s/%s/videos' % (kind, tid), include_video_language='pl,en,null')
    vids = [x for x in v.get('results', []) if x.get('site') == 'YouTube' and x.get('type') in ('Trailer', 'Teaser')]
    vids.sort(key=lambda x: -((100 if x.get('iso_639_1') == 'pl' else 50 if x.get('iso_639_1') == 'en' else 0) +
                              (20 if x['type'] == 'Trailer' else 10) + (5 if x.get('official') else 0)))
    return [(x['key'], x.get('iso_639_1') or '') for x in vids]


def check_trailers(d):
    """Sprawdza zwiastuny; niedziałające podmienia, brakujące próbuje znaleźć."""
    fixed, removed, found = [], [], []
    cache = {}
    for r in d:
        if r.get('trm'):  # zwiastun dodany ręcznie: nie ruszamy
            continue
        tt = r.get('tt')
        key = r.get('tr')
        if key and yt_ok(key):
            continue
        if not tt or not TMDB_KEY:
            continue
        try:
            if tt not in cache:
                cache[tt] = trailers_for(tt)
            new = next(((k, l) for k, l in cache[tt] if k != key and yt_ok(k)), None)
        except Exception as e:
            print('TMDB', tt, e)
            continue
        if new:
            r['tr'], r['trl'] = new
            (fixed if key else found).append(r['pl'])
        elif key:
            r.pop('tr', None)
            r.pop('trl', None)
            removed.append(r['pl'])
    return fixed, removed, found


def refresh():
    """Odświeża oceny z OMDb i pobiera plakaty, które były tylko linkami."""
    import datetime
    if not OMDB_KEY:
        reply('Brakuje klucza OMDb w ustawieniach repozytorium (sekret OMDB_KEY).')
        return False
    d = load()
    seen, changed, errors, posters = {}, [], 0, 0
    for r in d:
        tt = r.get('tt')
        if not tt:
            continue
        if tt not in seen:
            try:
                seen[tt] = json.loads(get('https://www.omdbapi.com/', {'i': tt, 'apikey': OMDB_KEY}))
            except Exception as e:
                print('OMDb', tt, e)
                seen[tt] = None
                errors += 1
        o = seen[tt]
        if not o or o.get('Response') == 'False':
            continue
        new = {}
        if o.get('imdbRating') not in (None, 'N/A'):
            new['ir'] = o['imdbRating']
        if o.get('Metascore') not in (None, 'N/A'):
            new['mc'] = o['Metascore']
        for x in o.get('Ratings', []):
            if x.get('Source') == 'Rotten Tomatoes':
                new['rt'] = x['Value']
        old_ir = r.get('ir')
        for k, v in new.items():
            r[k] = v
        if old_ir and new.get('ir') and old_ir != new['ir']:
            changed.append('%s: %s → %s' % (r['pl'], old_ir, new['ir']))
        pu = r.get('pu', '')
        if pu.startswith('http'):
            try:
                img = get(pu)
                with open(os.path.join(ROOT, 'p', tt + '.jpg'), 'wb') as fh:
                    fh.write(img)
                r.pop('pu')
                r['p'] = 1
                posters += 1
            except Exception as e:
                print('plakat', tt, e)
    fixed, removed, found = check_trailers(d)
    save(d)
    with open(os.path.join(ROOT, 'meta.json'), 'w') as fh:
        json.dump({'oceny': datetime.date.today().isoformat()}, fh)
    msg = ['Oceny odświeżone dla %d tytułów.' % len(seen)]
    if changed:
        msg.append('Zmieniona ocena IMDb (%d): ' % len(changed) + '; '.join(changed[:40]) + (' …' if len(changed) > 40 else ''))
    else:
        msg.append('Żadna ocena IMDb się nie zmieniła.')
    if posters:
        msg.append('Pobrane plakaty: %d.' % posters)
    if fixed:
        msg.append('Podmienione zwiastuny, bo stare przestały działać (%d): ' % len(fixed) + '; '.join(fixed))
    if found:
        msg.append('Nowe zwiastuny dla tytułów, które ich nie miały (%d): ' % len(found) + '; '.join(found))
    if removed:
        msg.append('Zwiastun przestał działać i nie ma zastępstwa (%d): ' % len(removed) + '; '.join(removed))
    if not (fixed or found or removed):
        msg.append('Wszystkie zwiastuny działają.')
    if errors:
        msg.append('Nie udało się pobrać: %d (spróbuję następnym razem).' % errors)
    reply('\n\n'.join(msg), close=True)
    return True


BULK = os.path.join(ROOT, '.github', 'do-dodania.json')


def bulk():
    """Dodaje hurtowo filmy z pliku .github/do-dodania.json (uruchamiane ręcznie, tryb „hurt”).

    Każda pozycja: {"tytul", "rok", "imdb", "nosnik", "wersja": ["napisy", "lektor", "dubbing"],
    "zmien": {pola nadpisujące, np. "pl": tytuł z okładki}}. Po przetworzeniu plik jest usuwany.
    """
    if not os.path.exists(BULK):
        print('Brak pliku', BULK)
        return False
    with open(BULK, encoding='utf-8') as fh:
        items = json.load(fh)
    added = 0
    for it in items:
        f = {'Tytuł': it.get('tytul', ''), 'Rok produkcji (jeśli wiesz)': str(it.get('rok', '')),
             'Link do IMDb (jeśli wiesz)': it.get('imdb', ''), 'Nośnik': it.get('nosnik', 'DVD'),
             'Wersja polska': '\n'.join('- [X] ' + w for w in it.get('wersja', []))}
        print('=== %s' % (it.get('tytul') or it.get('imdb')))
        try:
            if add(f, it.get('zmien')):
                added += 1
        except Exception as e:
            print('BŁĄD:', e)
    os.remove(BULK)
    print('Dodano %d z %d.' % (added, len(items)))
    return True


def main():
    labels = os.environ.get('ISSUE_LABELS', '')
    f = form(os.environ.get('ISSUE_BODY', ''))
    try:
        if os.environ.get('MODE') == 'bulk':
            ok = bulk()
        elif os.environ.get('MODE') == 'refresh' or 'odswiez-oceny' in labels:
            ok = refresh()
        elif 'usun-film' in labels:
            ok = remove(f)
        elif 'dodaj-film' in labels:
            if not TMDB_KEY:
                reply('Brakuje klucza TMDB w ustawieniach repozytorium (sekret TMDB_KEY).')
                ok = False
            else:
                ok = add(f)
        else:
            ok = False
    except Exception as e:
        reply('Coś poszło nie tak: `%s`. Spróbuj edytować zgłoszenie, żeby uruchomić je jeszcze raz.' % e)
        raise
    with open(os.environ.get('GITHUB_OUTPUT', os.devnull), 'a') as fh:
        fh.write('changed=%s\n' % ('true' if ok else 'false'))


if __name__ == '__main__':
    main()
