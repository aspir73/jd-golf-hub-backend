// 3D 라운드(round3d.html) API - migrations/0010_round3d.sql.
// 코스 3D 데이터·보정값과 3D 라운드의 홀/샷 기록을 D1에 둔다. 실제 라운드(kind=real)는 같은 id의 기존 스코어 기록(KV)에도
// 홀 결과를 반영해서(applyHoleResult) 기록 탭·기존 입력 화면·리포트가 그대로 동작한다.
// 모든 쓰기는 같은 요청을 여러 번 보내도 결과가 같다(기기의 저장 대기열이 연결될 때 다시 보내므로).

import { applyHoleResult, listScores, updateScore } from './scores.js';

const ID_RE = /^[A-Za-z0-9-]{8,64}$/;
const COURSE_RE = /^[a-z0-9-]{1,32}$/;
const LIES = ['tee', 'fair', 'rough', 'woods', 'sand', 'water', 'ob', 'green'];
const SRCS = ['mark', 'gps', 'sim'];

const num = (v, lo, hi) => {
  const n = Number(v);
  return v != null && v !== '' && Number.isFinite(n) && n >= lo && n <= hi ? n : null;
};
const int = (v, lo, hi) => {
  const n = num(v, lo, hi);
  return n == null ? null : Math.round(n);
};
const bool01 = (v) => (v == null ? null : v ? 1 : 0);
const isoOr = (v, fb) => (typeof v === 'string' && !Number.isNaN(Date.parse(v)) ? new Date(v).toISOString() : fb);
const lonOk = (v) => num(v, 124, 132);
const latOk = (v) => num(v, 33, 39);
const parseJson = (s, fb) => {
  try { return s ? JSON.parse(s) : fb; } catch { return fb; }
};

function cleanTee(t) {
  if (!Array.isArray(t)) return null;
  const lon = lonOk(t[0]), lat = latOk(t[1]);
  return lon != null && lat != null ? [lon, lat] : null;
}

function cleanHazards(list) {
  if (!Array.isArray(list)) return [];
  return list.slice(0, 40).map((h) => {
    const lon = lonOk(h?.lon), lat = latOk(h?.lat), a = num(h?.a, 1, 120), b = num(h?.b, 1, 140);
    if (lon == null || lat == null || a == null) return null;
    return { k: h.k === 'water' ? 'water' : 'sand', lon, lat, a, b: b ?? a * 1.15, s: num(h?.s, -1e4, 1e4) ?? 0 };
  }).filter(Boolean);
}

/** GET /api/course3d - 3D 데이터가 있는 골프장 목록(라운드 시작 화면의 "3D로 치기" 표시용). */
export async function listCourses3d(env) {
  const [{ results }, { results: counts }] = await env.PRICE_DB.batch([
    env.PRICE_DB.prepare('SELECT id, name, club_id, aliases, sub_courses, version FROM c3d_course ORDER BY name'),
    env.PRICE_DB.prepare('SELECT course_id, idx / 9 AS sub, COUNT(*) AS n FROM c3d_hole GROUP BY course_id, idx / 9'),
  ]);
  return results.map((c) => {
    const subCourses = parseJson(c.sub_courses, []);
    // 코스별 3D 홀 수(9면 완성) - 직접 그리는 중인 코스는 9보다 적다
    const subHoles = subCourses.map((_, i) => counts.find((r) => r.course_id === c.id && r.sub === i)?.n || 0);
    return { id: c.id, name: c.name, clubId: c.club_id, aliases: parseJson(c.aliases, []), subCourses, subHoles, version: c.version };
  });
}

