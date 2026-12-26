#!/usr/bin/env python3
"""3D 라운드용 코스 데이터(c3d_course / c3d_hole / c3d_override base)를 만드는 SQL 생성기.

사용: python -I scripts/build_round3d_sql.py <캐시폴더> <출력.sql> GC0071 GC0081 ...
  - 홀 위치의 기준은 전국 코스DB에 이미 검증·적재된 티/그린 좌표(data/gc_hole_geo_seed.sql)다.
    그 좌표와 끝점이 맞는 OSM 홀 라인(golf=hole)에서 중심선 전체를, 그린 폴리곤(golf=green)에서 그린 크기를 가져온다.
  - 벙커(golf=bunker, natural=sand)·연못(golf=water_hazard, lateral_water_hazard, natural=water)은 가장 가까운 홀의
    기본 보정값(owner=base)으로 넣는다. 사용자가 3D 화면에서 고치면 그 값(owner=me)이 우선한다.
  - 고도는 Mapzen Terrain Tiles(AWS 공개 데이터, terrarium z15)에서 읽는다.
  - 9홀 코스 중 9홀 모두 좌표가 있는 코스만 넣는다(3D 라운드는 코스×9홀 단위로 계산).
  - OSM 홀 라인이 화이트 거리보다 12% 넘게 길면(백티 시작) 기본 티(owner=base)를 화이트 거리 지점으로 둔다.
캐시폴더에 Overpass 응답·고도 타일을 저장하므로 다시 실행하면 같은 결과가 나온다.
데이터 출처: © OpenStreetMap contributors (ODbL), Mapzen Terrain Tiles.
"""
import csv, io, json, math, os, re, sys, time, urllib.parse, urllib.request, collections
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, 'data')
UA = {'User-Agent': 'jd-golf-hub-round3d-build'}

# 라운드 시작 화면의 골프장 이름이 이 별칭(공백·괄호 제거, 소문자)으로 "시작"하면 3D 코스로 연결된다.
# 다른 골프장 이름의 앞부분이 되는 짧은 별칭(예: '베어크리크' → 춘천 베어크리크)은 넣지 않는다.
CLUBS = {
    'GC0071': ['코리아컨트리클럽', '코리아cc', '코리아골프', '코리아gc'],
    'GC0081': ['세현cc', '세현컨트리', '세현골프', '세현'],
    'GC0153': ['포천베어크릭', '포천베어크리크', '베어크리크포천', '베어크릭포천', '베어크리크골프클럽'],
    'GC0135': ['마이다스이천', '마이다스레이크이천', '마이다스레이크', '이천마이다스'],
    'GC0070': ['블루원용인', '용인블루원'],
    'GC0011': ['라비에벨'],
    'GC0065': ['레이크사이드'],
    'GC0180': ['더시에나벨루토', '시에나벨루토', '세라지오'],
    'GC0145': ['윈체스트', '윈체스터'],
    'GC0014': ['월송리', '오크크릭'],
    'GC0128': ['에이치원', 'h1클럽', 'h1club', 'h1골프', '덕평힐뷰'],
    'GC0061': ['태광'],
    'GC0174': ['렉스필드'],
    'GC0190': ['가평베네스트', '베네스트가평'],
    'GC0464': ['대영베이스', '대명베이스'],
    'GC0472': ['대영힐스'],
    'GC0484': ['킹스데일'],
}

