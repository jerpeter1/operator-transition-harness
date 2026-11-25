'use strict';
/* Text-only captioned replay. Loads same-origin scene JSON only.
   No autoplay, no audio, no speech synthesis, no writes. */
(function () {
  var DEFAULT_DURATION_MS = 5000;
  var SCENE_URLS = ['./scenes.json'];
  var UNASSIGNED_ID = '__unassigned';

  var model = null;
  var sceneIndex = 0;
  var playing = false;
  var timer = null;
  var loadedFrom = '';

  function $(id) { return document.getElementById(id); }
  function setText(id, value) {
    var node = $(id);
    if (node) node.textContent = value == null ? '' : String(value);
  }
  function make(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text != null) node.textContent = String(text);
    return node;
  }
  function showBanner(message) {
    var banner = $('banner');
    if (!banner) return;
    banner.hidden = !message;
    banner.textContent = message || '';
  }
  function showIssues(issues) {
    var wrap = $('issues-wrap');
    var list = $('issues');
    if (!wrap || !list) return;
    list.replaceChildren();
    for (var i = 0; i < issues.length; i++) list.append(make('li', '', issues[i]));
    wrap.hidden = issues.length === 0;
  }

  function isPlainObject(value) {
    return value !== null && typeof value === 'object' && !Array.isArray(value);
  }
  function cleanString(value, fallback) {
    return typeof value === 'string' && value.trim() ? value.trim() : fallback;
  }

  function normalize(input) {
    if (!isPlainObject(input)) throw new Error('Scene data is not a JSON object.');
    var issues = [];
    if (!Array.isArray(input.scenes) || input.scenes.length === 0) {
      throw new Error('Scene data contains no scenes.');
    }

    var chapters = [];
    var chapterById = new Map();
    function addChapter(id, label) {
      if (chapterById.has(id)) return chapterById.get(id);
      var chapter = {id: id, label: label, scenes: []};
      chapterById.set(id, chapter);
      chapters.push(chapter);
      return chapter;
    }

    var declared = Array.isArray(input.chapters) ? input.chapters : [];
    for (var c = 0; c < declared.length; c++) {
      var rawChapter = declared[c];
      if (!isPlainObject(rawChapter) || !cleanString(rawChapter.id, '')) {
        issues.push('A chapter entry without a usable id was ignored.');
        continue;
      }
      if (chapterById.has(rawChapter.id)) {
        issues.push('Duplicate chapter id "' + rawChapter.id + '" was ignored.');
        continue;
      }
      addChapter(rawChapter.id, cleanString(rawChapter.label, rawChapter.id));
    }

    var sources = isPlainObject(input.sources) ? input.sources : {};
    if (!isPlainObject(input.sources)) issues.push('No sources index was provided; source details cannot be shown.');

    var scenes = [];
    for (var i = 0; i < input.scenes.length; i++) {
      var raw = input.scenes[i];
      var position = i + 1;
      if (!isPlainObject(raw)) {
        issues.push('Scene ' + position + ' is not an object and was skipped.');
        continue;
      }
      var id = cleanString(raw.id, 'scene-' + position);
      var chapterId = cleanString(raw.chapter, '');
      if (!chapterId) {
        issues.push('Scene "' + id + '" has no chapter; it is listed under “Unassigned”.');
        chapterId = UNASSIGNED_ID;
      } else if (!chapterById.has(chapterId)) {
        issues.push('Scene "' + id + '" references unknown chapter "' + chapterId + '"; it is listed under “Unassigned”.');
        chapterId = UNASSIGNED_ID;
      }
      var chapter = addChapter(chapterId, chapterId === UNASSIGNED_ID ? 'Unassigned' : chapterId);

      var durationSeconds = Number(raw.duration_s);
      var durationMs = Number.isFinite(durationSeconds) && durationSeconds > 0 ? Math.round(durationSeconds * 1000) : null;
      if (durationMs === null) {
        issues.push('Scene "' + id + '" has no valid duration_s; playback uses a 5 second default and this gap is shown.');
      }

      var nodeCount = Number(raw.node_count);
      if (!Number.isInteger(nodeCount) || nodeCount < 0 || nodeCount > 3) {
        issues.push('Scene "' + id + '" has no valid node_count (expected 0–3); node presence is shown as unknown.');
        nodeCount = null;
      }

      var date = cleanString(raw.date, '');
      if (!date) issues.push('Scene "' + id + '" has no evidence date; the date is shown as not recorded.');

      var narration = cleanString(raw.narration, '').replace(/\bL V M S\b/g, 'LVMS');
      if (!narration) issues.push('Scene "' + id + '" has no narration; its caption is shown as not recorded.');

      var sceneSources = [];
      if (Array.isArray(raw.sources)) {
        for (var s = 0; s < raw.sources.length; s++) {
          var sourceId = typeof raw.sources[s] === 'string' ? raw.sources[s] : '';
          if (!sourceId) {
            issues.push('Scene "' + id + '" has a source entry that is not a string; it was ignored.');
            continue;
          }
          var entry = isPlainObject(sources[sourceId]) ? sources[sourceId] : null;
          if (!entry) issues.push('Scene "' + id + '" references unknown source "' + sourceId + '".');
          sceneSources.push({
            id: sourceId,
            label: entry ? cleanString(entry.label, sourceId) : sourceId,
            sha256: entry ? cleanString(entry.sha256, '') : '',
            known: Boolean(entry)
          });
        }
      }

      var phase = cleanString(raw.phase, '');
      if (!phase) issues.push('Scene "' + id + '" has no phase recorded.');
      var metricName = cleanString(raw.metric, '');
      var metricValue = raw.value == null || raw.value === '' ? '' : String(raw.value);
      if (!metricName) issues.push('Scene "' + id + '" has no metric name recorded.');

      var scene = {
        id: id,
        chapterId: chapter.id,
        chapterLabel: chapter.label,
        durationMs: durationMs,
        date: date,
        title: cleanString(raw.title, 'Scene ' + position),
        subtitle: cleanString(raw.subtitle, ''),
        phase: phase,
        nodeCount: nodeCount,
        metric: metricName,
        value: metricValue,
        detail: cleanString(raw.detail, ''),
        narration: narration,
        sources: sceneSources
      };
      chapter.scenes.push(scene);
      scenes.push(scene);
    }

    if (scenes.length === 0) throw new Error('No usable scenes were found.');

    var totalMs = 0;
    for (var t = 0; t < scenes.length; t++) {
      scenes[t].startMs = totalMs;
      totalMs += scenes[t].durationMs || DEFAULT_DURATION_MS;
    }

    return {
      title: cleanString(input.title, 'Operator transition replay'),
      chapters: chapters,
      scenes: scenes,
      sourceIndex: sources,
      totalMs: totalMs,
      issues: issues
    };
  }

  function formatTimestamp(ms) {
    var totalSeconds = Math.max(0, Math.floor((Number(ms) || 0) / 1000));
    var minutes = Math.floor(totalSeconds / 60);
    var seconds = totalSeconds % 60;
    return String(minutes).padStart(2, '0') + ':' + String(seconds).padStart(2, '0');
  }

  function currentScene() {
    return model && model.scenes.length ? model.scenes[sceneIndex] : null;
  }

  function clearTimer() {
    if (timer !== null) {
      clearTimeout(timer);
      timer = null;
    }
  }

  function updatePlayButton() {
    var button = $('play');
    if (!button) return;
    button.textContent = playing ? 'Pause' : 'Play';
    button.setAttribute('aria-pressed', playing ? 'true' : 'false');
    button.disabled = !model;
  }

  function updatePlaybackState(message) {
    var state = $('playback-state');
    if (!state) return;
    if (message) {
      state.textContent = message;
      return;
    }
    if (!model) {
      state.textContent = 'Scene data is unavailable — playback cannot start.';
      return;
    }
    if (playing) {
      var scene = currentScene();
      var seconds = scene && scene.durationMs ? Math.round(scene.durationMs / 1000) : DEFAULT_DURATION_MS / 1000;
      state.textContent = 'Playing · advances to the next scene in about ' + seconds + 's.';
    } else {
      state.textContent = 'Paused · scene ' + (sceneIndex + 1) + ' of ' + model.scenes.length + '. Nothing advances until you press Play or Next.';
    }
  }

  function renderNodes(scene) {
    var list = $('nodes');
    var lanes = $('run-lanes');
    if (!list) return;
    if (scene && scene.nodeCount === 0) {
      list.replaceChildren();
      list.hidden = true;
      if (lanes) {
        lanes.hidden = false;
        lanes.textContent = 'Two separate recorded runs.';
      }
      return;
    }
    list.hidden = false;
    if (lanes) {
      lanes.hidden = true;
      lanes.textContent = '';
    }
    list.replaceChildren();
    for (var i = 1; i <= 3; i++) {
      var state;
      var stateClass;
      if (!scene || scene.nodeCount === null) {
        state = 'Unknown';
        stateClass = 'unknown';
      } else if (i <= scene.nodeCount) {
        state = 'Present';
        stateClass = 'present';
      } else {
        state = 'Not present';
        stateClass = 'absent';
      }
      var item = make('li', 'node ' + stateClass);
      item.setAttribute('data-node', String(i));
      item.setAttribute('aria-label', 'Node ' + i + ': ' + state);
      var dot = make('span', 'node-dot', String(i));
      dot.setAttribute('aria-hidden', 'true');
      item.append(dot, make('span', 'node-name', 'Node ' + i), make('span', 'node-state', state));
      list.append(item);
    }
  }

  function renderSceneSources(scene) {
    var list = $('scene-sources');
    if (!list) return;
    list.replaceChildren();
    if (!scene || scene.sources.length === 0) {
      list.append(make('li', 'small muted', 'No source references recorded for this scene.'));
      return;
    }
    for (var i = 0; i < scene.sources.length; i++) {
      var source = scene.sources[i];
      var text = source.label;
      if (source.sha256) text += ' — sha256 ' + source.sha256;
      if (!source.known) text += ' — unknown source id "' + source.id + '" (not in sources index)';
      list.append(make('li', source.known ? 'small' : 'small warn-text', text));
    }
  }

  function renderScene() {
    var scene = currentScene();
    var total = model ? model.scenes.length : 0;
    var progress = $('progress');
    var prev = $('prev');
    var next = $('next');

    if (!scene) {
      setText('phase', 'Phase not loaded');
      setText('scene-date', 'Evidence date not recorded');
      setText('metric-label', 'Metric not recorded');
      setText('metric-value', '—');
      setText('scene-title', 'No scene loaded');
      setText('scene-subtitle', '');
      setText('scene-detail', '');
      setText('caption', 'Scene data has not loaded yet.');
      setText('position', 'Scene 0 of 0');
      renderNodes(null);
      renderSceneSources(null);
      if (progress) { progress.max = 1; progress.value = 0; }
      if (prev) prev.disabled = true;
      if (next) next.disabled = true;
      return;
    }

    setText('phase', scene.phase || 'Phase not recorded');
    setText('scene-date', scene.date ? 'Evidence date: ' + scene.date : 'Evidence date: not recorded');
    setText('metric-label', scene.metric || 'Metric not recorded');
    setText('metric-value', scene.value !== '' ? scene.value : 'Not recorded');
    setText('scene-title', scene.title);
    setText('scene-subtitle', scene.subtitle || '');
    setText('scene-detail', scene.detail || 'Detail not recorded for this scene.');
    setText('caption', scene.narration || 'Narration not recorded for this scene — caption unavailable.');
    setText('position', 'Scene ' + (sceneIndex + 1) + ' of ' + total + ' · ' + formatTimestamp(scene.startMs));
    renderNodes(scene);
    renderSceneSources(scene);

    if (progress) { progress.max = total; progress.value = sceneIndex + 1; }
    if (prev) prev.disabled = sceneIndex === 0;
    if (next) next.disabled = sceneIndex === total - 1;

    markCurrentChapter();
    updatePlaybackState();
    updateLive(scene, total);
  }

  function updateLive(scene, total) {
    var live = $('live');
    if (!live) return;
    var nodes = scene.nodeCount === null ? 'node count unknown' : scene.nodeCount + (scene.nodeCount === 1 ? ' node' : ' nodes');
    live.textContent = 'Scene ' + (sceneIndex + 1) + ' of ' + total + '. ' + scene.title + '. Phase ' + (scene.phase || 'not recorded') + '. ' + nodes + '.';
  }

  function markCurrentChapter() {
    var scene = currentScene();
    var nav = $('chapters');
    if (!nav || !scene) return;
    var buttons = nav.children || [];
    for (var i = 0; i < buttons.length; i++) {
      var button = buttons[i];
      if (button.getAttribute && button.getAttribute('data-chapter') === scene.chapterId) {
        button.setAttribute('aria-current', 'true');
      } else if (button.removeAttribute) {
        button.removeAttribute('aria-current');
      }
    }
  }

  function renderChapters() {
    var nav = $('chapters');
    if (!nav) return;
    nav.replaceChildren();
    if (!model) return;
    for (var i = 0; i < model.chapters.length; i++) {
      var chapter = model.chapters[i];
      var label = chapter.label + ' (' + chapter.scenes.length + (chapter.scenes.length === 1 ? ' scene' : ' scenes') + ')';
      var button = make('button', 'chapter-btn', label);
      button.type = 'button';
      button.setAttribute('data-chapter', chapter.id);
      (function (id) {
        button.addEventListener('click', function () { jumpToChapter(id); });
      })(chapter.id);
      nav.append(button);
    }
  }

  function renderTranscript() {
    var list = $('transcript');
    if (!list) return;
    list.replaceChildren();
    if (!model) return;
    for (var i = 0; i < model.scenes.length; i++) {
      var scene = model.scenes[i];
      var button = make('button', 'transcript-entry');
      button.type = 'button';
      button.setAttribute('data-scene', String(i));
      button.append(
        make('span', 't-time', formatTimestamp(scene.startMs)),
        make('span', 't-chapter', scene.chapterLabel),
        make('span', 't-title', scene.title + ' · ' + (scene.date || 'evidence date not recorded')),
        make('span', 't-caption', scene.narration || 'Narration not recorded for this scene.')
      );
      (function (index) {
        button.addEventListener('click', function () { jumpToScene(index); });
      })(i);
      var item = make('li', 'transcript-item');
      item.append(button);
      list.append(item);
    }
  }

  function renderSources() {
    var list = $('sources');
    if (!list) return;
    list.replaceChildren();
    if (!model) return;
    var used = {};
    for (var i = 0; i < model.scenes.length; i++) {
      for (var s = 0; s < model.scenes[i].sources.length; s++) {
        var sid = model.scenes[i].sources[s].id;
        used[sid] = (used[sid] || 0) + 1;
      }
    }
    var ids = Object.keys(model.sourceIndex || {});
    if (ids.length === 0) {
      list.append(make('li', 'small muted', 'No source index was provided in the scene data.'));
    }
    for (var k = 0; k < ids.length; k++) {
      var entry = model.sourceIndex[ids[k]] || {};
      var label = cleanString(entry.label, ids[k]);
      var sha = cleanString(entry.sha256, 'not recorded');
      var count = used[ids[k]] || 0;
      list.append(make('li', '', label + ' — sha256 ' + sha + ' · used in ' + count + (count === 1 ? ' scene' : ' scenes')));
    }
    for (var usedId in used) {
      if (!Object.prototype.hasOwnProperty.call(used, usedId)) continue;
      if (!model.sourceIndex || !Object.prototype.hasOwnProperty.call(model.sourceIndex, usedId)) {
        list.append(make('li', 'warn-text', 'Missing source "' + usedId + '" is referenced by scenes but absent from the sources index.'));
      }
    }
  }

  function renderAll() {
    var title = model ? model.title : 'Operator transition replay';
    document.title = title + ' — captioned replay';
    setText('replay-title', title);
    var note = $('source-note');
    if (note) {
      note.textContent = model ? 'Scene data loaded from ' + loadedFrom + '. Same-origin JSON only; nothing else is fetched.' : 'Scene data not loaded.';
    }
    showIssues(model ? model.issues : []);
    renderChapters();
    renderTranscript();
    renderSources();
    renderScene();
    updatePlayButton();
    updatePlaybackState();
  }

  function renderEmptyState() {
    model = null;
    clearTimer();
    playing = false;
    updatePlayButton();
    renderAll();
    var note = $('source-note');
    if (note) note.textContent = 'Scene data unavailable. No sources can be listed.';
  }

  function schedule() {
    clearTimer();
    if (!playing || !model) return;
    if (sceneIndex >= model.scenes.length - 1) {
      playing = false;
      updatePlayButton();
      updatePlaybackState('End of replay — paused at the final scene.');
      return;
    }
    var scene = currentScene();
    var delay = scene && scene.durationMs ? scene.durationMs : DEFAULT_DURATION_MS;
    timer = setTimeout(function () {
      timer = null;
      if (!playing) return;
      if (sceneIndex < model.scenes.length - 1) {
        sceneIndex += 1;
        renderScene();
        schedule();
      } else {
        playing = false;
        updatePlayButton();
        updatePlaybackState('End of replay — paused at the final scene.');
      }
    }, delay);
  }

  function play() {
    if (!model) {
      updatePlaybackState('Scene data is unavailable — playback cannot start.');
      return;
    }
    if (!playing && sceneIndex >= model.scenes.length - 1) {
      sceneIndex = 0;
      renderScene();
      updatePlaybackState('Restarted at the first scene.');
    }
    if (playing) return;
    playing = true;
    updatePlayButton();
    updatePlaybackState();
    schedule();
  }

  function pause(message) {
    playing = false;
    clearTimer();
    updatePlayButton();
    updatePlaybackState(message);
  }

  function togglePlay() {
    if (playing) pause('Paused by user.');
    else play();
  }

  function jumpToScene(index) {
    if (!model) return;
    var target = Math.max(0, Math.min(model.scenes.length - 1, Number(index) || 0));
    sceneIndex = target;
    renderScene();
    if (playing) schedule();
  }

  function next() {
    if (!model) return;
    if (sceneIndex < model.scenes.length - 1) {
      sceneIndex += 1;
      renderScene();
      if (playing) schedule();
    } else {
      pause('End of replay — paused at the final scene.');
    }
  }

  function previous() {
    if (!model) return;
    if (sceneIndex > 0) {
      sceneIndex -= 1;
      renderScene();
      if (playing) schedule();
    }
  }

  function jumpToChapter(chapterId) {
    if (!model) return;
    for (var i = 0; i < model.scenes.length; i++) {
      if (model.scenes[i].chapterId === chapterId) {
        jumpToScene(i);
        return;
      }
    }
  }

  function bind() {
    var playButton = $('play');
    var prevButton = $('prev');
    var nextButton = $('next');
    var retry = $('retry');
    if (playButton) playButton.addEventListener('click', togglePlay);
    if (prevButton) prevButton.addEventListener('click', previous);
    if (nextButton) nextButton.addEventListener('click', next);
    if (retry) retry.addEventListener('click', load);
  }

  async function load() {
    showBanner('');
    var retry = $('retry');
    if (retry) retry.hidden = true;
    var payload = null;
    var lastError = null;
    for (var i = 0; i < SCENE_URLS.length; i++) {
      var url = SCENE_URLS[i];
      try {
        var response = await fetch(url);
        if (!response || !response.ok) {
          lastError = new Error(url + ' returned HTTP ' + (response && response.status ? response.status : 'no response'));
          continue;
        }
        var json;
        try {
          json = await response.json();
        } catch (parseError) {
          throw new Error(url + ' did not return valid JSON (' + (parseError && parseError.message ? parseError.message : 'parse error') + ')');
        }
        payload = json;
        loadedFrom = url;
        break;
      } catch (error) {
        lastError = error;
      }
    }
    if (!payload) {
      showBanner('Scene data unavailable — the replay cannot start. ' + (lastError && lastError.message ? lastError.message : 'Unknown load error') + '. Nothing is playing.');
      renderEmptyState();
      if (retry) retry.hidden = false;
      return;
    }
    try {
      model = normalize(payload);
      sceneIndex = 0;
      playing = false;
      clearTimer();
      renderAll();
    } catch (validationError) {
      model = null;
      showBanner('Scene data is invalid — ' + (validationError && validationError.message ? validationError.message : 'unknown error') + ' Nothing is playing.');
      renderEmptyState();
      if (retry) retry.hidden = false;
    }
  }

  if (typeof document !== 'undefined' && typeof globalThis !== 'undefined') {
    bind();
    if (!globalThis.__TEST_MODE__) load();
  }

  if (typeof module !== 'undefined') {
    module.exports = {
      load: load,
      play: play,
      pause: pause,
      togglePlay: togglePlay,
      next: next,
      previous: previous,
      jumpToScene: jumpToScene,
      jumpToChapter: jumpToChapter,
      normalize: normalize,
      formatTimestamp: formatTimestamp,
      getState: function () {
        return {index: sceneIndex, playing: playing, hasModel: Boolean(model), loadedFrom: loadedFrom, sceneCount: model ? model.scenes.length : 0};
      }
    };
  }
})();
