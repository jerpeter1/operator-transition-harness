const headers = {'Content-Type': 'application/json', 'Cache-Control': 'no-store'};
const reply = (data, status = 200) => new Response(JSON.stringify(data), {status, headers});
const coverageOperators = ['GitOps', 'LVMS', 'Virtualization', 'Local Storage', 'SR-IOV'];
const string = (value, name) => {
  if (typeof value !== 'string' || !value.trim()) throw new Error(`Invalid ${name}`);
  return value;
};
const array = (value, name, nonempty = false) => {
  if (!Array.isArray(value) || (nonempty && value.length === 0)) throw new Error(`Invalid ${name}`);
  return value;
};
const object = (value, name) => {
  if (typeof value !== 'object' || value === null || Array.isArray(value)) throw new Error(`Invalid ${name}`);
  return value;
};
export function validReportUrl(value) {
  if (typeof value !== 'string' || value.length > 2048) return false;
  let url;
  try { url = new URL(value); } catch { return false; }
  return url.protocol === 'https:' && !url.username && !url.password &&
    url.hostname === 'github.com' &&
    url.pathname.startsWith('/jerpeter1/operator-transition-harness/');
}
const validReviewUrl = value => {
  if (value === '/demo/index.html') return true;
  if (typeof value !== 'string' || value.length > 2048) return false;
  const github = 'https://github.com/jerpeter1/operator-transition-harness/pull/';
  const jira = 'https://redhat.atlassian.net/browse/OCPEDGE-';
  if (value.startsWith(github)) {
    const number = value.slice(github.length);
    return /^\d+$/.test(number) && Number(number) > 0 && !value.includes('?') && !value.includes('#');
  }
  if (value.startsWith(jira)) {
    const number = value.slice(jira.length);
    return /^\d+$/.test(number) && Number(number) > 0 && !value.includes('?') && !value.includes('#');
  }
  return false;
};
const canonical = value => {
  if (Array.isArray(value)) return '[' + value.map(canonical).join(',') + ']';
  if (value !== null && typeof value === 'object') {
    return '{' + Object.keys(value).sort().map(key =>
      JSON.stringify(key) + ':' + canonical(value[key])).join(',') + '}';
  }
  return JSON.stringify(value);
};
export function validRecord(x) {
  const base = x?.schema_version === 2 && typeof x.revision === 'string' &&
    Number.isFinite(Date.parse(x.generated_at)) && typeof x.host?.state === 'string' &&
    Array.isArray(x.tasks) && Array.isArray(x.operators) && Number.isInteger(x.transitions?.total);
  if (!base) return false;
  if (x.latest_qualification === undefined) return true;
  return typeof x.latest_qualification === 'object' && x.latest_qualification !== null &&
    validReportUrl(x.latest_qualification.report_url);
}
export function validReview(x) {
  try {
    const review = object(x, 'review');
    if (review.schema !== 'team-review-v1') throw new Error('Invalid review schema');
    if (!Number.isInteger(review.revision) || review.revision <= 0) throw new Error('Invalid review revision');
    if (!Number.isFinite(Date.parse(string(review.reviewed_at, 'reviewed_at')))) throw new Error('Invalid reviewed_at');
    if (!Number.isFinite(Date.parse(string(review.published_at, 'published_at')))) throw new Error('Invalid published_at');
    for (const field of ['purpose', 'status', 'now', 'next', 'decision']) string(review[field], field);
    for (const field of ['blocked', 'limitations']) {
      const values = array(review[field], field, field === 'limitations');
      for (const value of values) string(value, `${field} item`);
    }
    const provenance = object(review.provenance, 'provenance');
    for (const field of ['source_revision', 'plan']) string(provenance[field], `provenance.${field}`);
    if (!validReviewUrl(provenance.source_pr)) throw new Error('Invalid provenance URL');
    const coverage = array(review.coverage, 'coverage', true);
    if (coverage.length !== 5) throw new Error('Invalid coverage count');
    const operators = coverage.map(row => {
      const item = object(row, 'coverage row');
      const operator = string(item.operator, 'coverage operator');
      for (const field of ['implementation', 'offline_integration', 'live_observation', 'observed_at',
        'transition_qualification', 'evidence_completeness', 'next_gap']) {
        string(item[field], `coverage.${field}`);
      }
      if (!validReviewUrl(item.url)) throw new Error('Invalid coverage URL');
      return operator;
    });
    if (new Set(coverageOperators).size !== new Set(operators).size ||
        coverageOperators.some(operator => !operators.includes(operator))) throw new Error('Invalid coverage operators');
    for (const run of array(review.runs, 'runs', true)) {
      const item = object(run, 'run');
      for (const field of ['id', 'time_precision', 'kind', 'result', 'scope',
        'interventions', 'evidence_completeness', 'limitations']) string(item[field], `run.${field}`);
      if (item.observed_at !== null && !Number.isFinite(Date.parse(item.observed_at))) throw new Error('Invalid run observed_at');
      if (!validReviewUrl(item.url)) throw new Error('Invalid run URL');
    }
    const milestones = array(review.milestones, 'milestones', true);
    if (milestones.length > 10) throw new Error('Invalid milestone count');
    for (const item of milestones) {
      const milestone = object(item, 'milestone');
      for (const field of ['date', 'title', 'scope']) string(milestone[field], `milestone.${field}`);
      if (!validReviewUrl(milestone.url)) throw new Error('Invalid milestone URL');
    }
    const demo = object(review.demo, 'demo');
    for (const field of ['url', 'kind', 'source_revision', 'last_evidence_date', 'command']) string(demo[field], `demo.${field}`);
    if (!validReviewUrl(demo.url) || !validReviewUrl(demo.source_url)) throw new Error('Invalid demo URL');
    const feedback = object(review.feedback, 'feedback');
    if (!validReviewUrl(feedback.url)) throw new Error('Invalid feedback URL');
    string(feedback.audience, 'feedback.audience');
    for (const field of ['questions', 'fields']) {
      const values = array(feedback[field], `feedback.${field}`, true);
      for (const value of values) string(value, `feedback.${field} item`);
    }
    array(feedback.received, 'feedback.received');
    for (const item of array(review.history, 'history', true)) {
      const history = object(item, 'history item');
      string(history.title, 'history.title');
      string(history.detail, 'history.detail');
      if (!validReviewUrl(history.url)) throw new Error('Invalid history URL');
    }
    return true;
  } catch {
    return false;
  }
}
async function storedRecord(env) {
  const stored = await env.STATUS_STORE.get('status.json');
  return stored === null ? null : JSON.parse(await stored.text());
}
function effectiveReview(assets, status) {
  let bundled = null;
  try {
    bundled = JSON.parse(assets['/review.json']?.body ?? 'null');
  } catch {
    bundled = null;
  }
  let stored = status?.review ?? null;
  if (bundled !== null && !validReview(bundled)) throw new Error('Invalid bundled review');
  if (stored !== null && !validReview(stored)) throw new Error('Invalid stored review');
  if (bundled === null) return stored;
  if (stored === null) return bundled;
  if (bundled.revision === stored.revision) {
    if (canonical(bundled) !== canonical(stored)) throw new Error('Review revision content mismatch');
    return bundled;
  }
  return bundled.revision > stored.revision ? bundled : stored;
}
function overlayStatus(status, assets) {
  const result = {...status};
  const review = effectiveReview(assets, status);
  if (review === null) delete result.review;
  else result.review = review;
  return result;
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
      const previous = await storedRecord(env);
      let review;
      try { review = effectiveReview(assets, previous); }
      catch (error) { return reply({error: error.message}, 409); }
      if (review !== null) {
        const allowed = new Set(['schema_version', 'revision', 'generated_at', 'mode', 'review',
          'host', 'automatic', 'lvms', 'lvms_unavailable', 'active_attempt', 'tasks', 'jira',
          'operators', 'transitions']);
        if (Object.keys(data).some(key => !allowed.has(key)))
          return reply({error: 'Unexpected status fields'}, 400);
        if (data.review === undefined) return reply({error: 'Review required'}, 409);
        if (!validReview(data.review) || canonical(data.review) !== canonical(review))
          return reply({error: 'Review mismatch'}, 409);
      } else if (data.review !== undefined && !validReview(data.review)) {
        return reply({error: 'Invalid review'}, 400);
      }
      if (previous && Date.parse(previous.generated_at) >= Date.parse(data.generated_at))
        return reply({error: 'Out of order'}, 409);
      await env.STATUS_STORE.put('status.json', JSON.stringify(data), {httpMetadata: {contentType: 'application/json'}});
      return reply({revision: data.revision});
    }
    if (request.method !== 'GET') return reply({error: 'Method not allowed'}, 405);
    try {
      const status = (await storedRecord(env)) ?? JSON.parse(assets['/status.json'].body);
      return new Response(JSON.stringify(overlayStatus(status, assets)), {headers});
    } catch (error) {
      return reply({error: error.message}, 500);
    }
  }
  if (path === '/review.json') {
    if (request.method !== 'GET') return reply({error: 'Method not allowed'}, 405);
    try {
      const review = effectiveReview(assets, await storedRecord(env));
      if (review === null) return new Response('Not found', {status: 404});
      return new Response(JSON.stringify(review), {headers});
    } catch (error) {
      return reply({error: error.message}, 500);
    }
  }
  if (request.method !== 'GET') return reply({error: 'Method not allowed'}, 405);
  const asset = assets[path === '/' ? '/index.html' : path];
  if (!asset) return new Response('Not found', {status: 404});
  return new Response(asset.body, {headers: {'Content-Type': asset.type, 'Cache-Control': 'no-cache'}});
}