# 코스DB에 홀 좌표가 없지만 OSM 홀 라인을 직접 대응시킨 골프장. {club_id: (bbox(남,서,북,동), {course_id: [OSM way id × 9(1~9번)]})}
# GC0180 더 시에나 벨루토: OSM 홀 태그(ref·par)가 선과 어긋나 자동 연결이 안 됐다. 그린→다음 티 이동 거리와
#   파·티별 거리로 모든 배정을 따져 보면 OSM 10~18번 선 = 벨라 1~9번, OSM 1~9번 선 = 루체 1~9번일 때만 18홀이 다 맞는다
#   (이동 거리 합 1.8km, 다음 후보 2.0km. 두 코스 모두 클럽하우스 옆에서 시작·끝).
MANUAL = {
    'GC0180': ((37.314, 127.6365, 37.344, 127.6755), {
        'GC0180-C01': [1582879047, 1582879048, 1582879049, 1582879050, 1582879051, 1582879052, 1582879053, 1582879054, 1582879055],
        'GC0180-C02': [1582879038, 1582879039, 1582879040, 1582879041, 1582879042, 1582879043, 1582879044, 1582879045, 1582879046],
    }),
    # GC0145 윈체스트: OSM 번호는 맞는데(1~9 = Romantic, 10~18 = Classic) 홀에 코스 이름 태그가 없어 자동 규칙이 포기했다.
    #   같은 방법으로 따져도 번호 그대로가 1등(이동 거리 합 1.57km, 13·15번을 바꾼 다음 후보 1.71km).
    'GC0145': ((36.9446, 127.2624, 36.9746, 127.3014), {
        'GC0145-C01': list(range(1597210869, 1597210878)),
        'GC0145-C02': list(range(1597210878, 1597210887)),
    }),
    # GC0014 월송리CC(구 오크크릭): OSM 이름이 달라(오크밸리 단지 안, 'IN코스') 자동 연결이 안 됐다. 클럽하우스 옆에서 시작하는
    #   홀 라인 18개(1~9 = OUT, 10~18 = IN, 번호 그대로). IN은 길이 순서가 파 순서(4·5·3·5·4·4·4·3·4)와 그대로 맞고
    #   홀 사이 이동은 모두 260m 이내. OSM 선이 백티 기준이라 짧은 파3(IN 3번 189m vs 화이트 125m)는 기본 티를 당긴다.
    'GC0014': ((37.396, 127.799, 37.432, 127.846), {
        'GC0014-C01': list(range(1597240435, 1597240444)),
        'GC0014-C02': list(range(1597240444, 1597240453)),
    }),
    # GC0128 H1클럽(에이치원, 구 덕평힐뷰): OSM 홀 18개(파 태그 있음)에 코스 이름 태그가 없다. 파 순서로 보면 OSM 10~18번 = Lake
    #   (4·5·4·4·3·4·5·3·4), 1~9번 = Mountain(4·4·4·4·3·5·4·3·5). 배정을 전부 따져도 1등(이동 합 1.46km, 다음 후보 1.85km).
    #   바로 옆 비에이비스타CC 홀(코스 이름 태그 있음)은 쓰지 않는다.
    'GC0128': ((37.1733, 127.3832, 37.2033, 127.4220), {
        'GC0128-C01': list(range(1597181430, 1597181439)),
        'GC0128-C02': list(range(1597181421, 1597181430)),
    }),
    # GC0061 태광CC: OSM 홀 36개에 '동코스 1'처럼 코스·번호·파가 다 있고 코스DB 파 순서·거리와 맞지만, 그린 폴리곤이 없어
    #   자동 규칙(그린 60m 안)이 전부 뺐다. 선 방향(티→그린)은 네 코스 모두 '앞 홀 끝 → 다음 홀 시작'이 40~136m로 확인.
    #   그린 크기는 기본값.
    'GC0061': ((37.2626, 127.0683, 37.2946, 127.1099), {
        'GC0061-C01': [1509764048, 1509764050, 1509764051, 1509764052, 1509764053, 1509764054, 1509764055, 1509764056, 1509764049],
        'GC0061-C02': list(range(1509764021, 1509764030)),
        'GC0061-C03': list(range(1509764039, 1509764048)),
        'GC0061-C04': list(range(1509764030, 1509764039)),
    }),
    # GC0190 가평베네스트: OSM 홀 27개에 한글 코스명(메이플·파인·버치)과 번호가 있는데 코스DB는 영문(MAPLE·PINE·BIRCH)이라
    #   자동 규칙이 PINE만 연결했다. 이름 그대로 대응(길이도 코스DB 티 거리와 맞음).
    'GC0190': ((37.7835, 127.2758, 37.8195, 127.3226), {
        'GC0190-C01': list(range(1597153196, 1597153205)),
        'GC0190-C02': list(range(1597153205, 1597153214)),
        'GC0190-C03': list(range(1597153214, 1597153223)),
    }),
    # GC0464 대영베이스: OSM 코스명이 'Out'/'In'인데 코스DB는 'OUT(1~9번)'/'IN(10~18번)'이라 자동 규칙이 놓쳤다. 이름·번호 그대로,
    #   길이도 화이트 거리와 맞음. 바로 옆 대영힐스(력·청·미) 홀은 쓰지 않는다.
    'GC0464': ((36.9329, 127.8209, 36.9609, 127.8573), {
        'GC0464-C01': list(range(1597217119, 1597217128)),
        'GC0464-C02': list(range(1597217128, 1597217137)),
    }),
    # GC0484 킹스데일: OSM 홀 1~18(파 태그 있음)에 코스명이 없다. 파 순서가 1~9 = Lake(4·4·3·4·4·5·4·3·5),
    #   10~18 = Hill(4·5·4·3·4·3·4·4·5)과 같고 길이도 화이트 거리와 맞음. 15번만 way id가 따로 떨어져 있다.
    'GC0484': ((37.0025, 127.7967, 37.0325, 127.8357), {
        'GC0484-C01': list(range(1597144517, 1597144526)),
        'GC0484-C02': [1597144526, 1597144527, 1597144528, 1597144529, 1597144530, 1597144617, 1597144531, 1597144532, 1597144533],
    }),
}


