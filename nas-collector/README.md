# NAS 수집기·중계 (Synology DS225+, Docker)

집 NAS(주거용 IP)에서 돌아가는 세 가지 서비스를 한 폴더로 묶은 것입니다. Cloudflare Worker가 직접 못 읽는
사이트를 NAS가 대신 읽어 오거나, Worker의 요청을 중계합니다. NAS는 **밖으로 나가는 연결만** 만듭니다
(포트포워딩 불필요).

| 서비스 | 스크립트 | 하는 일 |
|---|---|---|
| 가격 수집 | `price_collector.py` | 매일 01:00(KST) 향후 7일치 골팡 부킹 + 카카오골프예약 가격을 수집해 `/api/price-dashboard/ingest`로 전송 |
| 대영베이스 티타임 | `basecc_collector.py` | 15분 간격으로 대영베이스CC 예약 화면을 읽어 `/api/tee-snapshots/basecc`로 전송 |
| 카카오골프 실시간 중계 | `live_relay.py` + cloudflared | Worker의 카카오골프예약 실시간 조회를 NAS IP로 대신 보내 줌 (Quick Tunnel, URL은 Worker에 자동 등록) |

현재 운영 환경: DS225+ (x86_64, DSM 7.2+, Container Manager), 프로젝트 이름 `golf-nas`, 경로 `/volume1/docker/golf-nas/`.
이전 장비(DS214play)의 작업 스케줄러 방식은 맨 아래 "참고: 구 방식"에 남겨 두었습니다.

## 구성

이미지 하나(`jd-golf-nas`)에서 서비스 두 개를 띄웁니다(`docker-compose.yml`).

- `relay` (`jd-golf-relay`): `run_live_relay_stack.py` — live_relay + cloudflared Quick Tunnel + Worker에 터널 URL 자동 등록. live_relay는 컨테이너 안에서만(127.0.0.1:8787) 열리고 포트를 공개하지 않습니다.
- `collector` (`jd-golf-collector`): `run_collectors.py` — 가격 수집(매일 01:00)과 대영베이스 수집(상시, 15분 간격)을 돌리는 작은 스케줄러.

cloudflared는 이미지 빌드 때 내려받으므로 `bin/cloudflared`를 따로 둘 필요가 없습니다. `config.json`과 `logs/`는 이미지에 넣지 않고 볼륨으로 마운트합니다(시크릿이 이미지에 남지 않음).

## 배포 (DSM 7.2 Container Manager)

1. **파일 업로드**: File Station으로 아래 파일을 `/volume1/docker/golf-nas/`에 올립니다. 점으로 시작하는 `.dockerignore`는 숨김 파일 표시를 켜야 보입니다.
   `Dockerfile`, `docker-compose.yml`, `.dockerignore`, `*.py` 5개(`basecc_collector`, `live_relay`, `price_collector`, `run_collectors`, `run_live_relay_stack`)
2. **config.json 준비**: 같은 폴더에 둡니다. `config.example.json`을 바탕으로 `ingest_secret`(= Worker의 `PRICE_INGEST_SECRET`)과 `relay_secret`(= `NAS_RELAY_SECRET`)을 채웁니다. 이 파일은 gitignore 대상이며 시크릿이 들어 있으므로 git에 올리지 마세요.
   ```json
   {
     "ingest_url": "https://jd-golf-hub-backend.jaedong-jung.workers.dev/api/price-dashboard/ingest",
     "ingest_secret": "<PRICE_INGEST_SECRET>",
     "relay_secret": "<NAS_RELAY_SECRET>",
     "relay_port": 8787,
     "register_url": "https://jd-golf-hub-backend.jaedong-jung.workers.dev/api/nas-relay/register",
     "lookahead_days": 7,
     "max_pages_per_search": 5,
     "request_delay_seconds": 0.5,
     "basecc_lookahead_days": 14,
     "basecc_interval_minutes": 15,
     "basecc_delay_seconds": 1.5
   }
   ```
