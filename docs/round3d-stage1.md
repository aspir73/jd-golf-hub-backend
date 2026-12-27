# 3D 라운드 1단계: 저장 구조 대응표

요구사항 문서 "JD Golf 3D 라운드 개발 요구사항"의 제안 구조를 기존 저장 코드에 맞춘 결과다. 1단계 구현은 이 표대로 되어 있다.

## 결정한 것

| 결정할 것 | 적용 |
|---|---|
| 라운드 저장 위치 | 3D 라운드와 샷은 D1(`r3d_*`)에 둔다. 실제 라운드는 같은 id의 기존 스코어 기록(KV `scores`)에 홀 결과만 반영한다. 기존 기록 탭, 입력 화면, 리포트(D1 `rounds`/`holes`)가 코드 변경 없이 동작하고, 3D에서 넣은 홀은 "결과만" 수준으로 보인다. |
| 운영 주소 | 같은 주소에 새 페이지를 둔다: `https://golf.lifedeck.dev/round3d` (`/round3d.html`은 Cloudflare가 `/round3d`로 넘긴다) |
| 연습 기록 | 연습 라운드(`kind=practice`)는 D1에만 남는다. 기존 기록과 통계에 들어가지 않는다. 기록 탭에 따로 모아 보여주는 화면은 아직 없다(`GET /api/round3d?kind=practice`만 있음). |

## 제안 구조와 실제 저장 위치

| 제안 테이블 | 실제 | 비고 |
|---|---|---|
| course | D1 `c3d_course` | 양평TPC 1건(`yptpc`), 코스DB `GC0164`와 연결 |
| hole | D1 `c3d_hole` | 27건. 중심선·그린은 위경도, 파·전장은 코스DB와 같은 값임을 확인 |
| tee, hazard | D1 `c3d_override` | 홀별로 티 `[lon,lat]`과 벙커·연못 목록을 한 행에. `owner`가 `base`(관리자 가져오기) 또는 `me`(사용자). 로그인 전이라 사용자는 1명 |
| round | D1 `r3d_round` + KV `scores` | id는 기기에서 만든 UUID. 실제 라운드는 스코어 기록 id와 같고, 스코어 기록에 `r3d: {courseId, out, in}`이 붙는다 |
| round_hole | D1 `r3d_hole` + KV `scores[].holes[]` | KV에는 score, putts, shots(그린까지 타수), penalty, fairwayHit, greenHit, teeShot, missDir만 |
| shot | D1 `r3d_shot` | 낙구 위치·상태, 다음 샷 위치·상태(벌타 처리), 벌타, 거리, 입력 방식(mark·gps·sim), GPS 오차 |
| user_club | KV `settings.clubBag` | 새 테이블 없이 기존 프로 모드의 클럽 거리(DR, W3, U3, I4~I9, P, W52, W56, W58)를 같이 쓴다 |

## API

요구사항 문서의 경로는 기존 `/api/courses`(즐겨찾기 골프장)와 겹쳐서 이름을 바꿨다.

| 문서 | 실제 |
|---|---|
| `GET /api/courses/:id/3d` | `GET /api/course3d/:id` (목록: `GET /api/course3d`) |
| `PUT /api/courses/:id/overrides` | `PUT /api/course3d/:id/overrides` (수정 시각이 최신인 값만 남김) |
| 관리자 가져오기 | `POST /api/course3d/:id/import` (`X-Ingest-Secret` 필요, 시제품 "지정한 좌표 복사" JSON) |
| `POST /api/rounds` | `POST /api/round3d` |
| `PUT /api/rounds/:id/holes/:no` | `PUT /api/round3d/:id/holes/:seq` (여러 번 보내도 같은 결과, 이전 시각 요청은 무시) |
| `GET /api/rounds/:id` | `GET /api/round3d/:id` (실제 라운드는 기존 스코어 기록도 같이 줌) |
| (추가) | `POST /api/round3d/:id/finish`: 실제 라운드는 기존 기록도 완료로 |

## 기기 저장