def manual_geo(cid, cache, courses, holes, geo):
    """MANUAL 대응표의 OSM 홀 라인에서 티(그린 반대쪽 끝)·그린(그린 폴리곤 쪽 끝) 좌표를 geo에 채운다."""
    bb, ways = MANUAL[cid]
    els = overpass(cache, cid, bb)
    by_id = {e['id']: e for e in els if e['type'] == 'way'}
    gcs = []
    for e in els:
        if e.get('tags', {}).get('golf') == 'green':
            g = e.get('geometry') or []
            if g:
                gcs.append((sum(p['lat'] for p in g) / len(g), sum(p['lon'] for p in g) / len(g)))
    gd = lambda p: min(hav(p['lat'], p['lon'], a, b) for a, b in gcs)
    for co_id, ids in ways.items():
        for h in sorted(holes[co_id], key=lambda x: int(x['hole_no'])):
            g = by_id[ids[int(h['hole_no']) - 1]]['geometry']
            # 그린 폴리곤이 있으면 그린 쪽 끝을, 없으면 OSM 관례(선 방향 = 티→그린)를 따른다
            tee, gr = (g[0], g[-1]) if not gcs or gd(g[-1]) <= gd(g[0]) else (g[-1], g[0])
            geo[h['hole_id']] = (tee['lat'], tee['lon'], gr['lat'], gr['lon'])


def hav(a, b, c, d):
    r = math.pi / 180
    x = math.sin((c - a) * r / 2) ** 2 + math.cos(a * r) * math.cos(c * r) * math.sin((d - b) * r / 2) ** 2
    return 12742000 * math.asin(math.sqrt(x))


def rd(name):
    return list(csv.DictReader(open(os.path.join(DATA, name), encoding='utf-8-sig')))


def clean_sub(raw, seq):  # src/courseHoleDb.js cleanSubCourseName과 같은 규칙
    s = (raw or '').strip()
    name = re.sub(r'\s+', ' ', re.sub(r'\([^)]*\)', '', s)).strip()
    return name or f'코스{seq}'


def fetch(url, data=None, timeout=200):
    for i in range(4):
        try:
            req = urllib.request.Request(url, data, UA)
            return urllib.request.urlopen(req, timeout=timeout).read()
        except Exception as e:  # Overpass 혼잡(429/504) - 잠깐 쉬고 다시
            print('  retry', i + 1, e)
            time.sleep(15 * (i + 1))
    raise RuntimeError('fetch failed: ' + url)


def overpass(cache, cid, bb):
    p = os.path.join(cache, f'osm_{cid}.json')
    if not os.path.exists(p):
        s, w, n, e = bb
        b = f'({s:.5f},{w:.5f},{n:.5f},{e:.5f})'
        q = (f'[out:json][timeout:120];(way["golf"="hole"]{b};way["golf"="green"]{b};way["golf"="bunker"]{b};way["natural"="sand"]{b};'
             f'way["golf"="water_hazard"]{b};way["golf"="lateral_water_hazard"]{b};way["natural"="water"]{b};relation["natural"="water"]{b};);out geom tags;')
        raw = fetch('https://overpass-api.de/api/interpreter', urllib.parse.urlencode({'data': q}).encode())
        open(p, 'wb').write(raw)
        time.sleep(5)
    return json.load(open(p, encoding='utf-8'))['elements']


