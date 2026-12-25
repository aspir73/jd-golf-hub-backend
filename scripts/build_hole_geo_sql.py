#!/usr/bin/env python3
"""OpenStreetMap(© OpenStreetMap contributors, ODbL)의 골프 홀 라인·그린 폴리곤으로 gc_holes의
티/그린 좌표(tee_lat, tee_lon, green_lat, green_lon)를 채우는 UPDATE SQL을 만든다.

사용: python -I scripts/build_hole_geo_sql.py <캐시폴더>
  - 캐시폴더에 courses/holes/greens.json이 없으면 Overpass에서 받아 저장한다(한 번만 받음).
  - 결과: data/gc_hole_geo_seed.sql (UPDATE만 있음 - 컬럼은 migrations/0009에서 추가)
        data/gc_hole_geo_report.csv (클럽별 적재/제외 집계)

잘못된 거리를 안내하지 않도록 보수적으로 매칭한다.
  1) 클럽명이 OSM golf_course 이름과 맞아야 한다.
  2) 클럽 내 홀 번호가 유일하거나, OSM 홀 라인의 코스명 태그가 DB 코스명과 맞을 때만 홀 번호로 연결한다.
  3) 홀 라인 끝점 60m 안에 그린 폴리곤이 있어야 한다(없으면 제외).
  4) OSM par와 DB par가 다르면 제외, 홀 라인 길이가 DB 티 거리(어느 티든)와 ±25% 넘게 다르면 제외.
"""
import csv, json, math, os, re, sys, time, urllib.parse, urllib.request, collections

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, 'data')
CACHE = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, '.osm-cache')
os.makedirs(CACHE, exist_ok=True)

QUERIES = {
    'courses': 'way["leisure"="golf_course"](area.k);relation["leisure"="golf_course"](area.k);out center bb tags;',
    'holes': 'way["golf"="hole"](area.k);out geom tags;',
    'greens': 'way["golf"="green"](area.k);out center tags;',
}


def load(name):
    p = os.path.join(CACHE, name + '.json')
    if not os.path.exists(p):
        q = '[out:json][timeout:300][maxsize:1073741824];area["ISO3166-1"="KR"]->.k;(' + QUERIES[name].split(';out')[0] + ';);out' + QUERIES[name].split(';out')[1]
        req = urllib.request.Request('https://overpass-api.de/api/interpreter', urllib.parse.urlencode({'data': q}).encode(),
                                     {'User-Agent': 'jd-golf-hub-geo-build'})
        json.dump(json.load(urllib.request.urlopen(req, timeout=400))['elements'], open(p, 'w', encoding='utf-8'), ensure_ascii=False)
        time.sleep(3)
    return json.load(open(p, encoding='utf-8'))


def rd(name):
    return list(csv.DictReader(open(os.path.join(DATA, name), encoding='utf-8-sig')))


STRIP = ['골프앤리조트', '골프&리조트', '컨트리클럽', '골프클럽', '골프장', '골프리조트', '리조트', 'country club', 'golf club', 'golf & resort', 'golf', 'cc', 'gc', '클럽', '컨트리']


def norm(s):
    s = (s or '').lower()
    s = re.sub(r'\(.*?\)|\[.*?\]', '', s)
    for w in STRIP:
        s = s.replace(w, '')
    return re.sub(r'[^0-9a-z가-힣]', '', s)


def cnorm(s):  # 코스명 비교용(‘코스’ 제거)
    return re.sub(r'코스|course', '', norm(re.sub(r'\(.*?\)', '', s or '')))


def hav(a, b, c, d):
    r = math.pi / 180
    x = math.sin((c - a) * r / 2) ** 2 + math.cos(a * r) * math.cos(c * r) * math.sin((d - b) * r / 2) ** 2
    return 12742000 * math.asin(math.sqrt(x))


def line_len(geo):
    return sum(hav(geo[i]['lat'], geo[i]['lon'], geo[i + 1]['lat'], geo[i + 1]['lon']) for i in range(len(geo) - 1))


RANGE = re.compile(r'\((\d+)\s*~\s*(\d+)\s*번\)')
KO = {'lake': '레이크', 'lakes': '레이크스', 'garden': '가든', 'nature': '네이처', 'valley': '밸리', 'mountain': '마운틴', 'hills': '힐스', 'hill': '힐',
      'road': '로드', 'sky': '스카이', 'ocean': '오션', 'sea': '시', 'pine': '파인', 'forest': '포레스트', 'dunes': '듄스', 'old': '올드', 'east': '이스트',
      'west': '웨스트', 'south': '사우스', 'north': '노스', 'cocoon': '코쿤', 'temple': '템플', 'cloud': '클라우드', 'links': '링크스', 'royal': '로얄',
      'classic': '클래식', 'champion': '챔피언', 'river': '리버', 'star': '스타', 'sun': '선', 'moon': '문', 'blue': '블루', 'red': '레드', 'white': '화이트',
      'gold': '골드', 'park': '파크', 'field': '필드', 'wood': '우드', 'creek': '크릭', 'spring': '스프링', 'bay': '베이', 'island': '아일랜드', 'grand': '그랜드',
      'castle': '캐슬', 'palace': '팰리스', 'pearl': '펄', 'diamond': '다이아몬드', 'ruby': '루비', 'emerald': '에메랄드', 'sapphire': '사파이어',
      'dream': '드림', 'wind': '윈드', 'rock': '락', 'stone': '스톤', 'peak': '피크', 'ridge': '릿지', 'summit': '서밋', 'meadow': '메도우', 'lotus': '로터스'}


