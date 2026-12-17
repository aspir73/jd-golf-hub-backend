# 골프장 가격 수집기 - NAS 배포 가이드 (Synology DS-214, DSM 7.1.1)

매일 새벽 1시에 향후 7일치를 대상으로, 한강이남/강북·경춘/강원/충청 4개 지역의 **골팡 부킹** 매물과
**카카오골프예약**을 같이 수집해서 Cloudflare Worker(`/api/price-dashboard/ingest`)로 전송하는
스크립트입니다. "골프장 + 라운드일 + 시간대(오전/오후/야간)" 단위로 두 플랫폼 중 더 싼 값만 남기고
저장됩니다(중복 시 최저값으로 교체 - 실제 병합/공식명 매칭은 Worker 쪽에서 처리). Docker 없이,
DSM에 기본 내장된 Python 3.9 + 작업 스케줄러만으로 동작합니다.

## 1. 파일 업로드

File Station으로 이 폴더(`nas-collector/`) 전체를 NAS의 아무 공유 폴더에 올립니다. 예:
`/volume1/scripts/golf-price-collector/`

## 2. config.json 만들기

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

## 3. SSH로 수동 실행 테스트

제어판 > 터미널 및 SNMP에서 SSH가 켜져 있는지 확인 후:

```bash
ssh <계정>@<NAS IP>
cd /volume1/scripts/golf-price-collector
python3 price_collector.py
```

`logs/price_collector.log`에 날짜별로 "골팡 N건 + 카카오 M건 -> 병합 후 K건 저장" 형식의 요약이
쌓이면 정상입니다. 골팡/카카오 응답이 없거나 구조가 바뀌면 해당 조합만 ERROR로 기록되고 나머지는
계속 진행됩니다(전체가 죽지 않음).

## 4. DSM 작업 스케줄러 등록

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

## 5. 확인

- 다음날 아침 `logs/price_collector.log`(또는 위 4번의 `task_scheduler.log`) 마지막 줄에
  `수집 완료: 7일 처리 중 에러 0회, 총 N건 저장` 같은 요약이 있으면 정상입니다.
- 앱의 햄버거 메뉴 > "📊 가격 대시보드"에서 실제로 골프장이 목록에 뜨는지 확인합니다.
- 작업 스케줄러의 작업 실행 결과(성공/실패)는 DSM 알림(제어판 > 알림)으로도 받을 수 있습니다 -
  에러 비율이 50%를 넘으면 스크립트가 비정상 종료 코드를 반환하도록 만들어뒀습니다.

## 병합/중복 처리 방식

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

## 참고

- 외부에서 NAS로 들어오는 연결은 전혀 필요 없습니다(Cloudflare Tunnel, 포트포워딩 불필요) - NAS가
  골팡·카카오골프예약·Worker 세 곳에 나가는(outbound) 요청만 합니다.
- 요청/파싱 로직은 백엔드 저장소의 `src/golfpang.js`, `src/kakaogolf.js`를 그대로 이식한 것입니다.
  두 사이트 구조가 바뀌어 파싱이 깨지면 해당 파일들을 같이 고쳐야 합니다.
- 조인(join) 매물은 수집하지 않습니다(부킹만). 필요해지면 `collect_golfpang_entries`에 모드를
  추가하는 정도로 확장할 수 있습니다.


## 대영베이스CC 티타임 수집기 (basecc_collector.py)

대영베이스 홈페이지 방화벽이 Cloudflare Worker IP를 차단해서(실측: "보안 위협이 탐지되어 접근이 차단"), Worker가 직접 읽지 못하고 이 스크립트가 NAS/집 PC에서 공개 예약 화면을 읽어 `/api/tee-snapshots/basecc`로 올린다. 앱의 "이번 주말 오전 티타임"과 모니터링(대영베이스 워치)이 이 스냅샷을 사용한다.

- 테스트: `python -I basecc_collector.py --dry-run` (올리지 않고 결과만 출력)
- 1회 수집: `python -I basecc_collector.py` (작업 스케줄러/cron에 15분 간격 등록)
- 상시 실행: `python -I basecc_collector.py --loop` (`basecc_interval_minutes` 간격)
- config.json: `ingest_secret`(price_collector와 같은 값) 필수. `basecc_lookahead_days`(기본 14), `basecc_interval_minutes`(기본 15), `basecc_delay_seconds`(기본 1.5)
- 사이트 부담을 줄이려고 날짜 사이에 지연을 두고 조회 범위를 제한한다. 간격을 너무 짧게 줄이지 말 것.


## Docker 배포 (Synology DS225+, Container Manager) — 권장

DS225+(x86_64)에서는 위의 작업 스케줄러/수동 cloudflared 방식 대신 컨테이너로 구동한다. 이미지 하나에서
서비스 두 개를 띄운다(`docker-compose.yml`).

- `relay`: `run_live_relay_stack.py` (live_relay + cloudflared Quick Tunnel + Worker에 터널 URL 자동 등록)
- `collector`: `run_collectors.py` (가격 수집 매일 01:00 KST, 대영베이스 15분 간격)

cloudflared 바이너리는 이미지 빌드 때 받으므로 `bin/cloudflared`를 따로 둘 필요가 없다.

1. File Station으로 `nas-collector/` 전체를 `/volume1/docker/golf-nas/` 같은 곳에 올린다.
2. 같은 폴더에 `config.json`을 만든다(구 NAS 것을 복사하거나 `config.example.json` 기반). `logs/`는 자동 생성된다.
3. SSH로 접속해 빌드·기동:
   ```bash
   cd /volume1/docker/golf-nas
   sudo docker compose up -d --build     # DSM 7.2 Container Manager는 `docker compose` 지원
   sudo docker compose logs -f
   ```
   (GUI: Container Manager > 프로젝트 > 생성 > 위 폴더 선택)
4. 확인
   - `relay` 로그에 `터널 URL 등록 성공`, 백엔드 `GET /api/kakaogolf/status`가 정상
   - 즉시 가격 수집 테스트: `sudo docker compose exec collector python -I price_collector.py`
   - 대영베이스 dry-run: `sudo docker compose exec collector python -I basecc_collector.py --dry-run`
5. 전환: 구 NAS(DS214play)의 작업 스케줄러 3개를 끄고, **구 NAS의 relay를 먼저 중지**한 뒤 새 relay를 올린다
   (두 곳이 동시에 터널 URL을 등록하면 마지막 등록이 이긴다).

참고: 가격 수집 시각은 환경변수 `PRICE_RUN_AT`(기본 `01:00`)로, 시간대는 `TZ`(기본 `Asia/Seoul`)로 바꾼다.
코드/설정 수정 후에는 `docker compose up -d --build`. `config.json` 값만 바꿀 땐 `docker compose restart`.