| 키(localStorage) | 내용 |
|---|---|
| `jd3d-round-<id>` | 라운드 전체(샷은 위경도) |
| `jd3d-outbox` | 저장 대기열. 같은 홀은 하나로 합쳐 다시 보낸다 |
| `jd3d-course-<id>` | 받아 둔 코스 데이터(오프라인용) |
| `jd3d-ov-<id>` | 티·벙커·연못 보정값 |
| `jd3d-last-<id>` | 지난 라운드 경로(겹쳐 보기) |
| `jd-vworld-key` | 서버에서 받은 브이월드 키(golf.lifedeck.dev에서만 받을 수 있음) |

## 즐겨찾기 골프장 3D 데이터 (migrations/0012)

`scripts/build_round3d_sql.py`로 만든다. 기준은 전국 코스DB에 이미 검증·적재된 홀별 티/그린 좌표(`data/gc_hole_geo_seed.sql`)다.

- 중심선: 그 티 좌표와 끝점이 맞는 OSM `golf=hole` 라인 전체(35m 간격으로 고도 샘플, Mapzen Terrain Tiles).
- 그린: 그 그린 좌표의 OSM `golf=green` 폴리곤 → 동서·남북 반지름(면적 보존).
- 벙커·연못: OSM `golf=bunker`/`natural=sand`, `golf=water_hazard`/`natural=water` → 가장 가까운 홀의 기본 보정값(`c3d_override` owner=base, 큰 연못은 원 여러 개). 사용자가 고친 값(owner=me)이 우선.
- 티: OSM 라인은 대개 백티에서 시작해서, 화이트 거리보다 12% 넘게 길면 기본 티(owner=base)를 화이트 거리 지점으로 둔다.
- 9홀 모두 좌표가 있는 코스만, 그런 코스가 2개 이상인 골프장만 넣는다.

| 골프장 | id | 3D 코스 |
|---|---|---|
| 코리아컨트리클럽 | gc0071 | Lake · Challenge · Creek |
| 세현CC | gc0081 | Valley · Lake |
| 베어크리크(포천) | gc0153 | 크리크 OUT · 크리크 IN (베어 코스는 OSM 좌표 없음) |
| 마이다스레이크 이천 | gc0135 | 마이다스 · 올림푸스 · 타이탄 |
| 블루원용인CC | gc0070 | 동 · 서 · 중 |
| 라비에벨CC | gc0011 | DUNES OUT/IN · OLD OUT/IN |
| 레이크사이드CC | gc0065 | 서 · 동 · 남 (OUT/IN) |
| 더 시에나 벨루토 | gc0180 | 벨라 · 루체 (migrations/0013, 아래 참고) |
| 윈체스트 골프클럽 | gc0145 | Romantic · Classic (migrations/0014, 아래 참고) |
| 월송리CC (구 오크크릭) | gc0014 | OUT · IN (migrations/0015, 아래 참고) |
| H1클럽 (에이치원) | gc0128 | Lake · Mountain (migrations/0016, 아래 참고) |
| 태광CC | gc0061 | 동 · 북 · 남 · 서 (migrations/0017, 아래 참고) |
| 렉스필드CC | gc0174 | Lake · Mountain · Valley (migrations/0018, 코스DB 좌표로 자동. 스코어카드 거리는 블루티뿐) |
| 가평베네스트 | gc0190 | MAPLE · PINE · BIRCH (migrations/0019, OSM 한글 코스명 메이플·파인·버치를 이름 그대로 대응) |
| 대영베이스CC | gc0464 | OUT · IN (migrations/0020, OSM 코스명 Out/In을 이름 그대로 대응) |
| 대영힐스CC | gc0472 | 력 · 청 · 미 (migrations/0020, 코스DB 좌표로 자동. 력 7·8번 파가 뒤바뀐 코스DB 값을 바로잡음: 7번 파3, 8번 파4) |
| 킹스데일GC | gc0484 | Lake · Hill (migrations/0020, OSM 1~18 = 파 순서로 Lake·Hill) |

라운드 시작 화면은 골프장 이름이 3D 코스 이름·별칭으로 **시작**할 때만 연결한다(뉴코리아CC ≠ 코리아CC, 춘천 베어크릭 ≠ 포천).
나머지 즐겨찾기 20곳은 OSM에 홀 라인이 없거나 일부만 있어서 아직 넣지 못했다(서원힐스 서 8/9, 힐드로사이 8/9 등).

