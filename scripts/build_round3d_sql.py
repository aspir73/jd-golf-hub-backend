#!/usr/bin/env python3
"""3D 라운드용 코스 데이터(c3d_course / c3d_hole / c3d_override base)를 만드는 SQL 생성기.

사용: python -I scripts/build_round3d_sql.py <캐시폴더> <출력.sql> GC0071 GC0081 ...
  - 홀 위치의 기준은 전국 코스DB에 이미 검증·적재된 티/그린 좌표(data/gc_hole_geo_seed.sql)다.
    그 좌표와 끝점이 맞는 OSM 홀 라인(golf=hole)에서 중심선 전체를, 그린 폴리곤(golf=green)에서 그린 크기를 가져온다.
  - 벙커(golf=bunker, natural=sand)·연못(golf=water_hazard, lateral_water_hazard, natural=water)은 가장 가까운 홀의
    기본 보정값(owner=base)으로 넣는다. 사용자가 3D 화면에서 고치면 그 값(owner=me)이 우선한다.
  - 고도는 Mapzen Terrain Tiles(AWS 공개 데이터, terrarium z15)에서 읽는다.
  - 9홀 코스 중 9홀 모두 좌표가 있는 코스만 넣는다(3D 라운드는 코스×9홀 단위로 계산).
    9홀 골프장(코스 1개)은 코스 하나만 넣는다(앱이 같은 코스 두 바퀴로 18홀).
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
    'GC0153': ['포천베어크릭', '베어크리크gc포천', '베어크리크cc포천', '베어크리크골프클럽포천', '포천베어크리크', '베어크리크포천', '베어크릭포천', '베어크리크골프클럽'],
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
    'GC0062': ['한성컨트리', '한성cc', '한성골프', '한성gc'],
    'GC0176': ['신라cc', '신라컨트리', '신라골프', '원더클럽신라'],
    'GC0076': ['글렌로스'],
    'GC0182': ['여주썬밸리', '썬밸리여주'],
    'GC0183': ['페럼'],
    'GC0184': ['루트52', 'route52'],
    'GC0059': ['수원cc', '수원컨트리', '수원골프', '수원gc'],
    'GC0089': ['남서울cc', '남서울컨트리', '남서울골프', '남서울gc'],
    'GC0068': ['은화삼'],
    'GC0141': ['마에스트로'],
    'GC0094': ['화성상록', '상록화성'],
    'GC0079': ['써닝포인트', '서닝포인트'],
    'GC0150': ['이글몬트'],
    'GC0477': ['동촌gc', '동촌골프', '동촌cc', '동촌컨트리'],
    'GC0459': ['레인보우힐스', '레인보우cc', '레인보우컨트리', '레인보우골프'],
    'GC0450': ['아난티중앙', '중앙아난티', '아난티골프클럽중앙'],
    'GC0126': ['레이크우드'],
    'GC0157': ['포천힐스'],
    'GC0160': ['샴발라'],
    'GC0035': ['세이지우드홍천', '홍천세이지우드', '세이지우드cc홍천', '세이지우드컨트리클럽홍천'],
    'GC0055': ['설해원cc', '설해원골프'],
    'GC0109': ['서원힐스'],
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
    # GC0183 페럼클럽: OSM 홀 1~18(파 태그 있음)에 코스명이 없다. 1~9 = 동, 10~18 = 서(파 순서·길이 일치).
    'GC0183': ((37.1895, 127.6699, 37.2215, 127.7115), {
        'GC0183-C01': [1597119492, 1597119493, 1597119494, 1597119495, 1597119496, 1597119497, 1597119498, 1597119499, 1597119500],
        'GC0183-C02': [1597119501, 1597119502, 1597119503, 1597119504, 1597119505, 1597119506, 1597119507, 1597119508, 1597119509],
    }),
    # GC0184 루트52: OSM 홀 1~18에 코스명이 없다. 1~9 = Route A, 10~18 = Route B(길이가 화이트 거리와 ±5%). 옆 신라CC 홀은 쓰지 않는다.
    'GC0184': ((37.3342, 127.6993, 37.3662, 127.7409), {
        'GC0184-C01': [1597119736, 1597119753, 1597119737, 1597119738, 1597119739, 1597119740, 1597119741, 1597119742, 1597119743],
        'GC0184-C02': [1597119744, 1597119745, 1597119746, 1597119752, 1597119747, 1597119748, 1597119749, 1597119750, 1597119751],
    }),
    # GC0059 수원CC: OSM 코스명 신코스/구코스(각 1~18). 신 1~9 = New OUT, 10~18 = New IN, 구 1~9 = Old OUT, 10~18 = Old IN.
    'GC0059': ((37.2653, 127.0995, 37.2973, 127.1411), {
        'GC0059-C01': [1597232145, 1597232146, 1597232147, 1597232148, 1597232149, 1597232150, 1597232151, 1597232152, 1597232153],
        'GC0059-C02': [1597232154, 1597232155, 1597232156, 1597232157, 1597232158, 1597232159, 1597232160, 1597232161, 1597232162],
        'GC0059-C03': [1597232163, 1597232164, 1597232165, 1597232166, 1597232167, 1597232168, 1597232169, 1597232170, 1597232171],
        'GC0059-C04': [1597232172, 1597232173, 1597232174, 1597232175, 1597232176, 1597232177, 1597232178, 1597232179, 1597232180],
    }),
    # GC0089 남서울CC: 코스DB 좌표는 2/18뿐. OSM 'Out 코스' 1~9 = OUT, 'In 코스' 10~18 = IN(파 일치). 번호 없는 중복 홀 18개는 쓰지 않는다.
    'GC0089': ((37.3658, 127.0615, 37.3978, 127.1031), {
        'GC0089-C01': [567988972, 567985699, 567984798, 464531569, 464526301, 567984793, 567995432, 567991598, 567990371],
        'GC0089-C02': [568001085, 568001388, 568001329, 568001256, 568001142, 568001117, 568001092, 568001253, 568001089],
    }),
    # GC0068 은화삼: OSM 홀 1~18에 코스명이 없다. 1~9 = 웨스트, 10~18 = 이스트. 옆 해솔리아 홀은 쓰지 않는다.
    'GC0068': ((37.1994, 127.1982, 37.2314, 127.2398), {
        'GC0068-C01': [1597146392, 1597146393, 1597146394, 1597146395, 1597146396, 1597146397, 1597146398, 1597146399, 1597146400],
        'GC0068-C02': [1597146401, 1597146402, 1597146403, 1597146404, 1597146405, 1597146406, 1597146407, 1597146408, 1597146409],
    }),
    # GC0141 마에스트로: OSM 홀 1~18에 코스명이 없다. 1~9 = Lake, 10~18 = Valley. 옆 신안·파인크리크 홀은 쓰지 않는다.
    'GC0141': ((37.0862, 127.2372, 37.1182, 127.2788), {
        'GC0141-C01': [1597147026, 1597147027, 1597147028, 1597147029, 1597147030, 1597147031, 1597147032, 1597147033, 1597147034],
        'GC0141-C02': [1597147035, 1597147036, 1597147037, 1597147038, 1597147039, 1597147040, 1597147041, 1597147042, 1597147043],
    }),
    # GC0079 써닝포인트: OSM SUN/POINT 1~9 그대로(파 일치). 옆 뉴스프링빌 홀은 쓰지 않는다.
    'GC0079': ((37.1271, 127.3994, 37.1591, 127.4410), {
        'GC0079-C01': [1510294898, 1510294899, 1510294900, 1510294901, 1510294902, 1510294903, 1510294904, 1510294905, 1510294906],
        'GC0079-C02': [1510294907, 1510294908, 1510294909, 1510294910, 1510294911, 1510294912, 1510294913, 1510294914, 1510294915],
    }),
    # GC0150 이글몬트: 코스DB 좌표 11/27. OSM 이글/몬트/히든 1~9 그대로. 옆 골프존카운티 안성H(OUT/IN)·용인CC 홀은 쓰지 않는다.
    'GC0150': ((37.0815, 127.3006, 37.1135, 127.3422), {
        'GC0150-C01': [1597206570, 1597206571, 1597206572, 1597206573, 1597206574, 1597206575, 1597206576, 1597206577, 1597206578],
        'GC0150-C02': [1597206579, 1597206580, 1597206581, 1597206582, 1597206583, 1597206584, 1597206585, 1597206586, 1597206587],
        'GC0150-C03': [1597206588, 1597206589, 1597206590, 1597206591, 1597206592, 1597206593, 1597206594, 1597206595, 1597206596],
    }),
    # GC0477 동촌GC: OSM 홀 1~18에 코스명이 없다. 1~9 = EAST, 10~18 = WEST.
    'GC0477': ((37.0408, 127.7239, 37.0728, 127.7655), {
        'GC0477-C01': [1597143559, 1597143560, 1597143561, 1597143562, 1597143563, 1597143564, 1597143565, 1597143566, 1597143567],
        'GC0477-C02': [1597143568, 1597143569, 1597143570, 1597143571, 1597143572, 1597143573, 1597143574, 1597143575, 1597143576],
    }),
    # GC0459 레인보우힐스: 코스DB 좌표 11/27. OSM 코스명이 코스DB와 엇갈린다 - 파 순서로 OSM 남 = 동(EAST)(5·4·3·4·4·3·5·4·4),
    #   OSM 동 = 서(WEST)(5·3·4·4·4·4·5·3·4), OSM 서 = 남(SOUTH)(4·3·4·4·5·3·4·4·5). 이름대로 하면 파가 맞지 않는다.
    'GC0459': ((37.0081, 127.6288, 37.0401, 127.6704), {
        'GC0459-C01': [1597154692, 1597154693, 1597154694, 1597154695, 1597154696, 1597154697, 1597154698, 1597154699, 1597154700],
        'GC0459-C02': [1597154683, 1597154684, 1597154685, 1597154686, 1597154687, 1597154688, 1597154689, 1597154690, 1597154691],
        'GC0459-C03': [1597154701, 1597154702, 1597154703, 1597154704, 1597154705, 1597154706, 1597154707, 1597154708, 1597154709],
    }),
    # GC0450 아난티 중앙: OSM 마운틴/레이크/스카이 1~9(파 태그 있음) = Mountain/Lake/Sky. 그린 폴리곤이 거의 없어 그린 크기는 기본값.
    'GC0450': ((36.9246, 127.3165, 36.9566, 127.3581), {
        'GC0450-C01': [1509544884, 1509544885, 1509544886, 1509544887, 1509544888, 1509544889, 1509544890, 1509544891, 1509544892],
        'GC0450-C02': [1509544893, 1509544894, 1509544895, 1509544896, 1509544897, 1509544898, 1509544899, 1509544900, 1509544901],
        'GC0450-C03': [1509544902, 1509544903, 1509544904, 1509544905, 1509544906, 1509544907, 1509544908, 1509544909, 1509544910],
    }),
    # GC0094 화성상록: 코스DB 좌표가 서코스 5·7번만 없다. OSM '서코스' 번호가 두 벌(옆 골프장 것 섞임)인데 코스DB 좌표와 끝점이
    #   0~2m로 맞는 쪽(1597175101~109, 앞뒤 홀 이동 50~170m)으로 서코스 9홀 전체를 잡는다. 동·남은 코스DB 좌표 그대로.
    'GC0094': ((37.1774, 127.1103, 37.2094, 127.1519), {
        'GC0094-C03': list(range(1597175101, 1597175110)),
    }),
    # GC0035 세이지우드 홍천: 코스DB 좌표는 Dream만. OSM 드림/비전/챌린지 코스 1~9 그대로(파·길이 일치).
    'GC0035': ((37.8692, 128.0943, 37.9012, 128.1359), {
        'GC0035-C01': [1597170268, 1597170269, 1597170270, 1597170271, 1597170272, 1597170273, 1597170274, 1597170275, 1597170276],
        'GC0035-C02': [1597170277, 1597170278, 1597170279, 1597170280, 1597170281, 1597170282, 1597170283, 1597170284, 1597170285],
        'GC0035-C03': [1597170286, 1597170287, 1597170288, 1597170289, 1597170290, 1597170291, 1597170292, 1597170293, 1597170294],
    }),
    # GC0109 서원힐스: 코스DB 좌표 동 9·서 8·남 0. OSM East 1~9 = 동, South 10~18 = 남, West 1~9 = 서(파 태그 일치).
    #   번호만 있는 OSM 홀 18개(서원밸리)와 바른·미쁨·혼솔(옆 골프장)은 쓰지 않는다.
    'GC0109': ((37.8018, 126.8742, 37.8338, 126.9158), {
        'GC0109-C01': [1597240729, 1597240730, 1597240731, 1597240732, 1597240733, 1597240734, 1597240735, 1597240736, 1597240737],
        'GC0109-C02': [1575596785, 1575596786, 1575596787, 1575596788, 1575596789, 1575596790, 1575596791, 1575596792, 1575596793],
        'GC0109-C03': [1597354730, 1597354731, 1597354732, 1597354733, 1597354734, 1597354735, 1597354736, 1597354737, 1597354738],
    }),
    # GC0055 설해원: 코스DB 좌표는 Pine만. OSM 샐몬 1~8·씨뷰 2~8은 번호가 있고, 번호 없는 홀 3개는 앞뒤 홀 이동 거리로
    #   샐몬 9(376m, 8번 그린→티 63m)·씨뷰 1(295m, 그린→2번 티 96m)·씨뷰 9(439m)로 넣는다. 파인은 코스DB 좌표 그대로.
    #   더 레전드(GC0056)는 OSM 1~9 순서(이동 합 839m)와 코스DB OUT 카드 순서(맞추면 이동 1.5km 이상)가 달라 넣지 않는다.
    'GC0055': ((38.0325, 128.6469, 38.0645, 128.6885), {
        'GC0055-C02': [1597223950, 1597223951, 1597223952, 1597223953, 1597223954, 1597223955, 1597223956, 1597223957, 484095863],
        'GC0055-C03': [484095862, 1597223958, 1597223959, 1597223960, 1597223961, 1597223962, 1597223963, 1597223964, 484095861],
    }),
    # GC0153 베어크리크 포천: 코스DB 좌표는 크리크만. OSM 베어코스 1~9 = 베어 OUT, 10~18 = 베어 IN(파 일치). 베어는 홀마다
    #   그린이 두 개(좌/우)인데 OSM 홀 라인은 하나이고, 앱 코스명도 괄호를 빼면 둘 다 '베어 OUT/IN'이라 좌그린 코스(C01·C02)만 넣는다.
    'GC0153': ((37.8995, 127.2708, 37.9315, 127.3124), {
        'GC0153-C01': [1597160580, 1597160581, 1597160582, 1597160583, 1597160584, 1597160585, 1597160586, 1597160587, 1597160588],
        'GC0153-C02': [1597160589, 1597160590, 1597160591, 1597160592, 1597160593, 1597160594, 1597160595, 1597160596, 1597160597],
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
    if len(subs) < 2 and not (len(subs) == 1 and len(courses[cid]) == 1):  # 9홀 골프장(코스 1개)은 앱이 같은 코스 두 바퀴로 18홀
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