/** GET /api/course3d/:id - 홀 데이터 + 보정값(기본값 위에 내 값). */
export async function getCourse3d(env, id) {
  if (!COURSE_RE.test(id)) return null;
  const db = env.PRICE_DB;
  const c = await db.prepare('SELECT * FROM c3d_course WHERE id = ?').bind(id).first();
  if (!c) return null;
  const [{ results: holes }, { results: ovs }] = await Promise.all([
    db.prepare('SELECT * FROM c3d_hole WHERE course_id = ? ORDER BY idx').bind(id).all(),
    db.prepare("SELECT * FROM c3d_override WHERE course_id = ? AND owner IN ('base','me')").bind(id).all(),
  ]);
  const overrides = {};
  for (const o of ovs.sort((a, b) => (a.owner === 'base' ? -1 : 1) - (b.owner === 'base' ? -1 : 1))) {
    // 'me'가 'base'를 덮는다. 다만 base에만 있는 항목(예: 티)은 그대로 둔다
    const cur = overrides[o.idx] || {};
    const tee = parseJson(o.tee_json, null);
    overrides[o.idx] = {
      tee: o.owner === 'me' ? tee : tee ?? cur.tee ?? null,
      hazards: parseJson(o.hazards_json, []),
      updatedAt: o.updated_at,
      owner: o.owner,
    };
  }
  return {
    course: {
      id: c.id, name: c.name, clubId: c.club_id, subCourses: parseJson(c.sub_courses, []), version: c.version,
      source: c.source, license: c.license, lat0: c.lat0,
    },
    holes: holes.map((h) => ({
      idx: h.idx, sub: h.sub_course, no: h.hole_no, par: h.par, card: h.card_m,
      line: parseJson(h.line_json, []), green: parseJson(h.green_json, []), obTee: h.ob_tee_m,
    })),
    overrides,
  };
}

/** PUT /api/course3d/:id/overrides {items:[{idx, tee, hazards, updatedAt}]} - 수정 시각이 최신인 값만 남긴다. */
export async function putOverrides(env, id, body, owner = 'me') {
  if (!COURSE_RE.test(id)) throw new Error('코스 id가 올바르지 않습니다');
  const items = Array.isArray(body?.items) ? body.items.slice(0, 60) : [];
  const db = env.PRICE_DB;
  const now = new Date().toISOString();
  const stmts = [];
  for (const it of items) {
    const idx = int(it?.idx, 0, 80);
    if (idx == null) continue;
    const at = isoOr(it.updatedAt, now);
    stmts.push(db.prepare(`INSERT INTO c3d_override (course_id, idx, owner, tee_json, hazards_json, updated_at) VALUES (?,?,?,?,?,?)
      ON CONFLICT(course_id, idx, owner) DO UPDATE SET tee_json = excluded.tee_json, hazards_json = excluded.hazards_json, updated_at = excluded.updated_at
      WHERE excluded.updated_at >= c3d_override.updated_at`)
      .bind(id, idx, owner, JSON.stringify(cleanTee(it.tee)), JSON.stringify(cleanHazards(it.hazards)), at));
  }
  if (stmts.length) await db.batch(stmts);
  return { saved: stmts.length };
}

/** POST /api/course3d/:id/import - 시제품 "지정한 좌표 복사" JSON을 기본값(owner=base)으로 등록(관리자). */
export async function importBaseOverrides(env, id, list) {
  const c = await getCourse3d(env, id);
  if (!c) throw new Error('코스를 찾을 수 없습니다');
  const items = (Array.isArray(list) ? list : []).map((o) => {
    const sub = c.course.subCourses.indexOf(o?.course);
    const no = int(o?.hole, 1, 9);
    if (sub < 0 || no == null) return null;
    return {
      idx: sub * 9 + no - 1,
      tee: o.tee || null,
      hazards: (o.hazards || []).map((h, i) => ({ k: h.type, lon: h.lonlat?.[0], lat: h.lonlat?.[1], a: h.r, b: (h.r || 0) * 1.15, s: i * 7 })),
      updatedAt: new Date().toISOString(),
    };
  }).filter(Boolean);
  return putOverrides(env, id, { items }, 'base');
}

/** POST /api/round3d - 라운드 시작(기기에서 만든 id). 이미 있으면 메타만 갱신. */
export async function upsertRound(env, body) {
  const id = String(body?.id || '');
  if (!ID_RE.test(id)) throw new Error('라운드 id가 올바르지 않습니다');
  if (!COURSE_RE.test(body?.courseId || '')) throw new Error('코스 id가 올바르지 않습니다');
  const now = new Date().toISOString();
  await env.PRICE_DB.prepare(`INSERT INTO r3d_round (id, course_id, play_date, out_sub, in_sub, kind, tee, status, created_at, updated_at)
    VALUES (?,?,?,?,?,?,?,?,?,?)
    ON CONFLICT(id) DO UPDATE SET play_date = excluded.play_date, out_sub = excluded.out_sub, in_sub = excluded.in_sub, tee = excluded.tee,
      status = CASE WHEN r3d_round.status = 'done' THEN 'done' ELSE excluded.status END, updated_at = excluded.updated_at`)
    .bind(id, body.courseId, /^\d{4}-\d{2}-\d{2}$/.test(body.date || '') ? body.date : now.slice(0, 10),
      int(body.out, 0, 8), int(body.in, 0, 8), body.kind === 'practice' ? 'practice' : 'real', String(body.tee || '').slice(0, 20) || null,
      body.status === 'done' ? 'done' : 'in_progress', isoOr(body.createdAt, now), now)
    .run();
  return { id };
}

