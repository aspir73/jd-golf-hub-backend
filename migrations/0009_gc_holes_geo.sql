-- 홀별 티·그린 좌표(WGS84). 스코어 입력의 "내 위치로 거리 재기"에 쓴다. 값이 없으면 NULL(해당 홀은 기능 꺼짐).
-- 데이터 출처: OpenStreetMap contributors (ODbL) - scripts/build_hole_geo_sql.py → data/gc_hole_geo_seed.sql
-- 적용: wrangler d1 execute PRICE_DB --remote --file=migrations/0009_gc_holes_geo.sql
ALTER TABLE gc_holes ADD COLUMN tee_lat REAL;
ALTER TABLE gc_holes ADD COLUMN tee_lon REAL;
ALTER TABLE gc_holes ADD COLUMN green_lat REAL;
ALTER TABLE gc_holes ADD COLUMN green_lon REAL;
