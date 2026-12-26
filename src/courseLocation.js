// 골프장 위성보기용 위치. 정확한 순서대로:
// 1) 전국 코스DB 홀 좌표(gc_holes 티·그린, OSM) - 코스 전체가 화면에 들어오게 범위(bounds)와 홀 위치를 준다
// 2) 전국 코스DB 주소(gc_clubs.address) → 카카오 주소 검색 좌표
// 3) 예전 방식(MY골프장 좌표 → 좌표 캐시 → 카카오 장소 검색) - 이웃 골프장과 헷갈릴 수 있다
import { getCourseInfoByName } from './courseInfo.js';
import { getCourseHoleDbByName } from './courseHoleDb.js';
import { geocodeAddress } from './kakao.js';
import { resolveCourseCoords } from './roundWeather.js';

const median = (xs) => { const s = [...xs].sort((a, b) => a - b); return s[Math.floor(s.length / 2)]; };
// 대략적인 거리(km) - 이상치 거르기용이라 평면 근사로 충분
const kmBetween = (a, b) => Math.hypot((a.lat - b.lat) * 111, (a.lon - b.lon) * 111 * Math.cos((a.lat * Math.PI) / 180));

export async function resolveCourseLocation(env, courseName) {
  const own = await getCourseInfoByName(env, courseName).catch(() => null);
  const db = await getCourseHoleDbByName(env, own?.courseName || courseName);
  const address = db?.club?.address || db?.address || '';

  if (db) {
    const holes = [];
    for (const sc of db.subCourses || []) {
      for (const h of sc.holes || []) {
        if (h.geo?.green) holes.push({ course: sc.name, no: h.no, par: h.par, tee: h.geo.tee || null, green: h.geo.green });
      }
    }
    if (holes.length >= 3) {
      // 홀 좌표 중 잘못 매칭돼 멀리 떨어진 점(코스 중심에서 3km 넘게)은 뺀다
      const mid = { lat: median(holes.map((h) => h.green.lat)), lon: median(holes.map((h) => h.green.lon)) };
      const ok = holes.filter((h) => kmBetween(h.green, mid) <= 3 && (!h.tee || kmBetween(h.tee, mid) <= 3));
      const pts = ok.flatMap((h) => [h.green, ...(h.tee ? [h.tee] : [])]);
      if (ok.length >= 3) {
        const lats = pts.map((p) => p.lat), lons = pts.map((p) => p.lon);
        const bounds = [[Math.min(...lats), Math.min(...lons)], [Math.max(...lats), Math.max(...lons)]];
        const clubhouse = address ? await geocodeAddress(env, address).catch(() => null) : null;
        return {
          source: 'holes',
          coords: { lat: (bounds[0][0] + bounds[1][0]) / 2, lon: (bounds[0][1] + bounds[1][1]) / 2 },
          bounds,
          holes: ok,
          clubhouse: clubhouse && kmBetween(clubhouse, mid) <= 3 ? clubhouse : null,
          address,
        };
      }
    }
    if (address) {
      const c = await geocodeAddress(env, address).catch(() => null);
      if (c) return { source: 'address', coords: c, address };
    }
  }
  const c = await resolveCourseCoords(env, courseName).catch(() => null);
  return c ? { source: 'place', coords: c, address } : { source: null, coords: null, address };
}