class Elev:
    Z = 15

    def __init__(self, cache):
        self.cache, self.tiles = cache, {}

    def tile(self, x, y):
        k = (x, y)
        if k not in self.tiles:
            p = os.path.join(self.cache, f'terr_{self.Z}_{x}_{y}.png')
            if not os.path.exists(p):
                open(p, 'wb').write(fetch(f'https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{self.Z}/{x}/{y}.png'))
            self.tiles[k] = Image.open(p).convert('RGB').load()
        return self.tiles[k]

    def px(self, X, Y):
        x, y = int(X) // 256, int(Y) // 256
        r, g, b = self.tile(x, y)[int(X) % 256, int(Y) % 256]
        return r * 256 + g + b / 256 - 32768

    def at(self, lon, lat):
        n = 2 ** self.Z * 256
        X = (lon + 180) / 360 * n - 0.5
        lr = math.radians(lat)
        Y = (1 - math.log(math.tan(lr) + 1 / math.cos(lr)) / math.pi) / 2 * n - 0.5
        x0, y0 = math.floor(X), math.floor(Y)
        fx, fy = X - x0, Y - y0
        v = lambda i, j: self.px(x0 + i, y0 + j)
        return (v(0, 0) * (1 - fx) + v(1, 0) * fx) * (1 - fy) + (v(0, 1) * (1 - fx) + v(1, 1) * fx) * fy


def poly_of(el):
    """way → [(lat, lon)], relation(natural=water) → outer 링들"""
    if el['type'] == 'way':
        g = el.get('geometry') or []
        return [[(p['lat'], p['lon']) for p in g]] if len(g) >= 4 else []
    out = []
    for m in el.get('members', []):
        g = m.get('geometry') or []
        if m.get('role') == 'outer' and len(g) >= 4:
            out.append([(p['lat'], p['lon']) for p in g])
    return out


def local(lat0, lon0):
    kx, ky = 111320 * math.cos(math.radians(lat0)), 111000
    return (lambda lat, lon: ((lon - lon0) * kx, (lat - lat0) * ky)), (lambda x, y: (lat0 + y / ky, lon0 + x / kx))


def area_centroid(pts):
    a = cx = cy = 0
    for i in range(len(pts) - 1):
        x0, y0 = pts[i]
        x1, y1 = pts[i + 1]
        c = x0 * y1 - x1 * y0
        a += c
        cx += (x0 + x1) * c
        cy += (y0 + y1) * c
    if abs(a) < 1e-6:
        return 0, sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)
    return abs(a) / 2, cx / (3 * a), cy / (3 * a)


def inside(pts, x, y):
    c = False
    for i in range(len(pts) - 1):
        (x0, y0), (x1, y1) = pts[i], pts[i + 1]
        if (y0 > y) != (y1 > y) and x < (x1 - x0) * (y - y0) / (y1 - y0) + x0:
            c = not c
    return c


def seg_dist(p, a, b):
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    L = dx * dx + dy * dy
    t = 0 if L == 0 else max(0, min(1, ((p[0] - ax) * dx + (p[1] - ay) * dy) / L))
    return math.hypot(p[0] - ax - t * dx, p[1] - ay - t * dy)


def densify(pts, step=35):
    out = [pts[0]]
    for i in range(1, len(pts)):
        (x0, y0), (x1, y1) = pts[i - 1], pts[i]
        n = max(1, round(math.hypot(x1 - x0, y1 - y0) / step))
        out += [(x0 + (x1 - x0) * k / n, y0 + (y1 - y0) * k / n) for k in range(1, n + 1)]
    return out


def sq(s):
    return "'" + str(s).replace("'", "''") + "'"