3. **logs 폴더 만들기(중요)**: 같은 위치에 빈 `logs` 폴더를 직접 만듭니다. Synology Docker는 bind mount 대상 폴더를 자동으로 만들지 않아서, 없으면 `Bind mount failed: '/volume1/docker/golf-nas/logs' does not exist`로 시작에 실패합니다.
4. **프로젝트 생성**: Container Manager > 프로젝트 > 생성 > 이름 `golf-nas`, 경로 `/docker/golf-nas` > "기존 docker-compose.yml 사용" > 웹 포털은 설정하지 않음 > 완료. 처음에는 이미지 빌드(`python:3.12-slim` + cloudflared 다운로드)에 몇 분 걸립니다.
   SSH가 가능하면 `cd /volume1/docker/golf-nas && sudo docker compose up -d --build`로도 같습니다.
5. 시작에 실패했다가 원인을 고친 뒤에는 프로젝트 "작업" 메뉴의 **빌드**로 다시 올립니다(이 상태에서는 "시작"이 비활성화될 수 있음).

### 확인

- `relay` 컨테이너 로그에 `Registered tunnel connection`과 `터널 URL 등록 성공`.
- `GET /api/kakaogolf/status`가 `{"state":"ok"}`. 터널이 새로 연결된 직후 1~2분은 `HTTP 530 / unreachable`이 나올 수 있으며 정상입니다(Quick Tunnel 전파 지연).
- `collector` 컨테이너 로그에 `스케줄러 시작`, `다음 가격 수집: ...`, 대영베이스 `업로드 완료`.
- 가격 수집 즉시 테스트(컨테이너 터미널 또는 SSH): `docker exec jd-golf-collector python -I price_collector.py` — `수집 완료: 7일 처리 중 에러 0회, 총 N건 저장`이 나오면 정상입니다. 밤늦게 실행하면 당일은 남은 매물이 없어 0건일 수 있습니다.
- 대영베이스 dry-run: `docker exec jd-golf-collector python -I basecc_collector.py --dry-run`
- 다음 날 `logs/price_collector.log` 끝줄에 01:00대 실행 기록이 있는지, 앱 "📊 가격 대시보드"에 골프장이 뜨는지.

### 로그 위치

- `logs/price_collector.log`, `logs/live_relay.log`, `logs/run_live_relay_stack.log`: 파일로 남습니다.
- 대영베이스 수집(`basecc_collector.py`)과 스케줄러 메시지는 파일이 아니라 컨테이너 로그(stdout)에만 남습니다. Container Manager > 컨테이너 > `jd-golf-collector` > 로그에서 봅니다.

### 운영 메모

- 가격 수집 시각은 환경변수 `PRICE_RUN_AT`(기본 `01:00`), 시간대는 `TZ`(기본 `Asia/Seoul`).
- 코드를 고친 뒤에는 파일을 다시 올리고 프로젝트를 **빌드**합니다. `config.json` 값만 바꿀 때는 컨테이너를 재시작하면 됩니다.
- 컨테이너는 `restart: unless-stopped`라서 NAS를 재부팅하면 자동으로 다시 올라옵니다.
- cloudflared Quick Tunnel은 고정 도메인이 없어 재시작할 때마다 URL이 바뀝니다. 새 URL은 `relay`가 자동으로 Worker에 등록합니다. 고정 URL이 필요하면 Named Tunnel(Cloudflare 계정·도메인 필요)로 바꿔야 합니다.
- 같은 NAS에 다른 프로젝트(예: 별도 릴레이)가 있어도 컨테이너마다 네트워크가 분리되어 있고 포트를 공개하지 않으므로 8787이 겹치지 않습니다. 이름도 `jd-golf-*`로 구분됩니다.
- **장비를 옮길 때**: 이전 NAS의 relay를 먼저 중지한 뒤 새 relay를 올리세요. 두 곳이 번갈아 터널 URL을 등록하면 마지막 등록이 이깁니다. 가격 수집·대영베이스 수집은 두 곳이 동시에 올려도 데이터가 깨지지는 않지만 사이트 요청이 중복됩니다.

## 수집 방식 상세 (가격 수집기)