def ko_words(s):
    return re.sub(r'[A-Za-z]+', lambda m: KO.get(m.group(0).lower(), m.group(0)), s or '')


def main():
    courses, holes, greens = load('courses'), load('holes'), load('greens')
    clubs = rd('golf_clubs.csv')
    db_courses = collections.defaultdict(list)
    for c in rd('courses.csv'):
        db_courses[c['club_id']].append(c)
    db_holes = collections.defaultdict(list)
    for h in rd('holes.csv'):
        db_holes[h['club_id']].append(h)

    oc = []
    for c in courses:
        nm = c.get('tags', {}).get('name') or c.get('tags', {}).get('name:ko') or ''
        if c.get('bounds') and norm(nm):
            oc.append((norm(nm), c['bounds']))

    def names(r):
        out = {norm(r['official_name']), norm(r['request_name'])}
        for p in (r.get('mcst_registered_names') or '').split('|'):
            out.add(norm(re.sub(r'\(.*?\)', '', p)))
        return {n for n in out if len(n) >= 2}

    club_boxes = {}
    for r in clubs:
        ns = names(r)
        bx = [b for ko, b in oc if any(n == ko or (len(n) >= 3 and (n in ko or ko in n)) for n in ns)]
        if bx:
            club_boxes[r['club_id']] = bx

    def inside(lat, lon, b, pad=0.0005):
        return b['minlat'] - pad <= lat <= b['maxlat'] + pad and b['minlon'] - pad <= lon <= b['maxlon'] + pad

    area = lambda b: (b['maxlat'] - b['minlat']) * (b['maxlon'] - b['minlon'])
    gpts = [(g['center']['lat'], g['center']['lon']) for g in greens]

    def near_green(p, lim=60):
        best = None
        for gl, go in gpts:
            if abs(gl - p['lat']) > 0.002 or abs(go - p['lon']) > 0.002:
                continue
            d = hav(p['lat'], p['lon'], gl, go)
            if best is None or d < best[0]:
                best = (d, gl, go)
        return best if best and best[0] <= lim else None

    per = collections.defaultdict(list)
    for h in holes:
        geo = h.get('geometry') or []
        if len(geo) < 2:
            continue
        best = None
        for cid, bx in club_boxes.items():
            for b in bx:
                if inside(geo[0]['lat'], geo[0]['lon'], b) or inside(geo[-1]['lat'], geo[-1]['lon'], b):
                    if best is None or area(b) < best[0]:
                        best = (area(b), cid)
        if best:
            per[best[1]].append(h)

    sql, report = [], []
    for r in clubs:
        cid = r['club_id']
        st = collections.Counter()
        dh = db_holes.get(cid, [])
        st['db_holes'] = len(dh)
        cands = collections.defaultdict(list)  # (course_key, ref) → [(tee, green, h)]
        seen = set()
        for h in per.get(cid, []):
            t = h.get('tags', {})
            ref = t.get('ref') or t.get('name', '')
            if not re.fullmatch(r'\d{1,2}', ref or ''):
                st['skip_no_ref'] += 1
                continue
            geo = h['geometry']
            e1, e0 = near_green(geo[-1]), near_green(geo[0])
            if not e1 and not e0:
                st['skip_no_green'] += 1
                continue
            if e1 and (not e0 or e1[0] <= e0[0]):
                g, tee, geo2 = e1, geo[0], geo
            else:
                g, tee, geo2 = e0, geo[-1], list(reversed(geo))
            key = (cnorm(ko_words(t.get('golf:course:name', ''))), ref, round(g[1], 4), round(g[2], 4))
            if key in seen:
                continue
            seen.add(key)
            cands[(cnorm(ko_words(t.get('golf:course:name', ''))), ref)].append((tee, g, t, line_len(geo2)))
        unique_no = len({x['hole_no'] for x in dh}) == len(dh)
        groups = {ck for ck, _ in cands}
        hole_by_course = collections.defaultdict(list)
        for x in dh:
            hole_by_course[x['course_id']].append(x)

        def evaluate(courseholes, ck, off):
            """(hole, tee, green) 목록과 검증 탈락 집계. ck: OSM 코스명 태그(정규화), off: 홀 번호 오프셋."""
            res, rej = [], collections.Counter()
            for x in courseholes:
                ref = str(int(x['hole_no']) + off) if x['hole_no'] else ''
                pool = cands.get((ck, ref), [])
                if not pool:
                    rej['miss_unmapped'] += 1
                    continue
                lens = [int(x[k]) for k in ('white_tee_m', 'red_tee_m', 'blue_tee_m', 'black_tee_m', 'base_tee_length_m') if x.get(k)]
                ok = []
                for tee, g, t, ll in pool:
                    if t.get('par', '').isdigit() and x['par'] and int(t['par']) != int(x['par']):
                        rej['reject_par'] += 1
                        continue
                    if lens and not any(0.75 <= ll / L <= 1.25 for L in lens):
                        rej['reject_len'] += 1
                        continue
                    ok.append((tee, g))
                if len(ok) != 1:
                    rej['miss_ambiguous' if ok else 'miss_rejected'] += 1
                    continue
                res.append((x, ok[0][0], ok[0][1]))
            return res, rej

        plan = {}  # course_id → (ck, off)
        dbc = db_courses.get(cid, [])
        for co in dbc:
            m = RANGE.search(co['course_name'] or '')
            off = int(m.group(1)) - 1 if m else 0
            raw = RANGE.sub('', co['course_name'] or '')
            parts = [re.sub(r'\([^)]*\)', '', raw)] + [a.strip() for a in re.findall(r'\(([^)0-9]*)\)', raw)]
            labs = {cnorm(ko_words(re.sub(r'\b(out|in)\b|전반|후반', '', pt, flags=re.I))) for pt in parts}
            labs = {x for x in labs if x}
            hit = {ck for ck in groups if ck and any(ck == lb or (len(lb) >= 2 and len(ck) >= 2 and (ck in lb or lb in ck)) for lb in labs)}
            if len(hit) == 1:
                plan[co['course_id']] = (next(iter(hit)), off)
                continue
            if not labs and m and '' in groups:
                plan[co['course_id']] = ('', off)
                continue
            if unique_no and len(dbc) == 1:
                best = max(groups, key=lambda ck: sum(1 for (k2, _) in cands if k2 == ck), default=None)
                if best is not None:
                    plan[co['course_id']] = (best, 0)
        # 남은 코스·남은 OSM 코스명이 각각 1개뿐이면(소거법) 짝지어 보고, 홀 80% 이상이 파·거리 검증을 통과할 때만 쓴다
        left_c = [co for co in dbc if co['course_id'] not in plan]
        left_g = [ck for ck in groups if ck and ck not in {v[0] for v in plan.values()}]
        if len(left_c) == 1 and len(left_g) == 1:
            res, _ = evaluate(hole_by_course[left_c[0]['course_id']], left_g[0], 0)
            if len(res) >= 0.8 * max(1, len(hole_by_course[left_c[0]['course_id']])):
                plan[left_c[0]['course_id']] = (left_g[0], 0)
        used = collections.Counter(plan.values())
        for co in dbc:
            if co['course_id'] not in plan or used[plan[co['course_id']]] > 1:  # 같은 OSM 코스에 두 DB 코스가 겹치면 포기
                st['miss_unmapped'] += len(hole_by_course[co['course_id']])
                continue
            ck, off = plan[co['course_id']]
            res, rej = evaluate(hole_by_course[co['course_id']], ck, off)
            st.update(rej)
            for x, tee, g in res:
                st['loaded'] += 1
                sql.append(f"UPDATE gc_holes SET tee_lat={tee['lat']:.6f}, tee_lon={tee['lon']:.6f}, green_lat={g[1]:.6f}, green_lon={g[2]:.6f} WHERE hole_id='{x['hole_id']}';")
        report.append({'club_id': cid, 'name': r['official_name'], 'osm_matched': int(cid in club_boxes), **st})

    head = ('-- OpenStreetMap 기반 홀 좌표 (© OpenStreetMap contributors, ODbL). scripts/build_hole_geo_sql.py가 만든 파일 - 직접 고치지 말 것.\n'
            '-- 적용: wrangler d1 execute PRICE_DB --remote --file=data/gc_hole_geo_seed.sql   (migrations/0009 먼저)\n')
    open(os.path.join(DATA, 'gc_hole_geo_seed.sql'), 'w', encoding='utf-8', newline='\n').write(head + '\n'.join(sql) + '\n')
    keys = ['club_id', 'name', 'osm_matched', 'db_holes', 'loaded', 'miss_unmapped', 'miss_ambiguous', 'miss_rejected', 'reject_par', 'reject_len', 'skip_no_ref', 'skip_no_green']
    w = csv.DictWriter(open(os.path.join(DATA, 'gc_hole_geo_report.csv'), 'w', newline='', encoding='utf-8-sig'), fieldnames=keys, extrasaction='ignore', restval=0)
    w.writeheader()
    w.writerows(report)
    tot = collections.Counter()
    for x in report:
        for k in keys[3:]:
            tot[k] += x.get(k, 0)
    full = sum(1 for x in report if x.get('db_holes') and x.get('loaded', 0) >= x['db_holes'] * 0.9)
    print(f"UPDATE {len(sql)}건 / DB 홀 {tot['db_holes']}개 ({len(sql) / tot['db_holes']:.0%}) · 90%+ 클럽 {full}개")
    print({k: tot[k] for k in keys[4:]})


if __name__ == '__main__':
    main()
