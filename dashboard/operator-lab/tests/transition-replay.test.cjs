const test = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const path = require('node:path');

const root = path.resolve(__dirname, '..');
const replayDir = path.join(root, 'dist/transition-replay');
const replayHtml = fs.readFileSync(path.join(replayDir, 'index.html'), 'utf8');
const replaySource = fs.readFileSync(path.join(replayDir, 'app.js'), 'utf8');
const labHtml = fs.readFileSync(path.join(root, 'dist/index.html'), 'utf8');

const fixture = {
  title: 'Layered operator transition',
  chapters: [{id: 'c1', label: 'Baseline'}, {id: 'c2', label: 'Transition'}],
  scenes: [
    {id: 's1', chapter: 'c1', duration_s: 2, date: '2026-11-19', title: 'Baseline captured', subtitle: 'Two operators ready', phase: 'Baseline', node_count: 2, metric: 'Ready operators', value: '2', detail: 'Second operator present.', narration: 'Two operators reconcile at baseline.', sources: ['receipt-a']},
    {id: 's2', chapter: 'c2', duration_s: 1.5, date: '2026-11-19', title: 'Third operator joins', subtitle: 'Layered route appears', phase: 'Transitioning', node_count: 3, metric: 'Ready operators', value: '3', detail: 'Third operator starts reconciling.', narration: 'A third operator joins and the layered route appears.', sources: ['receipt-a', 'missing-b']},
    {id: 's3', chapter: 'c2', duration_s: 3, date: '2026-11-20', title: 'Steady state', subtitle: 'One operator holds', phase: 'Steady state', node_count: 1, metric: 'Ready operators', value: '1', detail: 'Only one operator remains ready.', narration: 'The steady state keeps a single ready operator.', sources: ['receipt-a']},
  ],
  sources: {'receipt-a': {label: 'Transition receipt A', sha256: 'a'.repeat(64)}},
};

class Element {
  constructor(tag) {
    this.tag = tag;
    this.children = [];
    this.attributes = {};
    this.textContent = '';
    this.className = '';
    this.hidden = false;
    this.disabled = false;
    this.value = 0;
    this.max = 1;
    this.type = '';
    this.listeners = {};
  }
  append(...nodes) {
    for (const node of nodes) this.children.push(typeof node === 'string' ? {textContent: node} : node);
  }
  replaceChildren(...nodes) {
    this.children = [];
    this.append(...nodes);
  }
  setAttribute(name, value) {
    this.attributes[name] = String(value);
  }
  getAttribute(name) {
    return Object.prototype.hasOwnProperty.call(this.attributes, name) ? this.attributes[name] : null;
  }
  removeAttribute(name) {
    delete this.attributes[name];
  }
  addEventListener(type, callback) {
    (this.listeners[type] = this.listeners[type] || []).push(callback);
  }
  click() {
    for (const callback of this.listeners.click || []) callback({});
  }
  get lastChild() {
    return this.children[this.children.length - 1];
  }
}

function text(node) {
  if (!node) return '';
  return [node.textContent || '', ...(node.children || []).map(text)].join(' ');
}