다시 만들기: `python -I scripts/build_round3d_sql.py <캐시폴더> migrations/0012_round3d_seed_favorites.sql` →
`wrangler d1 execute PRICE_DB --remote --file=migrations/0012_round3d_seed_favorites.sql` (약 300행 쓰기, 여러 번 실행해도 같은 결과)

### 더 시에나 벨루토 (migrations/0013)

코스DB에 홀 좌표가 없던 곳이다. OSM 홀 라인 18개는 있지만 홀 번호·파 태그가 선과 어긋나 있어(예: '8번 파3' 선이 504m) 자동 연결이 안 됐다.
그린→다음 티 이동 거리와 파·티별 거리로 18홀 배정을 전부 따져 보면 **OSM 10~18번 선 = 벨라 1~9번, OSM 1~9번 선 = 루체 1~9번**일 때만
18홀이 모두 맞는다(이동 거리 합 1.8km, 다음 후보 2.0km, 두 코스 모두 클럽하우스 옆에서 시작·끝). 이 대응은 스크립트의 `MANUAL`에 있다.

### 윈체스트 골프클럽 (migrations/0014)

OSM 홀 번호는 맞지만(1~9 = Romantic, 10~18 = Classic) 홀에 코스 이름 태그가 없어 자동 규칙이 연결을 포기했던 곳이다.
같은 방법(파·티별 거리 + 그린→다음 티 거리)으로 따져도 번호 그대로가 1등(이동 거리 합 1.57km, 13·15번을 바꾼 다음 후보 1.71km).

### 월송리CC (migrations/0015)

오크밸리 단지 안에 있어 OSM 골프장 이름('IN코스' 등)이 달라 자동 연결이 안 됐던 곳이다. 주변 골프장(오크밸리·오크힐스·성문안) 홀 중
클럽하우스 옆에서 시작하는 18개 선(1~9 = OUT, 10~18 = IN, 번호 그대로)을 썼다. IN은 길이 순서가 파 순서(4·5·3·5·4·4·4·3·4)와
그대로 맞고 홀 사이 이동은 모두 260m 이내. OSM 선이 백티 기준인 4홀은 기본 티를 화이트 거리로 당겼다. 홀 주변 OSM 벙커·연못은 없다.

### H1클럽 (migrations/0016)

OSM 홀 18개에 파 태그는 있지만 코스 이름 태그가 없어 자동 연결이 안 됐던 곳이다. 파 순서로 보면 OSM 10~18번 = Lake(4·5·4·4·3·4·5·3·4),
1~9번 = Mountain(4·4·4·4·3·5·4·3·5)이고, 배정을 전부 따져도 1등(이동 합 1.46km, 다음 후보 1.85km). 바로 옆 비에이비스타CC 홀은 쓰지 않는다.

### 태광CC (migrations/0017)

OSM 홀 36개에 '동코스 1'처럼 코스·번호·파가 다 있고 코스DB 파 순서·거리와 맞지만, OSM에 그린 폴리곤이 없어 자동 규칙(그린 60m 안)이
전부 뺐던 곳이다. 선 방향(티→그린)은 네 코스 모두 '앞 홀 끝 → 다음 홀 시작'이 40~136m(반대 방향은 150~600m)로 확인했다.
그린 크기는 기본값(동서 14m·남북 12m). 스크립트는 그린 폴리곤이 없으면 선 방향을 따른다.

## 3D 홀 직접 그리기 (OSM에 홀이 없는 골프장)

춘천 베어크리크처럼 OSM에 홀·그린이 없는 골프장은 앱에서 직접 그린다: **골프장 보기 → 🛰️ 위성 → ✏️ 3D**.
홀마다 위성지도에서 티 → (휘는 홀이면 꺾이는 곳) → 그린 가운데를 누르고 저장한다. 코스 9홀을 다 그리면 그 코스로 3D를 칠 수 있다.