function cleanShot(s, i) {
  return {
    n: i + 1,
    club: typeof s?.c === 'string' ? s.c.slice(0, 6) : null,
    lon: lonOk(s?.lon), lat: latOk(s?.lat), lie: LIES.includes(s?.l) ? s.l : null,
    rlon: lonOk(s?.rlon), rlat: latOk(s?.rlat), rlie: LIES.includes(s?.rl) ? s.rl : null,
    pen: int(s?.pen, 0, 3) ?? 0, d: num(s?.d, 0, 700), src: SRCS.includes(s?.src) ? s.src : null, acc: num(s?.acc, 0, 5000),
    at: isoOr(s?.t, null),
  };
}

/** 기존 스코어 기록에 넣을 홀 값 - 클라이언트가 계산해 보낸 값을 범위만 확인한다. */
function cleanKvPatch(k) {
  if (!k || typeof k !== 'object') return null;
  const score = int(k.score, 1, 20);
  if (score == null) return null;
  return {
    score,
    putts: int(k.putts, 0, 9),
    shots: int(k.shots, 0, 20),
    penalty: int(k.penalty, 0, 10) ?? 0,
    fairwayHit: k.fairwayHit == null ? null : !!k.fairwayHit,
    greenHit: k.greenHit == null ? null : !!k.greenHit,
    teeShot: ['fairway', 'rough', 'waste', 'bunker', 'hazard', 'ob'].includes(k.teeShot) ? k.teeShot : null,
    missDir: ['left', 'right', 'unknown'].includes(k.missDir) ? k.missDir : null,
    at: isoOr(k.at, null),
  };
}

/** PUT /api/round3d/:id/holes/:seq - 홀 하나의 샷과 결과를 통째로 저장(여러 번 보내도 같은 결과).
 * body: { courseId, kind, out, in, date, courseIdx, par, done:{s,putts,fir,gir,pen}|null, input, shots:[...], state, kv, updatedAt } */