def build_club(cid, aliases, cache, elev, clubs, courses, holes, geo):
    club = clubs[cid]
    subs = []
    for co in sorted(courses[cid], key=lambda c: int(c['course_seq'])):
        hs = sorted(holes[co['course_id']], key=lambda h: int(h['hole_no']))
        if len(hs) != 9 or not all(h['hole_id'] in geo for h in hs):
            print(f'  skip {co["course_name"]}: 좌표 {sum(h["hole_id"] in geo for h in hs)}/{len(hs)}')
            continue
        subs.append((clean_sub(co['course_name'], co['course_seq']), hs))
    if len(subs) < 2:
        print('  skip club: 18홀이 안 됨')
        return None
    pts = [g for _, hs in subs for h in hs for g in (geo[h['hole_id']][:2], geo[h['hole_id']][2:])]
    lat0 = sum(p[0] for p in pts) / len(pts)
    lon0 = sum(p[1] for p in pts) / len(pts)
    pad = 0.004
    els = overpass(cache, cid, (min(p[0] for p in pts) - pad, min(p[1] for p in pts) - pad, max(p[0] for p in pts) + pad, max(p[1] for p in pts) + pad))
    toM, toLL = local(lat0, lon0)

    hole_ways = [e for e in els if e['type'] == 'way' and e.get('tags', {}).get('golf') == 'hole' and len(e.get('geometry') or []) >= 2]
    greens = []
    for e in els:
        if e.get('tags', {}).get('golf') == 'green':
            for ring in poly_of(e):
                m = [toM(*p) for p in ring]
                a, cx, cy = area_centroid(m)
                greens.append((m, a, cx, cy))
    hz = []  # (kind, ring(m))
    for e in els:
        t = e.get('tags', {})
        k = 'sand' if t.get('golf') == 'bunker' or t.get('natural') == 'sand' else 'water' if t.get('golf') in ('water_hazard', 'lateral_water_hazard') or t.get('natural') == 'water' else None
        if k:
            hz += [(k, [toM(*p) for p in ring]) for ring in poly_of(e)]

    out_holes, stats = [], collections.Counter()
    for si, (sname, hs) in enumerate(subs):
        for h in hs:
            tl, to, gl, go = geo[h['hole_id']]
            T, G = toM(tl, to), toM(gl, go)
            best = None
            for w in hole_ways:
                line = [toM(p['lat'], p['lon']) for p in w['geometry']]
                for ln in (line, line[::-1]):
                    d = math.hypot(ln[0][0] - T[0], ln[0][1] - T[1]) + math.hypot(ln[-1][0] - G[0], ln[-1][1] - G[1]) * 0.3
                    if math.hypot(ln[0][0] - T[0], ln[0][1] - T[1]) < 8 and (best is None or d < best[0]):
                        best = (d, ln)
            if best:
                line = best[1]
                stats['osm_line'] += 1
            else:  # OSM 라인을 못 찾으면 티→그린 직선(코스DB 좌표)
                line = [T, G]
                stats['straight'] += 1
            # 그린: 코스DB 그린 좌표(폴리곤 중심) 근처 폴리곤
            gp = None
            for m, a, cx, cy in greens:
                if inside(m, *G) or math.hypot(cx - G[0], cy - G[1]) < 12:
                    if gp is None or math.hypot(cx - G[0], cy - G[1]) < math.hypot(gp[2] - G[0], gp[3] - G[1]):
                        gp = (m, a, cx, cy)
            if gp and 120 < gp[1] < 2500:
                m, a, cx, cy = gp
                hx = (max(p[0] for p in m) - min(p[0] for p in m)) / 2
                hy = (max(p[1] for p in m) - min(p[1] for p in m)) / 2
                s = math.sqrt(a / (math.pi * hx * hy)) if hx and hy else 1
                gc, ga, gb = (cx, cy), max(7, min(30, hx * s)), max(7, min(30, hy * s))
                stats['green_poly'] += 1
            else:
                gc, ga, gb = G, 14, 12
                stats['green_default'] += 1
            # 중심선 끝을 그린 중심에 맞추고 35m 간격으로 고도 샘플
            if math.hypot(line[-1][0] - gc[0], line[-1][1] - gc[1]) > 3:
                line = line[:-1] + [gc] if math.hypot(line[-1][0] - gc[0], line[-1][1] - gc[1]) < 40 else line + [gc]
            dense = densify(line)
            ll = []
            for x, y in dense:
                la, lo = toLL(x, y)
                ll.append([round(lo, 6), round(la, 6), round(elev.at(lo, la))])
            gla, glo = toLL(*gc)
            card = h.get('white_tee_m') or h.get('base_tee_length_m')
            # OSM 홀 라인은 대개 백티에서 시작한다. 화이트 거리보다 12% 넘게 길면 기본 티를 화이트 거리 지점으로 당긴다
            tee = None
            seg = [math.hypot(dense[i + 1][0] - dense[i][0], dense[i + 1][1] - dense[i][1]) for i in range(len(dense) - 1)]
            if card and sum(seg) > float(card) * 1.12:
                cut, i = sum(seg) - float(card), 0
                while i < len(seg) - 1 and cut > seg[i]:
                    cut -= seg[i]
                    i += 1
                u = cut / seg[i] if seg[i] else 0
                tla, tlo = toLL(dense[i][0] + (dense[i + 1][0] - dense[i][0]) * u, dense[i][1] + (dense[i + 1][1] - dense[i][1]) * u)
                tee = [round(tlo, 6), round(tla, 6)]
                stats['tee_moved'] += 1
            out_holes.append({
                'idx': si * 9 + int(h['hole_no']) - 1, 'sub': sname, 'no': int(h['hole_no']), 'par': int(h['par'] or 4),
                'card': int(float(card)) if card else None, 'line': ll, 'green': [round(glo, 6), round(gla, 6), round(ga, 1), round(gb, 1)],
                'lineM': dense, 'hz': [], 'tee': tee,
            })

    # 벙커·연못 → 가장 가까운 홀(중심선 거리)의 기본 보정값. 큰 연못은 원 여러 개로 덮는다.
    def nearest(p, lim):
        best = None
        for H in out_holes:
            L = H['lineM']
            d = min(seg_dist(p, L[i], L[i + 1]) for i in range(len(L) - 1))
            if d <= lim and (best is None or d < best[0]):
                best = (d, H)
        return best

    def frame(H):
        (x0, y0), (x1, y1) = H['lineM'][0], H['lineM'][-1]
        th = math.atan2(x1 - x0, y1 - y0)
        return (math.cos(th), -math.sin(th)), (math.sin(th), math.cos(th))  # 가로(across), 세로(along)

    def add(H, k, cx, cy, a, b, dist):
        la, lo = toLL(cx, cy)
        H['hz'].append((dist, {'k': k, 'lon': round(lo, 6), 'lat': round(la, 6), 'a': round(a, 1), 'b': round(b, 1)}))

    for k, ring in hz:
        a, cx, cy = area_centroid(ring)
        if a < 15:
            continue
        r_eq = math.sqrt(a / math.pi)
        if k == 'sand' and r_eq > 45:  # 골프장 밖 모래밭 등
            continue
        if k == 'sand' or r_eq <= 22:
            nb = nearest((cx, cy), 70 if k == 'sand' else 90)
            if not nb:
                continue
            H = nb[1]
            ac, al = frame(H)
            pa = [(p[0] - cx) * ac[0] + (p[1] - cy) * ac[1] for p in ring]
            pb = [(p[0] - cx) * al[0] + (p[1] - cy) * al[1] for p in ring]
            ha, hb = (max(pa) - min(pa)) / 2, (max(pb) - min(pb)) / 2
            s = math.sqrt(a / (math.pi * ha * hb)) if ha and hb else 1
            add(H, k, cx, cy, max(2.5, min(40, ha * s)), max(2.5, min(50, hb * s)), nb[0])
            stats[k] += 1
        else:
            xs, ys = [p[0] for p in ring], [p[1] for p in ring]
            step = 22
            gx = min(xs) + step / 2
            while gx < max(xs):
                gy = min(ys) + step / 2
                while gy < max(ys):
                    if inside(ring, gx, gy):
                        nb = nearest((gx, gy), 90)
                        if nb:
                            add(nb[1], 'water', gx, gy, 14, 14, nb[0])
                            stats['water_cell'] += 1
                    gy += step
                gx += step
    for H in out_holes:
        H['hz'] = [z for _, z in sorted(H['hz'], key=lambda t: t[0])[:40]]
        for i, z in enumerate(H['hz']):
            z['s'] = i * 7
    print(f'  {cid} {club["official_name"]}: 코스 {[s for s, _ in subs]} 홀 {len(out_holes)} {dict(stats)}')
    return {'id': cid.lower(), 'cid': cid, 'name': clean_sub(club['official_name'], 0), 'aliases': aliases,
            'subs': [s for s, _ in subs], 'lat0': round(lat0, 5), 'holes': out_holes}


