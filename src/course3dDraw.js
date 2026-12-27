// 3D 홀 직접 그리기 - OSM에 홀 데이터가 없는 골프장(춘천 베어크리크 등)을 위성지도에서 티→(꺾이는 곳)→그린을 찍어 만든다.
// 위성보기 화면(index.html)의 "3D 홀 그리기"가 쓴다. 저장한 홀은 스크립트로 만든 홀과 같은 c3d_hole 행이 되어
// 3D 라운드 화면에서 그대로 쓴다. 고도는 Mapzen Terrain Tiles(AWS 공개 terrarium PNG)를 Worker에서 직접 읽는다.

import { findClubId, getCourseHoleDbByClubId } from './courseHoleDb.js';

const COURSE_RE = /^[a-z0-9-]{1,32}$/;
const DRAW_SOURCE = 'JD Golf 직접 그림(브이월드 위성), 고도 Mapzen Terrain Tiles, 파·거리 전국 코스DB';
const norm = (s) => String(s || '').toLowerCase().replace(/[\s()·]/g, '');
const stripParen = (s) => String(s || '').replace(/\([^)]*\)/g, '').replace(/\s+/g, ' ').trim();
const parseJson = (s, fb) => { try { return s ? JSON.parse(s) : fb; } catch { return fb; } };
const hav = (a, b) => {
  const r = Math.PI / 180, x = Math.sin((b[1] - a[1]) * r / 2) ** 2 + Math.cos(a[1] * r) * Math.cos(b[1] * r) * Math.sin((b[0] - a[0]) * r / 2) ** 2;
  return 12742000 * Math.asin(Math.sqrt(x));
};

/* ---------- 고도: terrarium PNG(8bit RGB) 디코딩 ---------- */
async function inflate(u8) {
  const stream = new Blob([u8]).stream().pipeThrough(new DecompressionStream('deflate'));
  return new Uint8Array(await new Response(stream).arrayBuffer());
}

async function decodePng(buf) {
  const dv = new DataView(buf.buffer, buf.byteOffset, buf.byteLength);
  let p = 8, w = 0, h = 0, ct = 0;
  const parts = [];
  while (p < buf.length) {
    const len = dv.getUint32(p), type = String.fromCharCode(...buf.subarray(p + 4, p + 8));
    if (type === 'IHDR') { w = dv.getUint32(p + 8); h = dv.getUint32(p + 12); ct = buf[p + 17]; }
    else if (type === 'IDAT') parts.push(buf.subarray(p + 8, p + 8 + len));
    else if (type === 'IEND') break;
    p += 12 + len;
  }
  const bpp = ct === 6 ? 4 : 3;
  const all = new Uint8Array(parts.reduce((t, x) => t + x.length, 0));
  let o = 0;
  for (const x of parts) { all.set(x, o); o += x.length; }
  const raw = await inflate(all), stride = w * bpp, out = new Uint8Array(stride * h);
  for (let y = 0; y < h; y++) {
    const f = raw[y * (stride + 1)], src = raw.subarray(y * (stride + 1) + 1, (y + 1) * (stride + 1)), row = y * stride;
    for (let i = 0; i < stride; i++) {
      const a = i >= bpp ? out[row + i - bpp] : 0, b = y ? out[row - stride + i] : 0, c = y && i >= bpp ? out[row - stride + i - bpp] : 0;
      let v = src[i];
      if (f === 1) v += a;
      else if (f === 2) v += b;
      else if (f === 3) v += (a + b) >> 1;
      else if (f === 4) { const pp = a + b - c, pa = Math.abs(pp - a), pb = Math.abs(pp - b), pc = Math.abs(pp - c); v += pa <= pb && pa <= pc ? a : pb <= pc ? b : c; }
      out[row + i] = v & 255;
    }
  }
  return { w, bpp, px: out };
}