function makePage(fetchImpl) {
  const nodes = new Map([...replayHtml.matchAll(/id="([^"]+)"/g)].map((match) => [match[1], new Element('div')]));
  const document = {
    title: '',
    getElementById: (id) => nodes.get(id) || null,
    createElement: (tag) => new Element(tag),
    createTextNode: (value) => ({textContent: value}),
  };
  const clock = {nextId: 1, timers: new Map()};
  const moduleObject = {exports: {}};
  const context = vm.createContext({
    document,
    fetch: fetchImpl,
    setTimeout: (fn, ms) => {
      const id = clock.nextId++;
      clock.timers.set(id, {fn, ms});
      return id;
    },
    clearTimeout: (id) => clock.timers.delete(id),
    Intl,
    Date,
    URL,
    console,
    module: moduleObject,
    __TEST_MODE__: true,
  });
  vm.runInContext(replaySource, context);
  const api = moduleObject.exports;
  return {
    nodes,
    document,
    clock,
    api,
    load: () => api.load(),
    tick() {
      const pending = [...clock.timers.values()];
      clock.timers.clear();
      for (const timer of pending) timer.fn();
    },
    timerDurations: () => [...clock.timers.values()].map((timer) => timer.ms),
  };
}

const response = (data) => ({ok: true, status: 200, json: async () => structuredClone(data)});
const fetchOk = async () => response(fixture);

test('renders phase, three labelled nodes, metric, evidence date, caption and transcript', async () => {
  const page = makePage(fetchOk);
  await page.load();

  assert.equal(page.nodes.get('banner').hidden, true);
  assert.match(text(page.nodes.get('replay-title')), /Layered operator transition/);
  assert.match(text(page.nodes.get('phase')), /Baseline/);
  assert.match(text(page.nodes.get('scene-date')), /2026-11-19/);
  assert.match(text(page.nodes.get('metric-label')), /Ready operators/);
  assert.match(text(page.nodes.get('metric-value')), /2/);
  assert.match(text(page.nodes.get('caption')), /Two operators reconcile at baseline/);

  const nodes = page.nodes.get('nodes').children;
  assert.equal(nodes.length, 3);
  assert.ok(nodes.every((node) => /Node [123]/.test(text(node))));
  assert.match(text(nodes[0]), /Present/);
  assert.match(text(nodes[1]), /Present/);
  assert.match(text(nodes[2]), /Not present/);
  assert.match(nodes[0].getAttribute('aria-label'), /Node 1: Present/);

  assert.equal(page.nodes.get('transcript').children.length, 3);
  assert.match(text(page.nodes.get('transcript')), /Two operators reconcile at baseline/);
  assert.match(text(page.nodes.get('transcript')), /Steady state/);
  assert.equal(page.nodes.get('chapters').children.length, 2);
  assert.match(text(page.nodes.get('chapters')), /Baseline \(1 scene\)/);
  assert.match(text(page.nodes.get('chapters')), /Transition \(2 scenes\)/);
});

test('shows evidence dates and source digests, and keeps an unknown source visible', async () => {
  const page = makePage(fetchOk);
  await page.load();

  const sources = text(page.nodes.get('sources'));
  assert.match(sources, /Transition receipt A/);
  assert.match(sources, new RegExp('a'.repeat(64)));
  assert.match(sources, /used in 3 scenes/);
  assert.match(sources, /Missing source "missing-b"/);
  page.nodes.get('transcript').children[1].children[0].click();
  assert.match(text(page.nodes.get('scene-sources')), /unknown source id "missing-b"/);
  assert.match(text(page.nodes.get('issues')), /references unknown source "missing-b"/);
  assert.equal(page.nodes.get('issues-wrap').hidden, false);
});

test('does not autoplay and announces that playback is paused', async () => {
  const page = makePage(fetchOk);
  await page.load();

  assert.equal(page.api.getState().playing, false);
  assert.deepEqual(page.timerDurations(), []);
  assert.equal(page.nodes.get('play').getAttribute('aria-pressed'), 'false');
  assert.equal(page.nodes.get('play').textContent, 'Play');
  assert.match(text(page.nodes.get('playback-state')), /Paused/);
  assert.match(text(page.nodes.get('playback-state')), /Nothing advances/);
});

test('play advances one scene per recorded duration and pause stops the timer', async () => {
  const page = makePage(fetchOk);
  await page.load();

  page.nodes.get('play').click();
  assert.equal(page.api.getState().playing, true);
  assert.equal(page.nodes.get('play').textContent, 'Pause');
  assert.deepEqual(page.timerDurations(), [2000]);

  page.tick();
  assert.equal(page.api.getState().index, 1);
  assert.match(text(page.nodes.get('caption')), /third operator joins/);
  assert.match(text(page.nodes.get('phase')), /Transitioning/);
  assert.deepEqual(page.timerDurations(), [1500]);

  page.nodes.get('play').click();
  assert.equal(page.api.getState().playing, false);
  assert.deepEqual(page.timerDurations(), []);
  assert.match(text(page.nodes.get('playback-state')), /Paused by user/);
});

test('chapter jump and transcript jump move to the expected scene and mark the chapter', async () => {
  const page = makePage(fetchOk);
  await page.load();

  const chapterButtons = page.nodes.get('chapters').children;
  chapterButtons[1].click();
  assert.equal(page.api.getState().index, 1);
  assert.match(text(page.nodes.get('caption')), /third operator joins/);
  assert.equal(chapterButtons[1].getAttribute('aria-current'), 'true');
  assert.equal(chapterButtons[0].getAttribute('aria-current'), null);

  page.nodes.get('transcript').children[2].children[0].click();
  assert.equal(page.api.getState().index, 2);
  assert.match(text(page.nodes.get('position')), /Scene 3 of 3/);
  assert.match(text(page.nodes.get('caption')), /steady state/);
});

test('missing scene data fails visibly and keeps controls disabled', async () => {
  const page = makePage(async () => ({ok: false, status: 404, json: async () => ({})}));
  await page.load();

  assert.equal(page.nodes.get('banner').hidden, false);
  assert.match(text(page.nodes.get('banner')), /Scene data unavailable/);
  assert.match(text(page.nodes.get('banner')), /404/);
  assert.equal(page.nodes.get('play').disabled, true);
  assert.equal(page.nodes.get('retry').hidden, false);
  assert.equal(page.api.getState().hasModel, false);
  assert.match(text(page.nodes.get('caption')), /has not loaded/);
});

test('invalid scene data fails visibly instead of inventing a pass', async () => {
  const page = makePage(async () => response({title: 'Broken', chapters: [], scenes: [], sources: {}}));
  await page.load();

  assert.equal(page.nodes.get('banner').hidden, false);
  assert.match(text(page.nodes.get('banner')), /Scene data is invalid/);
  assert.match(text(page.nodes.get('banner')), /no scenes/i);
  assert.equal(page.nodes.get('play').disabled, true);
  assert.match(text(page.nodes.get('caption')), /has not loaded/);
});

test('missing narration, duration and node count are shown as gaps with safe fallbacks', async () => {
  const broken = structuredClone(fixture);
  broken.scenes[0] = {...broken.scenes[0], narration: '', duration_s: 0, node_count: 7, date: ''};
  const page = makePage(async () => response(broken));
  await page.load();

  assert.match(text(page.nodes.get('caption')), /Narration not recorded/);
  assert.match(text(page.nodes.get('scene-date')), /not recorded/);
  assert.match(text(page.nodes.get('metric-value')), /2/);
  assert.match(text(page.nodes.get('nodes')), /Unknown/);
  const issues = text(page.nodes.get('issues'));
  assert.match(issues, /no valid duration_s/);
  assert.match(issues, /no valid node_count/);
  assert.match(issues, /no evidence date/);
  assert.match(issues, /no narration/);
  assert.deepEqual(page.timerDurations(), []);
  page.nodes.get('play').click();
  assert.deepEqual(page.timerDurations(), [5000]);
});

test('missing canonical ./scenes.json fails closed without fetching a fallback', async () => {
  const requested = [];
  const page = makePage(async (url) => {
    requested.push(url);
    return {ok: false, status: 404, json: async () => ({})};
  });
  await page.load();

  assert.deepEqual(requested, ['./scenes.json']);
  assert.equal(page.api.getState().hasModel, false);
  assert.equal(page.nodes.get('banner').hidden, false);
  assert.match(text(page.nodes.get('banner')), /Scene data unavailable/);
  assert.equal(page.nodes.get('play').disabled, true);
});

test('replay is text only: same-origin JSON fetches, no audio, autoplay or synthesis', async () => {
  assert.equal(replaySource.includes('innerHTML'), false);
  assert.equal(replaySource.includes('speechSynthesis'), false);
  assert.equal(replaySource.includes('new Audio'), false);
  assert.equal(/<[^>]*\sautoplay(?=[\s=>])/i.test(replayHtml), false);
  assert.equal(replayHtml.includes('<audio'), false);
  const fetches = [...replaySource.matchAll(/fetch\(([^)]*)\)/g)].map((match) => match[1]);
  assert.deepEqual(fetches, ['url']);
  assert.match(replaySource, /SCENE_URLS = \['\.\/scenes\.json'\]/);
  const scripts = [...replayHtml.matchAll(/<script([^>]*)>/g)].map((match) => match[1].trim());
  assert.deepEqual(scripts, ['src="app.js"']);
});

