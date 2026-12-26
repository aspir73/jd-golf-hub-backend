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