매일 새벽 1시에 향후 7일치를 대상으로, 한강이남/강북·경춘/강원/충청 4개 지역의 **골팡 부킹** 매물과
**카카오골프예약**을 같이 수집해서 Worker로 전송합니다. "골프장 + 라운드일 + 시간대(오전/오후/야간)" 단위로
두 플랫폼 중 더 싼 값만 남기고 저장됩니다(실제 병합/공식명 매칭은 Worker 쪽에서 처리).
`lookahead_days`(기본 7일)를 늘리면 호출 수와 실행 시간이 늘어납니다. 지역 4개 × 7일 = 최대 28회(페이지네이션으로
더 늘 수 있음) + 카카오골프예약 대권역 3개 × 시간대 3개 × 7일 = 63회 + 매칭된 골프장 이름 조회(실행 1회 안에서만 캐싱).

### 병합/중복 처리 방식

- 골팡: 같은 골프장·같은 라운드일 안에서도 여러 시간대가 나오므로, "오전(~12시)/오후(12~16시)/
  야간(16시~)" 3구간으로 묶어서 각 구간의 최저가만 후보로 올립니다.
- 카카오골프예약: 지역 검색 자체가 "골프장 단위 최저가 요약"만 주기 때문에(개별 시간대를 보려면
  골프장마다 상세조회가 추가로 필요 - 워치 기능이 이렇게 동작), 상세조회 없이 시간대별 필터를 걸어
  요약 최저가만 가져옵니다. 그래서 카카오 쪽 `time`은 항상 비어 있고 시간대 라벨만 남습니다.
- 같은 골프장·같은 라운드일·같은 시간대에 두 플랫폼 값이 모두 있으면(=중복) **더 싼 쪽 하나만**
  저장하고, 어느 플랫폼 값인지(source)도 같이 남깁니다.
- **지역 구분 한계**: 카카오골프예약의 "서울/경기" 대권역은 한강이남/강북·경춘을 구분하지 않습니다
  (regionMap.js 주석 참고 - 문체부 DB 자체가 시/도 단위라 이 둘을 못 나눔). 같은 골프장이 그날
  골팡에도 잡혔으면 그 지역 값을 그대로 물려받고, 카카오에서만 보인 골프장은 일단 한강이남으로
  분류됩니다(완벽한 구분은 아니지만, 매일 골팡 데이터가 쌓이면서 점점 더 많은 골프장의 실제
  지역이 확정됩니다).

### 참고

- 수집기는 NAS에서 골팡·카카오골프예약·Worker 세 곳으로 나가는(outbound) 요청만 합니다.
- 요청/파싱 로직은 백엔드 저장소의 `src/golfpang.js`, `src/kakaogolf.js`를 그대로 이식한 것입니다.
  두 사이트 구조가 바뀌어 파싱이 깨지면 해당 파일들을 같이 고쳐야 합니다.
- 조인(join) 매물은 수집하지 않습니다(부킹만). 필요해지면 `collect_golfpang_entries`에 모드를
  추가하는 정도로 확장할 수 있습니다.

## 대영베이스CC 티타임 수집기 (basecc_collector.py)

대영베이스 홈페이지 방화벽이 Cloudflare Worker IP를 차단해서(실측: "보안 위협이 탐지되어 접근이 차단"), Worker가 직접 읽지 못하고 이 스크립트가 NAS/집 PC에서 공개 예약 화면을 읽어 `/api/tee-snapshots/basecc`로 올린다. 앱의 "이번 주말 오전 티타임"과 모니터링(대영베이스 워치)이 이 스냅샷을 사용한다.

- 테스트: `python -I basecc_collector.py --dry-run` (올리지 않고 결과만 출력)
- 1회 수집: `python -I basecc_collector.py` (컨테이너에서는 `run_collectors.py`가 `--loop`로 상시 실행)
- 상시 실행: `python -I basecc_collector.py --loop` (`basecc_interval_minutes` 간격)
- config.json: `ingest_secret`(price_collector와 같은 값) 필수. `basecc_lookahead_days`(기본 14), `basecc_interval_minutes`(기본 15), `basecc_delay_seconds`(기본 1.5)
- 사이트 부담을 줄이려고 날짜 사이에 지연을 두고 조회 범위를 제한한다. 간격을 너무 짧게 줄이지 말 것.

---

## 참고: 구 방식 (Synology DS-214/DS214play, DSM 7.1.1, Docker 없이)