| API | 내용 |
|---|---|
| `POST /api/course3d/draft` {courseName, officialName} | 3D 코스가 없으면 코스DB(9홀 코스들)로 만들고, 있으면 코스DB에만 있는 코스를 **뒤에** 붙인다(기존 idx 유지). courseName은 라운드 시작 연결용 별칭이 된다 |
| `GET /api/course3d/:id/draw` | 그리기 화면 상태(코스별 홀 파·거리·그린 선) |
| `PUT /api/course3d/:id/holes/:idx` {points} | 첫 점 = 티, 마지막 점 = 그린 가운데(2~12점, 50~800m). 35m 간격으로 채워 고도(terrarium PNG를 Worker에서 디코딩)를 붙여 c3d_hole에 저장. 그린 크기는 기본값 |
| `DELETE /api/course3d/:id/holes/:idx` | 그린 홀 지우기 |
| `GET /api/course3d` | 코스별 3D 홀 수 `subHoles`(9 = 완성) 추가. 라운드 시작은 9홀이 다 있는 코스로만 3D 시작 |

주의: `scripts/build_round3d_sql.py`로 만든 SQL은 그 골프장의 c3d_hole을 지우고 다시 넣으므로, 직접 그린 홀이 있는 골프장에는 다시 실행하지 않는다.


## 16개 골프장 묶음 (migrations/0021)

| 골프장 | 방법 |
|---|---|
| 한성CC, 신라CC | 코스DB 좌표 그대로(자동) |
| 글렌로스, 여주썬밸리 | 9홀 골프장. 코스 1개로 넣고 앱이 같은 코스 두 바퀴로 18홀(스크립트가 코스 1개짜리 골프장은 9홀만으로 허용) |
| 페럼, 루트52, 은화삼, 마에스트로, 동촌 | OSM 홀 1~18에 코스명이 없어 1~9 = 첫 코스, 10~18 = 둘째 코스(길이·파로 확인, 다른 배정은 비용 10배 이상) |
| 수원CC | OSM 신코스/구코스 1~18 → New OUT/IN, Old OUT/IN |
| 남서울, 써닝포인트, 이글몬트, 아난티 중앙 | OSM 코스명·번호 그대로(이글몬트는 옆 골프존카운티 안성H의 OUT/IN 홀 제외) |
| 레인보우힐스 | OSM 코스명이 코스DB와 엇갈림 - 파 순서로 OSM 남 = 동, OSM 동 = 서, OSM 서 = 남 |
| 화성상록 | 동·남은 코스DB 좌표, 서코스만 OSM(두 벌 중 코스DB 좌표와 끝점이 맞는 쪽) |

OSM 홀과 코스DB 코스 배정은 홀별 길이(티별 거리 중 가장 가까운 것과의 로그 비율)·파 모순으로 모든 순열을 따져 가장 낮은 비용으로 정했다.
벨라45·골드CC는 OSM에 그 골프장 홀이 없어(골드CC 근처 Lake/Challenge/Creek 홀은 거리·파가 맞지 않는 옆 골프장) 앱에서 직접 그려야 한다.

## 강원·경기 북부 묶음 (migrations/0022)

| 골프장 | 방법 |
|---|---|
| 레이크우드, 포천힐스, 샴발라 | 코스DB 좌표 그대로(자동) |
| 세이지우드 홍천 | OSM 드림/비전/챌린지 1~9 그대로 |
| 서원힐스 | OSM East 1~9 = 동, South 10~18 = 남, West 1~9 = 서 |
| 설해원 | 파인은 코스DB 좌표. 샐몬·씨뷰는 OSM, 번호 없는 홀 3개는 앞뒤 홀 이동 거리로 샐몬 9·씨뷰 1·씨뷰 9 |
| 베어크리크 포천 | 크리크는 코스DB 좌표, 베어는 OSM 베어코스 1~9/10~18. 좌그린·우그린은 같은 홀 라인이고 앱 코스명도 같아 좌그린 코스만 넣음(우그린을 골라도 같은 3D 홀로 연결). 코스 순서가 바뀌어 크리크 idx가 0~17 → 18~35 |

- 설해원 더 레전드(GC0056)는 OSM 홀 순서와 코스DB OUT 카드 순서가 달라 넣지 않았다. 이름이 '설해원'으로 시작해 설해원 3D 코스와 이어지지만,
  OUT/IN 코스가 3D 데이터에 없으므로 앱(라운드 시작)이 3D로 열지 않고 안내한다.
- 카스카디아는 OSM에 홀이 없어(옆 라비에벨·로드힐스 홀만) 앱에서 직접 그려야 한다. 라비에벨 올드·듄스는 이미 있음(gc0011).