export function elevSampler() {
  const Z = 15, tiles = new Map();
  const tile = async (x, y) => {
    const k = `${x}/${y}`;
    if (!tiles.has(k)) {
      tiles.set(k, (async () => {
        const res = await fetch(`https://s3.amazonaws.com/elevation-tiles-prod/terrarium/${Z}/${x}/${y}.png`, { cf: { cacheTtl: 86400 * 30 } });
        if (!res.ok) throw new Error('고도 타일을 받지 못했습니다');
        return decodePng(new Uint8Array(await res.arrayBuffer()));
      })());
    }
    return tiles.get(k);
  };
  const px = async (X, Y) => {
    const t = await tile(Math.floor(X / 256), Math.floor(Y / 256)), i = ((Y % 256) * t.w + (X % 256)) * t.bpp;
    return t.px[i] * 256 + t.px[i + 1] + t.px[i + 2] / 256 - 32768;
  };
  return async (lon, lat) => {
    const n = 2 ** Z * 256, X = (lon + 180) / 360 * n - 0.5, lr = lat * Math.PI / 180;
    const Y = (1 - Math.log(Math.tan(lr) + 1 / Math.cos(lr)) / Math.PI) / 2 * n - 0.5;
    const x0 = Math.floor(X), y0 = Math.floor(Y), fx = X - x0, fy = Y - y0;
    const [a, b, c, d] = await Promise.all([px(x0, y0), px(x0 + 1, y0), px(x0, y0 + 1), px(x0 + 1, y0 + 1)]);
    return (a * (1 - fx) + b * fx) * (1 - fy) + (c * (1 - fx) + d * fx) * fy;
  };
}

/* ---------- 코스 ---------- */
/** 코스DB의 9홀 코스 목록(이름·홀별 파·거리). 3D 코스 번호와는 이름으로 맞춘다. */
function dbNines(db) {
  return (db?.subCourses || []).filter((sc) => sc.holes.length === 9)
    .map((sc) => ({ name: sc.name, holes: sc.holes.map((h) => ({ no: h.no, par: h.par, card: h.whiteM ?? h.baseM ?? null })) }));
}

async function courseState(env, id) {
  const c = await env.PRICE_DB.prepare('SELECT * FROM c3d_course WHERE id = ?').bind(id).first();
  if (!c) return null;
  const { results } = await env.PRICE_DB.prepare('SELECT idx, line_json FROM c3d_hole WHERE course_id = ? ORDER BY idx').bind(id).all();
  const db = c.club_id ? await getCourseHoleDbByClubId(env, c.club_id) : null;
  const nines = dbNines(db);
  const subs = parseJson(c.sub_courses, []);
  return {
    course: { id: c.id, name: c.name, clubId: c.club_id, subCourses: subs },
    subs: subs.map((name, si) => {
      const d = nines.find((n) => n.name === name);
      return {
        name,
        holes: Array.from({ length: 9 }, (_, k) => {
          const h = d?.holes.find((x) => x.no === k + 1);
          const row = results.find((r) => r.idx === si * 9 + k);
          return { idx: si * 9 + k, no: k + 1, par: h?.par ?? null, card: h?.card ?? null, line: row ? parseJson(row.line_json, []).map((q) => [q[0], q[1]]) : null };
        }),
      };
    }),
  };
}

/** POST /api/course3d/draft {courseName, officialName} - 그리기 시작. 3D 코스가 없으면 코스DB로 만들고, 있으면 코스DB에만 있는 9홀 코스를 뒤에 붙인다
 * (기존 홀 번호 idx = 코스순서×9 + 홀-1 이 바뀌지 않게 항상 뒤에 붙임). 응답: 코스·코스별 홀(파·거리·그린 선). */
export async function draftCourse3d(env, body) {
  // courseName = 앱에서 쓰는 이름(즐겨찾기 등, 라운드 시작 화면 연결용 별칭이 된다), officialName = 코스DB 공식명(찾기 보조)
  const courseName = String(body?.courseName || body?.officialName || '').trim();
  const officialName = String(body?.officialName || '').trim();
  const clubId = (courseName && await findClubId(env, courseName)) || (officialName && await findClubId(env, officialName)) || null;
  if (!clubId) throw new Error('전국 코스DB에서 이 골프장을 찾지 못했습니다');
  const db = await getCourseHoleDbByClubId(env, clubId);
  const nines = dbNines(db);
  if (!nines.length) throw new Error('코스DB에 9홀 코스 정보가 없습니다');
  const found = await env.PRICE_DB.prepare('SELECT id, sub_courses, aliases FROM c3d_course WHERE club_id = ?').bind(clubId).first();
  const now = new Date().toISOString();
  if (!found) {
    const id = clubId.toLowerCase();
    const aliases = [...new Set([courseName, stripParen(db.courseName), db.club?.requestName].map(norm).filter((a) => a.length >= 3))];
    await env.PRICE_DB.prepare(`INSERT INTO c3d_course (id, name, club_id, aliases, sub_courses, version, source, license, lat0, updated_at)
      VALUES (?,?,?,?,?,1,?,?,NULL,?)`)
      .bind(id, stripParen(db.courseName), clubId, JSON.stringify(aliases), JSON.stringify(nines.map((n) => n.name)), DRAW_SOURCE, 'ODbL·공공데이터', now).run();
    return courseState(env, id);
  }
  const subs = parseJson(found.sub_courses, []);
  const add = nines.map((n) => n.name).filter((n) => !subs.includes(n));
  const aliases = parseJson(found.aliases, []);
  const na = norm(courseName);
  if (add.length || (na.length >= 3 && !aliases.includes(na))) {
    await env.PRICE_DB.prepare('UPDATE c3d_course SET sub_courses = ?, aliases = ?, updated_at = ? WHERE id = ?')
      .bind(JSON.stringify([...subs, ...add]), JSON.stringify(na.length >= 3 && !aliases.includes(na) ? [...aliases, na] : aliases), now, found.id).run();
  }
  return courseState(env, found.id);
}