DS225+ 이전 전에 쓰던 방식입니다. Docker를 쓸 수 없는 장비에서 DSM 내장 Python 3.9 + 작업 스케줄러만으로
수집기를 돌리는 절차이며, 현재 운영에는 사용하지 않습니다. 카카오골프 relay는 이 방식에서
`run_live_relay_stack.py`를 "부팅 시 실행" 작업으로 등록하고 `bin/cloudflared`(해당 CPU용 바이너리)를 직접 두어야 했습니다.

### 1. 파일 업로드

File Station으로 이 폴더(`nas-collector/`) 전체를 NAS의 아무 공유 폴더에 올립니다. 예:
`/volume1/scripts/golf-price-collector/`

### 2. config.json 만들기

`config.example.json`을 같은 폴더에 `config.json`으로 복사한 뒤 값을 채웁니다.

```json
{
  "ingest_url": "https://jd-golf-hub-backend.jaedong-jung.workers.dev/api/price-dashboard/ingest",
  "ingest_secret": "<wrangler secret put PRICE_INGEST_SECRET 로 등록한 값>",
  "lookahead_days": 7,
  "max_pages_per_search": 5,
  "request_delay_seconds": 0.5
}
```

- `ingest_secret`은 절대 git에 올리지 마세요(이 폴더의 `config.json`은 이미 `.gitignore` 처리돼
  있습니다).
- `lookahead_days`(기본 7일)를 늘리면 골팡 호출 수와 실행 시간이 늘어납니다. 지역 4개 × 7일 =
  최대 28회 호출(인기 지역/날짜는 페이지네이션으로 더 늘 수 있음) + 카카오골프예약 대권역 3개 ×
  시간대 3개 × 7일 = 63회 호출 + 매칭된 골프장 수만큼의 이름 조회(스크립트 실행 1회 안에서만
  캐싱됨).

### 3. SSH로 수동 실행 테스트

제어판 > 터미널 및 SNMP에서 SSH가 켜져 있는지 확인 후:

```bash
ssh <계정>@<NAS IP>
cd /volume1/scripts/golf-price-collector
python3 price_collector.py
```

`logs/price_collector.log`에 날짜별로 "골팡 N건 + 카카오 M건 -> 병합 후 K건 저장" 형식의 요약이
쌓이면 정상입니다. 골팡/카카오 응답이 없거나 구조가 바뀌면 해당 조합만 ERROR로 기록되고 나머지는
계속 진행됩니다(전체가 죽지 않음).

### 4. DSM 작업 스케줄러 등록

**제어판 > 작업 스케줄러 > 생성 > 예약된 작업 > 사용자 정의 스크립트**

1. **일반 탭**
   - 작업: `골프장 가격 수집`
   - 사용자: 이 스크립트를 실행할 계정 (해당 폴더에 읽기/쓰기 권한이 있는 일반 계정 권장, admin
     아니어도 됨)
2. **일정 탭**
   - 매일 반복, 시간 `01:00`
3. **작업 설정 탭** - 사용자 정의 스크립트에 아래 입력:
   ```bash
   python3 /volume1/scripts/golf-price-collector/price_collector.py >> /volume1/scripts/golf-price-collector/logs/task_scheduler.log 2>&1
   ```
   (실제 업로드한 경로로 바꿔주세요)
4. 저장 후, 작업을 선택하고 **실행**을 눌러 한 번 더 수동으로 확인해보는 것을 권장합니다.

### 5. 확인

- 다음날 아침 `logs/price_collector.log`(또는 위 4번의 `task_scheduler.log`) 마지막 줄에
  `수집 완료: 7일 처리 중 에러 0회, 총 N건 저장` 같은 요약이 있으면 정상입니다.
- 앱의 햄버거 메뉴 > "📊 가격 대시보드"에서 실제로 골프장이 목록에 뜨는지 확인합니다.
- 작업 스케줄러의 작업 실행 결과(성공/실패)는 DSM 알림(제어판 > 알림)으로도 받을 수 있습니다 -
  에러 비율이 50%를 넘으면 스크립트가 비정상 종료 코드를 반환하도록 만들어뒀습니다.
