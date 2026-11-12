const headers = {'Content-Type': 'application/json', 'Cache-Control': 'no-store'};
const reply = (data, status = 200) => new Response(JSON.stringify(data), {status, headers});
export function validRecord(x) {
  return x?.schema_version === 2 && typeof x.revision === 'string' &&
    Number.isFinite(Date.parse(x.generated_at)) && typeof x.host?.state === 'string' &&
    Array.isArray(x.tasks) && Array.isArray(x.operators) && Number.isInteger(x.transitions?.total);
}
export async function handle(request, env, assets) {
  const path = new URL(request.url).pathname;
  if (path === '/api/status' || path === '/status.json') {
    if (request.method === 'PUT') {
      // The Site audience protects reads. A separate secret restricts writes,
      // including writes from signed-in workspace visitors.
      // This Site's regional secret store exposes an asynchronous SECRET_ binding.
      const writeToken = env.SECRET_STATUS_WRITE_TOKEN
        ? await env.SECRET_STATUS_WRITE_TOKEN.get() : env.STATUS_WRITE_TOKEN;
      if (!writeToken || request.headers.get('Authorization') !== 'Bearer ' + writeToken)
        return reply({error: 'Unauthorized'}, 401);
      if (Number(request.headers.get('Content-Length')) > 262144) return reply({error: 'Too large'}, 413);
      const body = await request.text();
      if (new TextEncoder().encode(body).length > 262144) return reply({error: 'Too large'}, 413);
      let data;
      try { data = JSON.parse(body); } catch { return reply({error: 'Invalid JSON'}, 400); }
      if (!validRecord(data) || Date.parse(data.generated_at) > Date.now() + 60000 ||
          Date.parse(data.generated_at) < Date.now() - 600000) return reply({error: 'Invalid record'}, 400);
      const previous = await env.STATUS_STORE.get('status.json');
      if (previous && Date.parse(JSON.parse(await previous.text()).generated_at) >= Date.parse(data.generated_at))
        return reply({error: 'Out of order'}, 409);
      await env.STATUS_STORE.put('status.json', body, {httpMetadata: {contentType: 'application/json'}});
      return reply({revision: data.revision});
    }
    if (request.method !== 'GET') return reply({error: 'Method not allowed'}, 405);
    const stored = await env.STATUS_STORE.get('status.json');
    return new Response(stored ? await stored.text() : assets['/status.json'].body, {headers});
  }
  if (request.method !== 'GET') return reply({error: 'Method not allowed'}, 405);
  const asset = assets[path === '/' ? '/index.html' : path];
  if (!asset) return new Response('Not found', {status: 404});
  return new Response(asset.body, {headers: {'Content-Type': asset.type, 'Cache-Control': 'no-cache'}});
}
