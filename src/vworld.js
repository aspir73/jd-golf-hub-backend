// 브이월드(국토교통부 공간정보 오픈플랫폼) 위성 지도.
// 브이월드는 Cloudflare 서버에서 오는 요청을 받지 않아서(연결 거부 → 520) 타일을 Worker가 대신 받아 줄 수 없다.
// 그래서 타일은 폰 브라우저가 브이월드에서 직접 받고, 서버는 인증키만 내준다.
// 키는 https://golf.lifedeck.dev 도메인으로 등록돼 있어 브이월드가 그 주소(Referer)에서 온 타일 요청만 받는다.
// 그래도 다른 사이트에서 키를 쉽게 긁어가지 않도록, 그 주소에서 온 요청(Origin)에만 키를 준다.

export const VWORLD_APP_ORIGIN = 'https://golf.lifedeck.dev';

/** GET /api/vworld/key → { key } (golf.lifedeck.dev에서 연 앱에만). 키가 없거나 다른 주소면 null. */
export function vworldKeyFor(env, request) {
  const origin = request.headers.get('Origin') || '';
  const referer = request.headers.get('Referer') || '';
  const fromApp = origin === VWORLD_APP_ORIGIN || referer.startsWith(`${VWORLD_APP_ORIGIN}/`);
  // 터미널에 붙여 넣을 때 앞뒤 공백이 섞여 들어갈 수 있다(실제로 앞에 공백이 들어가 404가 났다)
  const key = (env.VWORLD_API_KEY || '').trim();
  if (!fromApp || !key) return null;
  return key;
}
