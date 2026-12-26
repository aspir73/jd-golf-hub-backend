-- 3D 라운드(round3d.html) 1단계: 코스 3D 데이터, 직접 보정한 티·벙커·연못, 3D 라운드와 샷 기록.
-- 모든 위치는 위경도(WGS84). 미터 좌표는 화면에서 계산할 때만 쓴다.
-- 실제 라운드의 홀 결과(타수·퍼트·FIR·GIR·벌타)는 기존 스코어 기록(KV 'scores', 같은 id)에도 반영해서
-- 기록 탭·기존 입력 화면·리포트가 그대로 동작한다. 연습 라운드(kind=practice)는 여기에만 남고 통계에 들어가지 않는다.
-- 적용: wrangler d1 execute PRICE_DB --remote --file=migrations/0010_round3d.sql

CREATE TABLE IF NOT EXISTS c3d_course (
  id TEXT PRIMARY KEY,              -- 'yptpc'
  name TEXT NOT NULL,
  club_id TEXT,                     -- 전국 코스DB gc_clubs.club_id
  aliases TEXT,                     -- JSON: 이름 맞추기용(소문자)
  sub_courses TEXT NOT NULL,        -- JSON: ["루나","솔라","스텔라"] (9홀씩 idx 순서)
  version INTEGER NOT NULL DEFAULT 1,
  source TEXT,
  license TEXT,
  lat0 REAL,                        -- 미터 환산 기준 위도
  updated_at TEXT
);

CREATE TABLE IF NOT EXISTS c3d_hole (
  course_id TEXT NOT NULL,
  idx INTEGER NOT NULL,             -- 0부터, 서브코스 순서 × 9 + 홀번호 - 1
  sub_course TEXT,
  hole_no INTEGER,
  par INTEGER,
  card_m INTEGER,                   -- 챔피언티 전장
  line_json TEXT NOT NULL,          -- 티→그린 중심선 [[lon,lat,elev], ...]
  green_json TEXT NOT NULL,         -- [lon, lat, 동서 반지름 m, 남북 반지름 m]
  ob_tee_m REAL,                    -- OB 특설티 위치(티에서 중심선 거리). NULL이면 추정값 사용
  PRIMARY KEY (course_id, idx)
);

-- 홀별 보정값. owner='base'는 관리자가 가져온 기본값, 'me'는 사용자가 지정한 값(로그인 전까지 1인).
CREATE TABLE IF NOT EXISTS c3d_override (
  course_id TEXT NOT NULL,
  idx INTEGER NOT NULL,
  owner TEXT NOT NULL DEFAULT 'me',
  tee_json TEXT,                    -- [lon, lat] 또는 NULL(지도에 등록된 티)
  hazards_json TEXT,                -- [{k:'sand'|'water', lon, lat, a, b, s}]
  updated_at TEXT NOT NULL,         -- 기기에서 고친 시각. 더 최신 값만 남긴다
  PRIMARY KEY (course_id, idx, owner)
);

CREATE TABLE IF NOT EXISTS r3d_round (
  id TEXT PRIMARY KEY,              -- 기기에서 만든 UUID. 실제 라운드는 스코어 기록 id와 같다
  course_id TEXT NOT NULL,
  play_date TEXT,
  out_sub INTEGER,                  -- 전반 서브코스 번호(c3d_course.sub_courses 인덱스)
  in_sub INTEGER,
  kind TEXT NOT NULL,               -- real | practice
  tee TEXT,
  status TEXT NOT NULL DEFAULT 'in_progress',
  created_at TEXT,
  updated_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_r3d_round_kind ON r3d_round(kind, play_date);

CREATE TABLE IF NOT EXISTS r3d_hole (
  round_id TEXT NOT NULL,
  seq INTEGER NOT NULL,             -- 1~18
  course_idx INTEGER,
  par INTEGER,
  strokes INTEGER,                  -- NULL = 아직 안 끝난 홀
  putts INTEGER,                    -- 스코어만 입력하면 NULL
  penalty INTEGER,
  fir INTEGER,
  gir INTEGER,
  input TEXT,                       -- shots | score
  state_json TEXT,                  -- 홀 진행 중 상태(끝나기 전 샷 기록 포함 이어하기용)
  updated_at TEXT,
  PRIMARY KEY (round_id, seq)
);

CREATE TABLE IF NOT EXISTS r3d_shot (
  round_id TEXT NOT NULL,
  seq INTEGER NOT NULL,             -- 홀 순번
  n INTEGER NOT NULL,               -- 샷 순번(1부터)
  club TEXT,
  lon REAL, lat REAL, lie TEXT,     -- 낙구 위치와 상태
  rest_lon REAL, rest_lat REAL, rest_lie TEXT, -- 다음 샷 위치(벌타 처리로 낙구 위치와 다를 수 있음)
  penalty INTEGER NOT NULL DEFAULT 0,
  dist_m REAL,
  src TEXT,                         -- mark(지도에서 찍음) | gps | sim(연습 모의 샷)
  gps_acc REAL,
  at TEXT,
  PRIMARY KEY (round_id, seq, n)
);