/** PUT /api/course3d/:id/holes/:idx {points:[[lon,lat], ...]} - 첫 점 = 티, 마지막 점 = 그린 가운데. 파·거리는 코스DB 값. */
export async function putDrawnHole(env, id, idx, body) {
  if (!COURSE_RE.test(id)) throw new Error('코스 id가 올바르지 않습니다');
  const st = await courseState(env, id);
  if (!st) throw new Error('3D 코스가 없습니다');
  const si = Math.floor(idx / 9), sub = st.subs[si];
  if (!sub) throw new Error('홀 번호가 올바르지 않습니다');
  const hole = sub.holes[idx % 9];
  const pts = (Array.isArray(body?.points) ? body.points : []).map((q) => [Number(q?.[0]), Number(q?.[1])])
    .filter(([lon, lat]) => lon >= 124 && lon <= 132 && lat >= 33 && lat <= 39);
  if (pts.length < 2 || pts.length > 12) throw new Error('티와 그린을 포함해 2~12개 점을 찍어 주세요');
  let L = 0;
  for (let i = 1; i < pts.length; i++) L += hav(pts[i - 1], pts[i]);
  if (L < 50 || L > 800) throw new Error(`홀 길이가 ${Math.round(L)}m라 저장하지 않았습니다(50~800m)`);
  // 35m 간격으로 점을 채우고 고도를 붙인다
  const dense = [pts[0]];
  for (let i = 1; i < pts.length; i++) {
    const n = Math.max(1, Math.round(hav(pts[i - 1], pts[i]) / 35));
    for (let k = 1; k <= n; k++) dense.push([pts[i - 1][0] + (pts[i][0] - pts[i - 1][0]) * k / n, pts[i - 1][1] + (pts[i][1] - pts[i - 1][1]) * k / n]);
  }
  const elev = elevSampler();
  const line = await Promise.all(dense.map(async ([lon, lat]) => [+lon.toFixed(6), +lat.toFixed(6), Math.round(await elev(lon, lat))]));
  const g = pts[pts.length - 1];
  await env.PRICE_DB.batch([
    env.PRICE_DB.prepare(`INSERT OR REPLACE INTO c3d_hole (course_id, idx, sub_course, hole_no, par, card_m, line_json, green_json, ob_tee_m)
      VALUES (?,?,?,?,?,?,?,?,NULL)`)
      .bind(id, idx, sub.name, hole.no, hole.par ?? 4, hole.card, JSON.stringify(line), JSON.stringify([+g[0].toFixed(6), +g[1].toFixed(6), 14, 12])),
    env.PRICE_DB.prepare('UPDATE c3d_course SET updated_at = ? WHERE id = ?').bind(new Date().toISOString(), id),
  ]);
  return { saved: true, idx, length: Math.round(L), card: hole.card, par: hole.par };
}

/** DELETE /api/course3d/:id/holes/:idx - 그린 홀 지우기 */
export async function deleteDrawnHole(env, id, idx) {
  if (!COURSE_RE.test(id)) throw new Error('코스 id가 올바르지 않습니다');
  const r = await env.PRICE_DB.prepare('DELETE FROM c3d_hole WHERE course_id = ? AND idx = ?').bind(id, idx).run();
  return { deleted: r.meta?.changes > 0 };
}

/** GET /api/course3d/:id/draw - 그리기 화면용 상태(코스별 홀 파·거리·그린 선) */
export async function drawState(env, id) {
  if (!COURSE_RE.test(id)) return null;
  const st = await courseState(env, id);
  if (!st) return null;
  return { course: st.course, subs: st.subs };
}