def main():
    cache, outp, ids = sys.argv[1], sys.argv[2], sys.argv[3:] or list(CLUBS)
    os.makedirs(cache, exist_ok=True)
    clubs = {r['club_id']: r for r in rd('golf_clubs.csv')}
    courses, holes = collections.defaultdict(list), collections.defaultdict(list)
    for c in rd('courses.csv'):
        courses[c['club_id']].append(c)
    for h in rd('holes.csv'):
        holes[h['course_id']].append(h)
    geo = {}
    for m in re.finditer(r"tee_lat=([\d.]+), tee_lon=([\d.]+), green_lat=([\d.]+), green_lon=([\d.]+) WHERE hole_id='([^']+)'",
                         open(os.path.join(DATA, 'gc_hole_geo_seed.sql'), encoding='utf-8').read()):
        geo[m.group(5)] = tuple(float(m.group(i)) for i in range(1, 5))
    elev = Elev(cache)
    now = '2026-12-27T00:00:00Z'
    base_at = '2026-01-01T00:00:00Z'  # 사용자가 고친 값(owner=me)이 항상 더 최신이 되도록 과거 시각
    sql = ['-- 즐겨찾기 골프장 3D 라운드 데이터 - scripts/build_round3d_sql.py가 만든 파일(직접 고치지 말 것).',
           '-- 홀 중심선·그린·벙커·연못 © OpenStreetMap contributors (ODbL), 고도 Mapzen Terrain Tiles, 파·거리 전국 코스DB.',
           '-- line_json: 티→그린 중심선 [[경도, 위도, 해발 m], ...]  green_json: [중심 경도, 위도, 동서 반지름 m, 남북 반지름 m]',
           '-- 기본 벙커·연못은 c3d_override(owner=base). 여러 번 실행해도 같은 결과.']
    for cid in ids:
        print(cid)
        if cid in MANUAL:
            manual_geo(cid, cache, courses, holes, geo)
        c = build_club(cid, CLUBS.get(cid, []), cache, elev, clubs, courses, holes, geo)
        if not c:
            continue
        sql.append(f"INSERT OR REPLACE INTO c3d_course (id, name, club_id, aliases, sub_courses, version, source, license, lat0, updated_at) VALUES "
                   f"({sq(c['id'])}, {sq(c['name'])}, {sq(cid)}, {sq(json.dumps(c['aliases'], ensure_ascii=False))}, {sq(json.dumps(c['subs'], ensure_ascii=False))}, 1, "
                   f"{sq('OpenStreetMap, Mapzen Terrain Tiles, 전국 코스DB')}, 'ODbL', {c['lat0']}, {sq(now)});")
        sql.append(f"DELETE FROM c3d_hole WHERE course_id = {sq(c['id'])};")
        for H in c['holes']:
            sql.append(f"INSERT INTO c3d_hole (course_id, idx, sub_course, hole_no, par, card_m, line_json, green_json, ob_tee_m) VALUES "
                       f"({sq(c['id'])}, {H['idx']}, {sq(H['sub'])}, {H['no']}, {H['par']}, {H['card'] if H['card'] else 'NULL'}, "
                       f"{sq(json.dumps(H['line'], separators=(',', ':')))}, {sq(json.dumps(H['green'], separators=(',', ':')))}, NULL);")
        sql.append(f"DELETE FROM c3d_override WHERE course_id = {sq(c['id'])} AND owner = 'base';")
        for H in c['holes']:
            if H['hz'] or H['tee']:
                sql.append(f"INSERT INTO c3d_override (course_id, idx, owner, tee_json, hazards_json, updated_at) VALUES "
                           f"({sq(c['id'])}, {H['idx']}, 'base', {sq(json.dumps(H['tee']))}, {sq(json.dumps(H['hz'], separators=(',', ':')))}, {sq(base_at)});")
    open(outp, 'w', encoding='utf-8', newline='\n').write('\n'.join(sql) + '\n')
    print('wrote', outp, len(sql), 'lines')


if __name__ == '__main__':
    main()