test('operator lab primary call to action opens the replay and keeps the engineering demo visible', () => {
  assert.match(labHtml, /id="btn-replay"[^>]*href="\/transition-replay\/index\.html"[^>]*>Watch the operator transition</);
  assert.match(labHtml, /id="btn-demo"[^>]*href="\/demo\/index\.html"[^>]*>Engineering demo</);
  assert.match(labHtml, /id="demo-link"[^>]*href="\/demo\/index\.html"[^>]*>Open engineering demo</);
  assert.match(labHtml, /href="\/transition-replay\/index\.html">Transition replay</);
  const replayIndex = labHtml.indexOf('btn-replay');
  const demoIndex = labHtml.indexOf('btn-demo');
  assert.ok(replayIndex > 0 && demoIndex > replayIndex, 'replay must be the primary action before the demo');
  assert.match(labHtml, /class="btn primary" href="\/transition-replay\/index\.html"/);
});

test('parses the canonical scenes.json shipped with the replay', async () => {
  const canonical = JSON.parse(fs.readFileSync(path.join(replayDir, 'scenes.json'), 'utf8'));
  const page = makePage(async () => response(canonical));
  await page.load();

  assert.equal(page.api.getState().hasModel, true);
  assert.equal(page.api.getState().sceneCount, canonical.scenes.length);
  assert.ok(canonical.scenes.length > 0);
  assert.equal(page.nodes.get('chapters').children.length, canonical.chapters.length);
  assert.equal(page.nodes.get('transcript').children.length, canonical.scenes.length);
  assert.match(text(page.nodes.get('caption')), /\S/);
  assert.match(text(page.nodes.get('phase')), /OVERVIEW|BEFORE|DURING|AFTER|RECAP/);
  assert.match(text(page.nodes.get('scene-date')), /2026/);
  for (const scene of canonical.scenes) {
    assert.ok(Number.isInteger(scene.node_count) && scene.node_count >= 0 && scene.node_count <= 3, scene.id);
    assert.equal(typeof scene.narration, 'string');
    assert.ok(scene.narration.length > 0, scene.id);
    for (const sourceId of scene.sources) assert.ok(sourceId in canonical.sources, sourceId);
  }
  const opening = canonical.scenes[0];
  if (opening.node_count === 0) {
    assert.equal(page.nodes.get('nodes').hidden, true);
    assert.equal(page.nodes.get('run-lanes').hidden, false);
    assert.match(text(page.nodes.get('run-lanes')), /Two separate recorded runs/);
  }
});