export async function putHole(env, id, seq, body) {
  if (!ID_RE.test(id)) throw new Error('라운드 id가 올바르지 않습니다');
  const no = int(seq, 1, 18);
  if (no == null) throw new Error('홀 번호가 올바르지 않습니다');
  const db = env.PRICE_DB;
  const now = new Date().toISOString();
  const at = isoOr(body?.updatedAt, now);

  // 라운드 시작 요청보다 홀 저장이 먼저 도착해도(대기열 순서가 꼬여도) 기록이 남도록 라운드 행을 만들어 둔다
  let round = await db.prepare('SELECT * FROM r3d_round WHERE id = ?').bind(id).first();
  if (!round) {
    await upsertRound(env, { id, courseId: body?.courseId, kind: body?.kind, out: body?.out, in: body?.in, date: body?.date });
    round = await db.prepare('SELECT * FROM r3d_round WHERE id = ?').bind(id).first();
  }

  const prev = await db.prepare('SELECT updated_at FROM r3d_hole WHERE round_id = ? AND seq = ?').bind(id, no).first();
  if (prev?.updated_at && prev.updated_at > at) return { seq: no, stale: true }; // 더 최신 기록이 이미 있음

  const d = body?.done && typeof body.done === 'object' ? body.done : null;
  const shots = (Array.isArray(body?.shots) ? body.shots.slice(0, 30) : []).map(cleanShot);
  const state = body?.state && typeof body.state === 'object' ? JSON.stringify(body.state).slice(0, 20000) : null;
  const stmts = [
    db.prepare(`INSERT OR REPLACE INTO r3d_hole (round_id, seq, course_idx, par, strokes, putts, penalty, fir, gir, input, state_json, updated_at)
      VALUES (?,?,?,?,?,?,?,?,?,?,?,?)`).bind(
      id, no, int(body?.courseIdx, 0, 80), int(body?.par, 3, 6),
      d ? int(d.s, 1, 20) : null, d ? int(d.putts, 0, 9) : null, d ? int(d.pen, 0, 10) : null,
      d ? bool01(d.fir) : null, d ? bool01(d.gir) : null, body?.input === 'score' ? 'score' : 'shots', state, at,
    ),
    db.prepare('DELETE FROM r3d_shot WHERE round_id = ? AND seq = ?').bind(id, no),
    ...shots.map((s) => db.prepare(`INSERT INTO r3d_shot (round_id, seq, n, club, lon, lat, lie, rest_lon, rest_lat, rest_lie, penalty, dist_m, src, gps_acc, at)
      VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)`).bind(id, no, s.n, s.club, s.lon, s.lat, s.lie, s.rlon, s.rlat, s.rlie, s.pen, s.d, s.src, s.acc, s.at)),
    db.prepare('UPDATE r3d_round SET updated_at = ? WHERE id = ?').bind(now, id),
  ];
  await db.batch(stmts);

  let score = null;
  if (round?.kind === 'real') {
    // 기존 스코어 기록(같은 id)에 결과만 반영 - 홀이 끝나지 않았으면 그 홀 결과를 비운다
    score = await applyHoleResult(env, id, no, d ? cleanKvPatch(body.kv) : null);
  }
  return { seq: no, linked: !!score };
}

/** POST /api/round3d/:id/finish - 라운드 종료. 실제 라운드는 기존 기록도 완료로 바꾼다. */
export async function finishRound(env, id) {
  if (!ID_RE.test(id)) throw new Error('라운드 id가 올바르지 않습니다');
  const round = await env.PRICE_DB.prepare('SELECT kind FROM r3d_round WHERE id = ?').bind(id).first();
  await env.PRICE_DB.prepare("UPDATE r3d_round SET status = 'done', updated_at = ? WHERE id = ?").bind(new Date().toISOString(), id).run();
  // 홀 기록은 그대로 두고 상태만 완료로(완료 저장 때 그 시간대 날씨도 붙는다)
  if (round?.kind === 'real') await updateScore(env, id, { status: 'done' });
  return { id, status: 'done' };
}

/** GET /api/round3d/:id - 이어 하기, 결과 보기. 실제 라운드는 기존 스코어 기록도 같이 준다(기존 화면에서 고친 값 맞추기). */
export async function getRound(env, id) {
  if (!ID_RE.test(id)) return null;
  const db = env.PRICE_DB;
  const round = await db.prepare('SELECT * FROM r3d_round WHERE id = ?').bind(id).first();
  const [{ results: holes }, { results: shots }] = await Promise.all([
    db.prepare('SELECT * FROM r3d_hole WHERE round_id = ? ORDER BY seq').bind(id).all(),
    db.prepare('SELECT * FROM r3d_shot WHERE round_id = ? ORDER BY seq, n').bind(id).all(),
  ]);
  const scores = await listScores(env);
  const score = scores.find((s) => s.id === id) || null;
  if (!round && !score) return null;
  return {
    round,
    holes: holes.map((h) => ({ ...h, state: parseJson(h.state_json, null), state_json: undefined, shots: shots.filter((s) => s.seq === h.seq) })),
    score,
  };
}

/** GET /api/round3d?kind=practice - 연습 라운드 목록(기록 탭에서 따로 보여주기용, 통계 제외). */
export async function listRounds(env, kind) {
  const { results } = await env.PRICE_DB.prepare(`SELECT r.*, (SELECT COUNT(*) FROM r3d_hole h WHERE h.round_id = r.id AND h.strokes IS NOT NULL) AS holes_done,
      (SELECT SUM(h.strokes) FROM r3d_hole h WHERE h.round_id = r.id) AS strokes
    FROM r3d_round r WHERE r.kind = ? ORDER BY r.play_date DESC, r.updated_at DESC LIMIT 50`).bind(kind === 'real' ? 'real' : 'practice').all();
  return results;
}