test('zero-node scenes show run lanes instead of misleading node cards', async () => {
  const intro = structuredClone(fixture);
  intro.scenes[0].node_count = 0;
  const page = makePage(async () => response(intro));
  await page.load();

  assert.equal(page.nodes.get('nodes').hidden, true);
  assert.equal(page.nodes.get('run-lanes').hidden, false);
  assert.match(text(page.nodes.get('run-lanes')), /Two separate recorded runs/);

  page.nodes.get('next').click();
  assert.equal(page.nodes.get('nodes').hidden, false);
  assert.equal(page.nodes.get('run-lanes').hidden, true);
  assert.match(text(page.nodes.get('nodes')), /Present/);
});

test('narration displays L V M S as LVMS without altering the source data', async () => {
  const spaced = structuredClone(fixture);
  spaced.scenes[0].narration = 'GitOps and L V M S run separately.';
  const page = makePage(async () => response(spaced));
  await page.load();

  assert.match(text(page.nodes.get('caption')), /LVMS/);
  assert.equal(text(page.nodes.get('caption')).includes('L V M S'), false);
  assert.match(text(page.nodes.get('transcript')), /LVMS/);
  assert.equal(text(page.nodes.get('transcript')).includes('L V M S'), false);
  assert.equal(spaced.scenes[0].narration, 'GitOps and L V M S run separately.');
});
