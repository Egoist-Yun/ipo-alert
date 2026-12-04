import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { runInNewContext } from 'node:vm';
import * as calendar from './calendar.js';
import * as brokers from './brokers.js';
import { monthGrid, barsForMonth, listForMonth, needsRefresh, splitSegments, signalRows, trustText, verdictHeader, factGrid, resultGrid, todayStrip, pastWeeks, countBarsIn, showApplyButton, pushPanelState, pushTargetNo, countMarksIn, UPCOMING_DAYS } from './calendar.js';
import { dayAriaLabel, filterListGroups, readListFilters, saveListFilters, minimumDeposit, predictionRangeLabel, splitSimilarStocks, similarBasis, monthShiftFromKey, upcomingByWeek, defaultUpcomingWeek, pastSections } from './calendar.js';

const A = { no: 77, name: 'A', sub_start: '2026-11-27', sub_end: '2026-11-30', flag_count: 2, is_spac: false };

// Run the real app entry point with a minimal DOM and same-document history.
const appScript = readFileSync(new URL('./app.js', import.meta.url), 'utf8').replace(/^import .*\r?\n/gm, '');
const flush = () => new Promise(resolve => setImmediate(resolve));

function appFixture(initialHash = '', { now = '2026-11-25T03:00:00Z', saved = {} } = {}) {
  let focused;
  class Element extends EventTarget {
    nodeType = 1;
    children = [];
    dataset = {};
    attributes = {};
    classList = { add() {}, remove() {} };
    constructor(tag) { super(); this.tag = tag; }
    get textContent() { return this.children.length ? this.children.map(child => child.textContent).join('') : this.text ?? ''; }
    set textContent(text) { this.text = text; this.children = []; }
    append(...children) { this.children.push(...children); }
    replaceChildren(...children) { this.children = children; }
    setAttribute(name, value) { this.attributes[name] = value; }
    getAttribute(name) { return this.attributes[name]; }
    removeAttribute(name) { delete this.attributes[name]; }
    focus() { focused = this; }
    querySelector(selector) { return this.querySelectorAll(selector)[0] ?? null; }
    querySelectorAll(selector) {
      const matches = el => {
        if (selector.startsWith('.')) return el.className?.split(' ').includes(selector.slice(1));
        if (selector.startsWith('#')) return el.getAttribute('id') === selector.slice(1);
        return el.tag === selector;
      };
      return this.children.flatMap(el => [...(matches(el) ? [el] : []), ...el.querySelectorAll(selector)]);
    }
    click(detail = 1) { this.dispatchEvent(Object.assign(new Event('click', { cancelable: true }), { detail })); }
  }
  const elements = new Map();
  const get = id => {
    if (!elements.has(id)) elements.set(id, new Element('div'));
    return elements.get(id);
  };
  const tabs = Object.fromEntries(['list', 'past', 'record'].map(view => {
    const link = new Element('a');
    link.dataset.view = view;
    link.setAttribute('href', view === 'list' ? '#' : `#${view}`);
    get('bottom-nav').append(link);
    const title = new Element('h1');
    title.className = 'title';
    get(`v-${view}`).append(title);
    return [view, link];
  }));
  get('v-sub').hidden = true;
  const callbacks = new Map();
  const plugin = {
    addListener: (name, callback) => callbacks.set(name, callback),
    getPending: async () => ({}), createChannel: async () => {}, checkPermissions: async () => ({ receive: 'denied' }),
  };
  const storage = new Map(Object.entries(saved));
  const window = Object.assign(new EventTarget(), {
    matchMedia: () => ({ matches: true }), scrollTo() {},
    localStorage: { getItem: key => storage.get(key) ?? null, setItem: (key, value) => storage.set(key, value), removeItem: key => storage.delete(key) },
    Capacitor: { isNativePlatform: () => true, Plugins: { LocalNotifications: plugin, PushNotifications: plugin } },
  });
  const entries = [{ hash: initialHash, state: null }];
  let index = 0;
  const write = (state, url, replace) => {
    const hash = url == null ? entries[index].hash : new URL(url, 'https://app.test/index.html').hash;
    entries.splice(replace ? index : ++index, replace ? 1 : entries.length, { hash, state });
  };
  const notify = () => {
    window.dispatchEvent(new Event('popstate'));
    window.dispatchEvent(new Event('hashchange'));
  };
  const history = {
    get state() { return entries[index].state; },
    replaceState: (state, _, url) => write(state, url, true),
    pushState: (state, _, url) => write(state, url, false),
    go: delta => setImmediate(() => {
      if (entries[index + delta]) { index += delta; notify(); }
    }),
    back: () => history.go(-1),
    forward: () => history.go(1),
  };
  const location = {
    pathname: '/index.html', search: '',
    get hash() { return entries[index].hash; },
    set hash(value) {
      const hash = value.startsWith('#') ? value : `#${value}`;
      if (hash === this.hash) return;
      write(null, hash, false);
      notify();
    },
  };
  const document = Object.assign(new EventTarget(), {
    getElementById: id => get('list').querySelector(`#${id}`) ?? get(id), createElement: tag => new Element(tag),
    createTextNode: text => Object.assign(new Element('#text'), { textContent: text }),
  });
  Object.defineProperty(document, 'activeElement', { get: () => focused });
  const { promise, resolve } = Promise.withResolvers();
  class AppDate extends Date {
    constructor(...args) { super(...(args.length ? args : [now])); }
  }
  runInNewContext(appScript, { ...calendar, ...brokers, window, document, history, location, console, Date: AppDate,
    kstToday: () => calendar.kstToday(new AppDate()), fetch: () => promise });
  return {
    get, tabs, location, history, storage, hashes: () => entries.map(e => e.hash), focused: () => focused,
    alarm: no => callbacks.get('localNotificationActionPerformed')({ notification: { extra: { no } } }),
    push: no => callbacks.get('pushNotificationActionPerformed')({ notification: { data: { url: `https://app.test/#${no}` } } }),
    async load(ipos = [
        { no: 77, name: 'A', final_price: 10000, first_close: 9000 },
        { no: 88, name: 'B', final_price: 10000, first_close: 11000 },
    ], ledger = null) {
      resolve({ ok: true, json: async () => ({ ipos, ledger }) });
      await flush();
    },
  };
}

for (const back of ['screen', 'system']) {
  test(`external detail replaces the previous detail above the originating tab (${back} Back)`, async () => {
    const app = appFixture();
    await app.load();
    app.tabs.past.click();
    app.get('closed-list').querySelector('button').click();
    assert.equal(app.location.hash, '#88');
    app.location.hash = '#77';
    await flush();
    assert.equal(app.get('topbar-title').textContent, 'A');
    assert.deepEqual(app.hashes(), ['', '#past', '#77']);
    if (back === 'screen') app.get('back').click();
    else app.history.back();  // MainActivity calls WebView.goBack().
    await flush();
    assert.equal(app.location.hash, '#past');
    assert.equal(app.get('v-past').hidden, false);
    assert.equal(app.get('v-sub').hidden, true);
    app.history.forward();
    await flush();
    assert.equal(app.get('topbar-title').textContent, 'A');
  });
}

for (const source of ['hash', 'local alarm']) {
  test(`a ${source} before fetch finishes leaves just one calendar entry`, async () => {
    const app = appFixture();
    if (source === 'hash') app.location.hash = '#77';
    else app.alarm(77);
    await app.load();
    assert.deepEqual(app.hashes(), ['', '#77']);
    assert.equal(app.get('topbar-title').textContent, 'A');
    app.get('back').click();
    await flush();
    assert.equal(app.location.hash, '');
    assert.equal(app.get('v-list').hidden, false);
    assert.equal(app.get('v-sub').hidden, true);
  });
}

test('direct links, JS alarms, and back/forward keep the stock detail above its tab', async () => {
  const direct = appFixture('#77');
  await direct.load();
  assert.deepEqual(direct.hashes(), ['', '#77']);
  const app = appFixture('#record');
  await app.load();
  app.alarm(77);
  app.push(88);
  assert.deepEqual(app.hashes(), ['', '#record', '#88']);
  app.history.back();
  await flush();
  assert.equal(app.get('v-record').hidden, false);
  assert.equal(app.get('v-sub').hidden, true);
  app.history.back();
  await flush();
  assert.equal(app.get('v-list').hidden, false);
  app.history.forward();
  await flush();
  assert.equal(app.get('v-record').hidden, false);
  app.history.forward();
  await flush();
  assert.equal(app.get('topbar-title').textContent, 'B');
});

test('only keyboard tab activation moves focus to the destination heading', async () => {
  const app = appFixture();
  await app.load();
  app.tabs.past.click(0);
  assert.equal(app.focused(), app.get('v-past').querySelector('h1'));
  app.tabs.list.click(0);
  await flush();
  assert.equal(app.focused(), app.get('v-list').querySelector('h1'));
  app.history.forward();
  await flush();
  assert.equal(app.focused(), app.get('v-list').querySelector('h1'));
  app.tabs.record.click();
  assert.equal(app.focused(), app.get('v-list').querySelector('h1'));
});

test('calendar renders month continuation classes and keeps their accessible names and filter row', async () => {
  const app = appFixture();
  await app.load([{ ...A, is_spac: true, sub_start: '2026-11-30', sub_end: '2026-12-02' }]);
  const november = app.get('weeks').querySelector('.cont-r');
  assert.match(november.getAttribute('aria-label'), /A.*청약 11\/30~12\/2/);
  const list = app.get('list');
  const head = () => list.children[0];
  assert.deepEqual(head().children.map(child => child.className), ['upcoming-title', 'list-filters']);
  assert.equal(list.children[1].children[0].tag, 'summary');
  const filter = head().children[1].querySelector('button');
  assert.equal(filter.getAttribute('id'), 'filter-noSpac');
  assert.equal(list.querySelectorAll('.filter-chip').length, 1);
  filter.click();
  assert.deepEqual(head().children[1].children.map(child => child.textContent), ['스팩 숨기기']);
  assert.equal(list.querySelector('.msg').textContent, '필터에 맞는 종목이 없어요.');
  assert.equal(app.get('weeks').querySelector('.cont-r'), november);
  app.get('next').click();
  const december = app.get('weeks').querySelector('.cont-l');
  assert.equal(december.getAttribute('aria-label'), november.getAttribute('aria-label'));
});

test('calendar returns across the KST year boundary and moves focus to the month heading', async () => {
  const app = appFixture('', { now: '2026-12-31T15:00:00Z', saved: { 'ipo-filter-nospac': '1' } });
  await app.load([{ ...A, sub_start: '2027-01-01', sub_end: '2027-01-02' }]);
  const month = app.get('month');
  const current = app.get('current-month');
  const list = app.get('list');
  const week = list.querySelector('details');
  const filter = list.querySelector('.filter-chip');
  assert.equal(month.textContent, '2027년 1월');
  assert.equal(current.hidden, true);
  assert.equal(list.querySelectorAll('.upcoming-title').length, 1);
  assert.equal(list.querySelector('.upcoming-title').textContent, '오늘부터 30일');
  assert.equal(filter.getAttribute('aria-pressed'), 'true');
  app.get('prev').click();
  assert.equal(month.textContent, '2026년 12월');
  assert.equal(current.hidden, false);
  current.focus();
  current.click(0);
  assert.equal(month.textContent, '2027년 1월');
  assert.equal(current.hidden, true);
  assert.equal(app.focused(), month);
  assert.equal(list.querySelector('details'), week);
  assert.equal(list.querySelector('.filter-chip'), filter);
});

test('applied rows stay visible while each filter independently restores upcoming rows', async () => {
  const app = appFixture('', { saved: {
    'ipo-applied': '[77]', 'ipo-my-brokers': '["NH투자증권"]', 'ipo-filter-mine': '1', 'ipo-filter-nospac': '1',
  } });
  await app.load([{ ...A, is_spac: true }, { ...A, no: 88, is_spac: true, underwriters: ['NH투자증권'] }, { ...A, no: 99 }]);
  const list = app.get('list');
  assert.match(list.children[0].textContent, /^신청한 청약 · 1개/);
  assert.deepEqual(list.children[1].children.map(child => child.className), ['upcoming-title', 'list-filters']);
  assert.equal(list.querySelector('details'), null);
  assert.equal(list.querySelector('.msg').textContent, '필터에 맞는 종목이 없어요.');
  assert.deepEqual(list.children[1].children[1].children.map(child => child.textContent), ['내 증권사만', '스팩 숨기기']);
  list.querySelector('#filter-noSpac').click(0);
  assert.equal(list.querySelector('.msg'), null);
  assert.equal(list.querySelectorAll('.row').length, 2);
  assert.equal(list.querySelector('#filter-mine').getAttribute('aria-pressed'), 'true');
  assert.equal(app.focused(), list.querySelector('#filter-noSpac'));
  assert.deepEqual(calendar.readListFilters({ getItem: key => app.storage.get(key) }), { mine: true, noSpac: false });
  list.querySelector('#filter-mine').click(0);
  assert.equal(list.querySelectorAll('.row').length, 3);
  assert.ok(list.querySelectorAll('.filter-chip').every(chip => chip.getAttribute('aria-pressed') === 'false'));
  assert.equal(app.focused(), list.querySelector('#filter-mine'));
  assert.deepEqual(calendar.readListFilters({ getItem: key => app.storage.get(key) }), { mine: false, noSpac: false });
});

test('an active filter keeps the ordinary empty message when there are no upcoming subscriptions', async () => {
  const app = appFixture('', { saved: { 'ipo-filter-nospac': '1' } });
  await app.load([{ ...A, is_spac: true, sub_start: '2027-01-05', sub_end: '2027-01-06' }]);
  const list = app.get('list');
  assert.equal(list.querySelector('.msg').textContent, '30일 안에 청약이 없어요.');
  assert.equal(list.querySelector('#filter-noSpac').getAttribute('aria-pressed'), 'true');
  list.querySelector('#filter-noSpac').click(0);
  assert.equal(list.querySelector('.msg').textContent, '30일 안에 청약이 없어요.');
});

test('filter buttons keep their labels and focus while a manually closed week disappears and returns', async () => {
  const app = appFixture('', { saved: { 'ipo-my-brokers': '["NH투자증권"]' } });
  await app.load([{ ...A, is_spac: true, underwriters: ['NH투자증권'] }]);
  const list = app.get('list');
  const week = list.querySelector('details');
  week.open = false;
  week.dispatchEvent(new Event('toggle'));

  for (const [id, label, storageKey] of [
    ['filter-mine', '내 증권사만', 'ipo-filter-mine'],
    ['filter-noSpac', '스팩 숨기기', 'ipo-filter-nospac'],
  ]) {
    const button = list.querySelector(`#${id}`);
    assert.equal(button.tag, 'button');
    assert.equal(button.textContent, label);
    assert.equal(button.getAttribute('aria-pressed'), 'false');
    assert.equal(button.querySelector('.filter-check').getAttribute('aria-hidden'), 'true');
    button.click(0);
    const updated = list.querySelector(`#${id}`);
    assert.equal(updated.textContent, label);
    assert.equal(updated.getAttribute('aria-pressed'), 'true');
    assert.equal(app.focused(), updated);
    assert.equal(app.storage.get(storageKey), '1');
  }
  assert.equal(list.querySelector('details'), null);
  assert.equal(list.querySelector('.msg').textContent, '필터에 맞는 종목이 없어요.');
  list.querySelector('#filter-noSpac').click(0);
  assert.equal(list.querySelector('details').getAttribute('open'), undefined);
  assert.equal(list.querySelector('#filter-mine').getAttribute('aria-pressed'), 'true');
  assert.equal(list.querySelector('#filter-noSpac').getAttribute('aria-pressed'), 'false');
});

test('past result rows show listing dates below their name and the return at the end', async () => {
  const app = appFixture('#past');
  await app.load([
    { ...A, name: '래블업', sub_start: '2026-10-22', sub_end: '2026-10-23', listing_date: '2026-11-03', first_close: 14170, final_price: 19000 },
    { ...A, no: 88, first_close: 10000, final_price: 10000 },
  ]);
  const results = app.get('closed-list');
  assert.deepEqual(results.querySelectorAll('.result-month').map(m => m.textContent), ['2026년 11월 · 1개', '상장일 미정 · 1개']);
  const rows = results.querySelectorAll('.row');
  assert.deepEqual(rows.map(row => row.querySelector('.meta').textContent), ['11/3 상장', '상장일 미정']);
  assert.equal(rows[0].children.at(-1).textContent, '-25%');
});

test('detail shows a single explanation after the signal table when several values are missing', async () => {
  const app = appFixture('#77');
  await app.load([{ ...A, sub_start: '2026-11-23', sub_end: '2026-11-24', inst_competition: 850, signals: [
    sig('lockup', '의무보유확약', null, null, '5% 미만'),
    sig('float', '유통가능물량', null, null, '35% 이상'),
  ] }]);
  const detail = app.get('detail');
  const table = detail.querySelector('.sig');
  const section = detail.querySelectorAll('.sec').find(s => s.children.includes(table));
  assert.deepEqual(table.querySelectorAll('.rule').map(cell => cell.textContent), ['5% 미만', '35% 이상']);
  const notes = detail.querySelectorAll('.signal-note');
  assert.equal(notes.length, 1);
  const [note] = notes;
  assert.equal(note.textContent, '‘확인 불가’는 공개 자료에서 값을 찾지 못한 항목이에요.');
  assert.equal(section.children.at(-1), note);
});

test('bar spans month boundary', () => {
  assert.deepEqual(barsForMonth([A], 2026, 11).map(b => [b.start, b.end]), [['2026-11-27', '2026-11-30']]);
  const dec = [{ ...A, sub_end: '2026-12-01' }];
  assert.deepEqual(barsForMonth(dec, 2026, 11).map(b => [b.start, b.end]), [['2026-11-27', '2026-11-30']]);
  assert.deepEqual(barsForMonth(dec, 2026, 12).map(b => [b.start, b.end]), [['2026-12-01', '2026-12-01']]);
});

test('bar segments keep continuation edges at month and week boundaries', () => {
  const span = [{ ...A, sub_start: '2026-11-30', sub_end: '2026-12-02' }];
  const edges = (ipos, month, week) => calendar.barsForWeek(barsForMonth(ipos, 2026, month), monthGrid(2026, month).at(week))
    .map(({ c0, c1, contL, contR }) => [c0, c1, contL, contR]);
  assert.deepEqual(edges(span, 11, -1), [[0, 0, false, true]]);
  assert.deepEqual(edges(span, 12, 0), [[1, 2, true, false]]);
  assert.deepEqual(edges([A], 11, -2), [[4, 6, false, true]]);
  assert.deepEqual(edges([A], 11, -1), [[0, 0, true, false]]);
  assert.deepEqual(edges([{ ...A, sub_start: A.sub_end }], 11, -1), [[0, 0, false, false]]);
});

test('bar carries display fields', () => {
  const [b] = barsForMonth([A], 2026, 11);
  assert.deepEqual([b.no, b.name, b.flagCount, b.isSpac], [77, 'A', 2, false]);
});

test('monthGrid starts Monday and pads with empty strings', () => {
  const g = monthGrid(2026, 11);
  assert.equal(g[0][6], '2026-11-01');
  assert.deepEqual(g[0].slice(0, 6), ['', '', '', '', '', '']);
  assert.ok(g.every(w => w.length === 7));
  assert.equal(g.flat().filter(Boolean).length, 30);
});

test('ipo without dates is skipped', () => {
  assert.equal(barsForMonth([{ no: 1, name: 'x' }], 2026, 11).length, 0);
  assert.equal(listForMonth([{ no: 1, name: 'x' }], 2026, 11).length, 0);
});

test('ipo outside the month is not shown', () => {
  assert.equal(barsForMonth([A], 2026, 10).length, 0);
});

test('listForMonth sorted by start date', () => {
  const b = { ...A, no: 5, name: 'B', sub_start: '2026-11-02', sub_end: '2026-11-03' };
  assert.deepEqual(listForMonth([A, b], 2026, 11).map(i => i.name), ['B', 'A']);
});

import { badgeInfo, staleHours, patternSummary } from './calendar.js';

const base = { is_spac: false, inst_competition: 800, flag_count: 0, unknown_count: 0 };

test('badgeInfo: no flags, nothing unknown', () => {
  assert.deepEqual(badgeInfo(base), { text: '신호 없음', tone: '' });
});
test('badgeInfo: one unknown is stated next to "no signal"', () => {
  assert.deepEqual(badgeInfo({ ...base, unknown_count: 1 }), { text: '신호 없음 · 확인 불가 1', tone: '' });
});
test('badgeInfo: mostly unknown is grey, never "no signal"', () => {
  assert.deepEqual(badgeInfo({ ...base, unknown_count: 4 }), { text: '확인 불가 4', tone: 'wait' });
});
test('badgeInfo: caution starts at two risk signals without a warning', () => {
  assert.deepEqual(badgeInfo({ ...base, flag_count: 1, unknown_count: 1 }), { text: '신호 1개', tone: 'wait' });
  assert.deepEqual(badgeInfo({ ...base, flag_count: 2, unknown_count: 1 }), { text: '신호 2개', tone: 'caution' });
  assert.deepEqual(badgeInfo({ ...base, flag_count: 5, warning: 'warn' }), { text: '⚠ 하락 경고', tone: 'risk' });
});
test('badgeInfo: waiting and spac', () => {
  assert.deepEqual(badgeInfo({ ...base, inst_competition: null }), { text: null, tone: 'none', schedule: null });
  assert.deepEqual(badgeInfo({ ...base, is_spac: true }), { text: '스팩', tone: 'spac' });
});

test('badgeInfo: a pending demand forecast supplies a KST schedule note without a badge', () => {
  const ipo = { ...base, inst_competition: null, demand_start: '2026-12-02', demand_end: '2026-12-08' };
  assert.deepEqual(badgeInfo(ipo, '2026-12-01'), { text: null, tone: 'none', schedule: '수요예측 12/2' });
  for (const today of ['2026-12-02', '2026-12-05', '2026-12-08']) {
    assert.deepEqual(badgeInfo(ipo, today), { text: null, tone: 'none', schedule: '수요예측 중' });
  }
  assert.deepEqual(badgeInfo(ipo, '2026-12-09'), { text: null, tone: 'none', schedule: '대기 중' });
  assert.deepEqual(badgeInfo(ipo), { text: null, tone: 'none', schedule: null });
  assert.equal(badgeInfo({ ...ipo, inst_competition: 100 }, '2026-11-24').text, '신호 없음');
});

test('badgeInfo: omit the schedule without any valid demand date', () => {
  const ipo = { ...base, inst_competition: null, demand_start: '2026-12-02', demand_end: '2026-12-08' };
  for (const demand_start of [null, '2026-12-2', '2027-02-30', '미정']) {
    assert.equal(badgeInfo({ ...ipo, demand_start, demand_end: null }, '2026-11-24').schedule, null);
  }
  assert.equal(badgeInfo({ ...ipo, demand_end: null }, '2026-11-24').schedule, '수요예측 12/2');
  assert.equal(badgeInfo({ ...ipo, demand_end: '2026-12-32' }, '2026-12-05').schedule, '대기 중');
  assert.equal(badgeInfo({ ...ipo, demand_start: null }, '2026-12-05').schedule, '대기 중');
});
test('staleHours counts whole hours since update', () => {
  assert.equal(staleHours('2026-11-17T08:00:00+09:00', Date.parse('2026-11-18T00:00:00+09:00')), 16);
  assert.equal(staleHours('garbage', Date.now()), null);
});

test('badgeInfo: model warning shows even when signals are few', () => {
  const warn = { ...base, flag_count: 1, prediction: { prob: { warn: true } } };
  assert.deepEqual(badgeInfo(warn), { text: '⚠ 하락 경고', tone: 'risk' });
  const openWarn = { ...base, prediction: { prob: { warn: false }, open_down: { warn: true } } };
  assert.deepEqual(badgeInfo(openWarn), { text: '⚠ 하락 경고', tone: 'risk' });
});

test('badgeInfo: after subscription the open-price judgment replaces the pre-subscription one', () => {
  const calmAfter = { ...base, flag_count: 1, prediction: { prob: { warn: true }, open_down: { warn: false } } };
  assert.deepEqual(badgeInfo(calmAfter), { text: '신호 1개', tone: 'wait' });
});

test('badgeInfo: warning level from the data wins', () => {
  assert.deepEqual(badgeInfo({ ...base, warning: 'strong' }), { text: '⚠ 강한 하락 경고', tone: 'risk' });
  assert.deepEqual(badgeInfo({ ...base, warning: 'warn', prediction: { prob: { warn: true } } }), { text: '⚠ 하락 경고', tone: 'risk' });
});

test('needsRefresh: only after the page has been loaded for 30 minutes or more', () => {
  const t0 = Date.parse('2026-11-18T10:00:00+09:00');
  assert.equal(needsRefresh(t0, t0 + 29 * 60 * 1000), false);
  assert.equal(needsRefresh(t0, t0 + 30 * 60 * 1000), true);
  assert.equal(needsRefresh(t0, t0 + 6 * 3600 * 1000), true);
});

test('needsRefresh: unknown load time or a clock that went backwards never loops reloads', () => {
  const now = Date.parse('2026-11-18T10:00:00+09:00');
  assert.equal(needsRefresh(null, now), false);
  assert.equal(needsRefresh(undefined, now), false);
  assert.equal(needsRefresh(now + 5000, now), false);
});

import { warnText } from './calendar.js';

test('warnText states counts when known, percentages for older data', () => {
  assert.equal(warnText({ caught: 10, warned: 16, n_down: 12, precision: 0.62, recall: 0.83 }, false),
    '경고 16개 중 10개 적중 · 하락 12개 중 10개 포착');
  assert.equal(warnText({ strong_caught: 7, strong_warned: 9, caught: 10, n_down: 12 }, true),
    '경고 9개 중 7개 적중 · 하락 12개 중 7개 포착');
  assert.equal(warnText({ precision: 0.62, recall: 0.83 }, false), '적중 62% · 하락의 83% 포착');
  assert.equal(warnText({}, false), null);
});

import { recordRows } from './calendar.js';

const model = (o = {}) => ({ saved: 3, resolved: 2, pending: 1, warned: 2, caught: 1, strong_warned: 1, strong_caught: 1, n_down: 2, early: true, ...o });

test('recordRows: one group per saved model with a plain-word title, rule and counts', () => {
  const r = recordRows({ since: '2026-11-18', pre: model(), post: model({ saved: 0, resolved: 0, pending: 0, warned: 0, caught: 0, n_down: 0 }) });
  assert.deepEqual(r.models, [{
    title: '청약 전 판단',
    rule: '첫날 마지막 가격이 공모가보다 낮으면 하락',
    rows: [
      ['하락 경고가 맞은 횟수', '경고 2번 중 1번'],
      ['강한 하락 경고가 맞은 횟수', '경고 1번 중 1번'],
      ['하락을 미리 알린 횟수', '하락 2번 중 1번'],
      ['결과를 기다리는 종목', '1개'],
    ],
  }]);
  assert.equal(r.early, true);
});

test('recordRows: no warning and no decline are stated in words, not as zero out of zero', () => {
  const post = model({ pending: 0, warned: 0, caught: 0, strong_warned: 0, strong_caught: 0, n_down: 0 });
  const [group] = recordRows({ post }).models;
  assert.equal(group.title, '청약 마감 뒤 판단');
  assert.equal(group.rule, '첫날 시작 가격이 공모가보다 낮으면 하락');
  assert.deepEqual(group.rows, [
    ['하락 경고가 맞은 횟수', '경고한 적 없음'],
    ['하락을 미리 알린 횟수', '하락한 종목 없음'],
  ]);
});

test('recordRows: nothing saved yet, or no ledger at all', () => {
  const none = model({ saved: 0, resolved: 0, pending: 0, warned: 0, caught: 0, strong_warned: 0, strong_caught: 0, n_down: 0 });
  assert.deepEqual(recordRows({ since: '2026-11-18', pre: none, post: none }).models, []);
  assert.equal(recordRows(null), null);
});

test('recordRows: unresolved predictions produce a pending total and no score rows', () => {
  const pre = model({ saved: 2, resolved: 0, pending: 2, warned: 0, caught: 0, n_down: 0 });
  const post = model({ saved: 1, resolved: 0, pending: 1, warned: 0, caught: 0, n_down: 0 });
  assert.deepEqual(recordRows({ pre, post }), { models: [], early: true, waiting: 3 });
  const mixed = recordRows({ pre: model(), post });
  assert.equal(mixed.waiting, 0);
  assert.deepEqual(mixed.models[1].rows, [['결과를 기다리는 종목', '1개']]);
});

test('recordRows: enough declines drops the too-early note', () => {
  assert.equal(recordRows({ since: 'x', pre: model({ n_down: 10, early: false }), post: model({ saved: 0, early: false }) }).early, false);
});

test('record screen explains what is counted and shows each model under its own heading', async () => {
  const app = appFixture('#record');
  await app.load(undefined, { since: '2026-11-18', pre: model(), post: model() });
  const record = app.get('record');
  assert.equal(record.querySelector('.record-since').textContent, '11/18부터 상장 전에 저장해 둔 판단이 실제로 맞았는지 세어요.');
  assert.deepEqual(record.querySelectorAll('.record-model').map(el => el.textContent), ['청약 전 판단', '청약 마감 뒤 판단']);
  assert.equal(record.querySelectorAll('.record-rule').length, 2);
  assert.ok(record.textContent.includes('아직 사례가 적어서 잘 맞는지 판단하기 일러요.'));
});

test('record screen uses the same plain words when no result is in yet or nothing is saved', async () => {
  const waiting = appFixture('#record');
  await waiting.load(undefined, { pre: model({ saved: 2, resolved: 0, pending: 2 }) });
  assert.ok(waiting.get('record').textContent.includes('아직 결과가 나온 종목이 없어요 · 결과를 기다리는 종목 2개'));
  const empty = appFixture('#record');
  await empty.load(undefined, { pre: model({ saved: 0 }) });
  assert.ok(empty.get('record').textContent.includes('아직 저장해 둔 판단이 없어요.'));
});

import { verdictInfo } from './calendar.js';

test('badgeInfo: first-day results distinguish a gain, a loss and exactly zero', () => {
  assert.deepEqual(badgeInfo({ ...base, first_close: 6000, final_price: 10000, flag_count: 3 }), { text: '-40%', tone: 'loss' });
  assert.deepEqual(badgeInfo({ ...base, first_close: 16500, final_price: 10000 }), { text: '+65%', tone: 'gain' });
  assert.deepEqual(badgeInfo({ ...base, first_close: 10000, final_price: 10000 }), { text: '0%', tone: 'done' });
});

test('badgeInfo: a listed SPAC shows its result and a missing offer price never shows a warning', () => {
  assert.deepEqual(badgeInfo({ ...base, is_spac: true, first_close: 2200, final_price: 2000 }), { text: '+10%', tone: 'gain' });
  assert.deepEqual(badgeInfo({ ...base, warning: 'strong', first_close: 6000, final_price: null }), { text: '수익률 확인 불가', tone: 'done' });
});

const waiting = { ...base, inst_competition: null };
const counts = { warned: 15, caught: 10, n_down: 18, strong_warned: 10, strong_caught: 7 };

test('verdictInfo: strong warning is the headline only', () => {
  const ipo = { ...base, flag_count: 3, warning: 'strong', prediction: { prob: counts } };
  assert.deepEqual(verdictInfo(ipo), { text: '강한 하락 경고', tone: 'risk' });
});

test('verdictInfo: after the subscription the warning level still comes from the data', () => {
  const ipo = { ...base, warning: 'warn', prediction: { prob: counts, open_down: { warned: 16, caught: 10, n_down: 12 } } };
  assert.deepEqual(verdictInfo(ipo), { text: '하락 경고', tone: 'risk' });
});

test('verdictInfo: a warning without counts (older data) is still stated', () => {
  assert.deepEqual(verdictInfo({ ...base, warning: 'warn', prediction: { prob: {} } }), { text: '하락 경고', tone: 'risk' });
});

test('verdictInfo: no warning says so and keeps unknowns visible', () => {
  assert.deepEqual(verdictInfo({ ...base, flag_count: 1 }), { text: '하락 경고 없음', tone: '' });
  assert.deepEqual(verdictInfo({ ...base, unknown_count: 2 }), { text: '하락 경고 없음 · 확인 불가 2개', tone: '' });
});

test('verdictInfo: waiting, spac and listed stocks have no verdict line', () => {
  assert.deepEqual(verdictInfo(waiting), { text: '기관 수요예측 결과가 아직 없어요.', tone: 'wait' });
  assert.equal(verdictInfo({ ...base, is_spac: true }), null);
  assert.equal(verdictInfo({ ...base, first_close: 9000, final_price: 10000 }), null);
});

import { parseRoute } from './calendar.js';

const stocks = [{ no: 2352 }, { no: 2336 }];

test('parseRoute: no hash is the list view', () => {
  assert.deepEqual(parseRoute('', stocks), { view: 'list', no: null });
  assert.deepEqual(parseRoute('#', stocks), { view: 'list', no: null });
});

test('parseRoute: a known stock number opens its detail', () => {
  assert.deepEqual(parseRoute('#2352', stocks), { view: 'detail', no: 2352 });
});

test('parseRoute: an unknown stock number falls back to the list', () => {
  assert.deepEqual(parseRoute('#9999', stocks), { view: 'list', no: null });
  assert.deepEqual(parseRoute('#2352', []), { view: 'list', no: null });
});

test('parseRoute: #record opens the live record', () => {
  assert.deepEqual(parseRoute('#record', stocks), { view: 'record', no: null });
  assert.deepEqual(parseRoute('#record', []), { view: 'record', no: null });
});

test('parseRoute: #past opens closed subscriptions with or without any data', () => {
  assert.deepEqual(parseRoute('#past', stocks), { view: 'past', no: null });
  assert.deepEqual(parseRoute('#past', []), { view: 'past', no: null });
});

test('parseRoute: malformed values never open a detail', () => {
  for (const bad of ['#abc', '#2352abc', '#-5', '#1.5', '#0x10', '#2352/x', '#RECORD', 'record', '#%E0%A4%A']) {
    assert.deepEqual(parseRoute(bad, stocks), { view: 'list', no: null }, bad);
  }
  assert.deepEqual(parseRoute(undefined, stocks), { view: 'list', no: null });
  assert.deepEqual(parseRoute(null, null), { view: 'list', no: null });
});

import { groupForList, readApplied, saveApplied, appliedAvailable, toggleApplied, listingLabel } from './calendar.js';

const TODAY = '2026-11-18';
const mk = (no, sub_start, sub_end, extra = {}) => ({ no, name: `S${no}`, sub_start, sub_end, listing_date: null, ...extra });
const SET = [
  mk(1, '2026-11-16', '2026-11-17', { listing_date: '2026-11-26' }),                         // applied, not listed
  mk(2, '2026-11-02', '2026-11-03', { listing_date: '2026-11-10', first_close: 12000, final_price: 10000 }), // applied, listed
  mk(3, '2026-11-16', '2026-11-17', { listing_date: '2026-11-26' }),                         // not applied, closed, not listed
  mk(4, '2026-11-18', '2026-11-19'),                                                          // deadline is today
  mk(5, '2026-11-25', '2026-11-26'),
  mk(6, '2026-11-27', '2026-11-30', { is_spac: true }),
  mk(7, '2026-11-30', '2026-12-02'),                                                          // spans two months
  mk(8, '2026-11-25', '2026-11-26', { listing_date: '2026-12-03' }),                         // applied, still open
];
const nos = list => list.map(i => i.no);
const APPLIED = new Set([1, 2, 8]);

test('groupForList: applied stocks that have not listed are ordered by listing date', () => {
  assert.deepEqual(nos(groupForList(SET, TODAY, APPLIED).applied), [1, 8]);
});

test('groupForList: upcoming is sorted by subscription start, spacs included, applied stocks excluded', () => {
  assert.deepEqual(nos(groupForList(SET, TODAY, APPLIED).upcoming), [4, 5, 6, 7]);
});

test('groupForList: empty groups are empty arrays; applied without a listing date goes last', () => {
  assert.deepEqual(groupForList([], TODAY, new Set()), { applied: [], upcoming: [] });
  const g = groupForList([mk(9, '2026-11-16', '2026-11-17'), mk(1, '2026-11-16', '2026-11-17', { listing_date: '2026-11-26' })], TODAY, new Set([9, 1]));
  assert.deepEqual(nos(g.applied), [1, 9]);
  assert.deepEqual(groupForList([{ no: 1, name: 'x' }], TODAY, new Set()).upcoming, []);
});

function memStore() {
  const mem = new Map();
  return { getItem: k => mem.get(k) ?? null, setItem: (k, v) => mem.set(k, String(v)), removeItem: k => mem.delete(k) };
}
const broken = { getItem() { throw new Error('blocked'); }, setItem() { throw new Error('blocked'); }, removeItem() { throw new Error('blocked'); } };

test('applied storage: empty by default, round trip, junk and blocked storage are safe', () => {
  const s = memStore();
  assert.deepEqual([...readApplied(s)], []);
  saveApplied(s, new Set([5, 3]));
  assert.deepEqual([...readApplied(s)].sort(), [3, 5]);
  s.setItem('ipo-applied', '{not json');
  assert.deepEqual([...readApplied(s)], []);
  s.setItem('ipo-applied', '{"a":1}');
  assert.deepEqual([...readApplied(s)], []);
  s.setItem('ipo-applied', '[1,"x",null,2.5,7]');
  assert.deepEqual([...readApplied(s)], [1, 7]);
  assert.deepEqual([...readApplied(broken)], []);
  assert.deepEqual([...readApplied(undefined)], []);
  assert.doesNotThrow(() => saveApplied(broken, new Set([1])));
});

test('appliedAvailable: only when the storage really works', () => {
  assert.equal(appliedAvailable(memStore()), true);
  assert.equal(appliedAvailable(broken), false);
  assert.equal(appliedAvailable(undefined), false);
});

test('toggleApplied adds and removes without touching the original', () => {
  const a = new Set([1]);
  const b = toggleApplied(a, 2);
  assert.deepEqual([...a], [1]);
  assert.deepEqual([...b].sort(), [1, 2]);
  assert.deepEqual([...toggleApplied(b, 1)], [2]);
});

test('listingLabel: the sell day, or unknown', () => {
  assert.equal(listingLabel({ listing_date: '2026-11-26' }), '11/26 상장');
  assert.equal(listingLabel({ listing_date: '2026-12-03' }), '12/3 상장');
  assert.equal(listingLabel({}), '상장일 미정');
});

import { listingAlarms, nativeAlarms } from './calendar.js';

const alarmFixture = JSON.parse(readFileSync(new URL('../tests/fixtures/alarms_case.json', import.meta.url), 'utf8'));

test('nativeAlarms: shared Android fixture', () => {
  const { ipos, applied, myBrokers, now, expected } = alarmFixture;
  assert.deepEqual(nativeAlarms(ipos, new Set(applied), new Set(myBrokers), now), expected);
});

test('nativeAlarms: no selected brokers leaves listing alarms only', () => {
  const { ipos, applied, now, expected } = alarmFixture;
  assert.deepEqual(nativeAlarms(ipos, new Set(applied), new Set(), now),
    expected.filter(alarm => alarm.id === alarm.no));
});

const L = (no, listing_date, extra = {}) => ({ no, name: `S${no}`, listing_date, final_price: 19000, ...extra });
const NOV30 = '2026-11-30';

test('listingAlarms: a marked stock is alarmed at 08:30 KST on its listing day', () => {
  const [a] = listingAlarms([L(7, NOV30)], new Set([7]), '2026-11-18T17:35:00+09:00');
  assert.deepEqual(a, {
    id: 7, no: 7, at: '2026-11-30T08:30:00+09:00',
    title: '공모주 달력', body: '오늘 S7 상장 · 공모가 19,000원',
  });
});

test('listingAlarms: the listing-day boundary is 08:30 sharp (an alarm in the past is dropped)', () => {
  const run = now => listingAlarms([L(7, NOV30)], new Set([7]), now).length;
  assert.equal(run('2026-11-30T08:29:59+09:00'), 1);
  assert.equal(run('2026-11-30T08:30:00+09:00'), 0);
  assert.equal(run('2026-11-30T09:10:00+09:00'), 0);
  assert.equal(run('2026-12-01T00:00:00+09:00'), 0);
  assert.equal(run('2026-11-29T23:29:00Z'), 1);  // UTC input is compared as an instant: 23:29Z = 08:29 KST
  assert.equal(run('2026-11-29T23:31:00Z'), 0);  // 23:31Z = 08:31 KST
});

test('listingAlarms: not marked, marked off, or no listing date means no alarm', () => {
  const now = '2026-11-18T10:00:00+09:00';
  assert.deepEqual(listingAlarms([L(7, NOV30)], new Set(), now), []);
  assert.deepEqual(listingAlarms([L(7, NOV30)], new Set([8]), now), []);
  assert.deepEqual(listingAlarms([L(7, null)], new Set([7]), now), []);
  assert.deepEqual(listingAlarms([{ no: 7, name: 'x' }], new Set([7]), now), []);
  assert.deepEqual(listingAlarms([L(7, '11/30')], new Set([7]), now), []);
});

test('listingAlarms: spacs that were marked get an alarm too; ids are the stock numbers; sorted by time', () => {
  const got = listingAlarms([L(9, '2026-12-03'), L(5, NOV30, { is_spac: true })], new Set([5, 9]), '2026-11-18T10:00:00+09:00');
  assert.deepEqual(got.map(a => [a.id, a.at]), [[5, '2026-11-30T08:30:00+09:00'], [9, '2026-12-03T08:30:00+09:00']]);
});

test('listingAlarms: the body is one line: name, price, warning; a missing price or warning leaves its part out', () => {
  const now = '2026-11-18T10:00:00+09:00';
  const body = extra => listingAlarms([L(7, NOV30, extra)], new Set([7]), now)[0].body;
  assert.equal(body({ warning: 'strong' }), '오늘 S7 상장 · 공모가 19,000원 · 강한 하락 경고');
  assert.equal(body({ warning: 'warn' }), '오늘 S7 상장 · 공모가 19,000원 · 하락 경고');
  assert.equal(body({}), '오늘 S7 상장 · 공모가 19,000원');
  assert.equal(body({ final_price: null, warning: 'strong' }), '오늘 S7 상장 · 강한 하락 경고');
  assert.equal(body({ final_price: null }), '오늘 S7 상장');
  assert.ok(!body({ warning: 'warn' }).includes('시초가 매도 준비'));
  assert.ok(listingAlarms([L(7, NOV30)], new Set([7]), now).every(a => a.title === '공모주 달력'));
});

test('listingAlarms: a bad clock value yields nothing instead of throwing', () => {
  assert.deepEqual(listingAlarms([L(7, NOV30)], new Set([7]), 'garbage'), []);
  assert.deepEqual(listingAlarms([], new Set([7]), '2026-11-18T10:00:00+09:00'), []);
});

import { barLabel } from './calendar.js';

test('barLabel: a normal stock shows just its name', () => {
  assert.equal(barLabel({ name: '유캐스트', risk: false, applied: false }), '유캐스트');
});

test('barLabel: risk adds a warning mark, applied adds a check mark in front of it', () => {
  assert.equal(barLabel({ name: '유캐스트', risk: true, applied: false }), '⚠ 유캐스트');
  assert.equal(barLabel({ name: '유캐스트', risk: true, applied: true }), '✓ ⚠ 유캐스트');
  assert.equal(barLabel({ name: '유캐스트', risk: false, applied: true }), '✓ 유캐스트');
});

test('barLabel: continuation uses the same text before CSS decides whether to show it', () => {
  assert.equal(barLabel({ name: '유캐스트', risk: true, applied: true, continuationOneDay: true }), '✓ ⚠ 유캐스트');   // the old argument is ignored
});

test('barLabel: a spac (not risk) is just its name, no state words', () => {
  assert.equal(barLabel({ name: '신영스팩12호', risk: false, applied: false }), '신영스팩12호');
});

import { markToast } from './calendar.js';

test('markToast: in a browser the alarm is not available, and the toast says so', () => {
  assert.equal(markToast({ native: false, alarmOff: false, hasAlarm: false, hasListingDate: true }), '알림은 안드로이드 앱에서만 받을 수 있어요');
  assert.equal(markToast({ native: false, alarmOff: false, hasAlarm: false, hasListingDate: false }), '알림은 안드로이드 앱에서만 받을 수 있어요');
});

test('markToast: in the app, a scheduled alarm is confirmed', () => {
  assert.equal(markToast({ native: true, alarmOff: false, hasAlarm: true, hasListingDate: true }), '상장일 08:30에 알림으로 알려드릴게요, 몇 분 늦을 수 있어요');
});

test('markToast: in the app with notifications switched off it says so', () => {
  assert.equal(markToast({ native: true, alarmOff: true, hasAlarm: true, hasListingDate: true }), '알림이 꺼져 있어요');
});

test('markToast: in the app, a stock without a listing date gets a promise instead of silence', () => {
  assert.equal(markToast({ native: true, alarmOff: false, hasAlarm: false, hasListingDate: false }), '상장일이 정해지면 08:30에 알림을 예약할게요');
  assert.equal(markToast({ native: true, alarmOff: true, hasAlarm: false, hasListingDate: false }), '상장일이 정해지면 08:30에 알림을 예약할게요');
});

test('markToast: in the app, a listing date that is already past gets no toast', () => {
  assert.equal(markToast({ native: true, alarmOff: false, hasAlarm: false, hasListingDate: true }), null);
});

test('badgeInfo: "risk" means a pre-listing decline warning only (strong, warn, or the model warning)', () => {
  assert.equal(badgeInfo({ ...base, warning: 'strong' }).tone, 'risk');
  assert.equal(badgeInfo({ ...base, warning: 'warn' }).tone, 'risk');
  assert.equal(badgeInfo({ ...base, prediction: { prob: { warn: true } } }).tone, 'risk');
  assert.equal(badgeInfo({ ...base, flag_count: 4 }).tone, 'caution');
  assert.equal(badgeInfo({ ...base, first_close: 5000, final_price: 10000, warning: 'strong' }).tone, 'loss');
});

import { dayStatus } from './calendar.js';

const DS = (o = {}) => ({ no: 1, name: 'S', sub_start: '2026-11-18', sub_end: '2026-11-19', listing_date: '2026-11-30', first_close: null, ...o });

test('dayStatus: listing today (not yet listed) comes first', () => {
  assert.equal(dayStatus(DS({ listing_date: '2026-11-19', sub_end: '2026-11-19' }), '2026-11-19'), '오늘 상장');
});

test('dayStatus: listing tomorrow', () => {
  assert.equal(dayStatus(DS({ sub_start: '2026-11-10', sub_end: '2026-11-11', listing_date: '2026-11-20' }), '2026-11-19'), '내일 상장');
});

test('dayStatus: the last subscription day', () => {
  assert.equal(dayStatus(DS({ sub_start: '2026-11-18', sub_end: '2026-11-19' }), '2026-11-19'), '오늘 마감');
});

test('dayStatus: the first subscription day (a one-day subscription is the deadline day)', () => {
  assert.equal(dayStatus(DS({ sub_start: '2026-11-19', sub_end: '2026-11-20' }), '2026-11-19'), '오늘 청약 시작');
  assert.equal(dayStatus(DS({ sub_start: '2026-11-19', sub_end: '2026-11-19' }), '2026-11-19'), '오늘 마감');
});

test('dayStatus: nothing special, listed stocks, missing dates', () => {
  assert.equal(dayStatus(DS({ sub_start: '2026-11-25', sub_end: '2026-11-26', listing_date: null }), '2026-11-19'), null);
  assert.equal(dayStatus(DS({ sub_start: '2026-11-17', sub_end: '2026-11-20', listing_date: null }), '2026-11-19'), null);  // in the middle of a 4-day subscription
  assert.equal(dayStatus(DS({ listing_date: '2026-11-19', first_close: 12000 }), '2026-11-19'), null);  // already listed
  assert.equal(dayStatus({ no: 1, name: 'x' }, '2026-11-19'), null);
});

test('dayStatus: tomorrow is computed as a calendar day across month and year ends', () => {
  assert.equal(dayStatus(DS({ listing_date: '2026-12-01' }), '2026-11-30'), '내일 상장');
  assert.equal(dayStatus(DS({ listing_date: '2027-01-01' }), '2026-12-31'), '내일 상장');
  assert.equal(dayStatus(DS({ listing_date: '2028-02-29' }), '2028-02-28'), '내일 상장');  // leap day
  assert.equal(dayStatus(DS({ listing_date: '2026-03-01' }), '2026-02-28'), '내일 상장');  // no leap day
});

import { listingMarks } from './calendar.js';

const LM = (no, listing_date, extra = {}) => ({ no, name: `S${no}`, listing_date, ...extra });

test('listingMarks: only stocks the user applied for, with a listing date inside the month', () => {
  const ipos = [LM(1, '2026-11-30'), LM(2, '2026-11-20'), LM(3, '2026-12-02'), LM(4, null), LM(5, '2026-10-22')];
  assert.deepEqual(listingMarks(ipos, new Set([1, 3, 4, 5]), 2026, 11).map(m => m.no), [1]);
  assert.deepEqual(listingMarks(ipos, new Set([1, 2, 3, 4, 5]), 2026, 12).map(m => m.no), [3]);
});

test('listingMarks: stocks not applied for are left out', () => {
  assert.deepEqual(listingMarks([LM(1, '2026-11-30')], new Set(), 2026, 11), []);
  assert.deepEqual(listingMarks([LM(1, '2026-11-30')], new Set([9]), 2026, 11), []);
});

test('listingMarks: month boundaries are inclusive', () => {
  const ipos = [LM(1, '2026-11-01'), LM(2, '2026-11-30'), LM(3, '2026-12-01'), LM(4, '2026-10-31')];
  assert.deepEqual(listingMarks(ipos, new Set([1, 2, 3, 4]), 2026, 11).map(m => m.no), [1, 2]);
});

test('listingMarks: a listed stock carries listed: true and no risk; the shape is {no, name, date, listed, risk}', () => {
  const [m] = listingMarks([LM(7, '2026-11-10', { first_close: 12000 })], new Set([7]), 2026, 11);
  assert.deepEqual(m, { no: 7, name: 'S7', date: '2026-11-10', listed: true, risk: false });
  const [n] = listingMarks([LM(8, '2026-11-26')], new Set([8]), 2026, 11);
  assert.equal(n.listed, false);
});

test('listingMarks: sorted by date, then stock number; two stocks on the same day both appear', () => {
  const ipos = [LM(9, '2026-11-26'), LM(3, '2026-11-26'), LM(5, '2026-11-20')];
  assert.deepEqual(listingMarks(ipos, new Set([9, 3, 5]), 2026, 11).map(m => [m.date, m.no]), [['2026-11-20', 5], ['2026-11-26', 3], ['2026-11-26', 9]]);
});

import { barTone } from './calendar.js';

const BT = (o = {}) => ({ no: 1, name: 'S', sub_start: '2026-11-17', sub_end: '2026-11-20', inst_competition: 800, flag_count: 0, unknown_count: 0, is_spac: false, ...o });

test('barTone: a stock still to come is blue (empty class) whatever its signals: waiting, signals only, none, spac', () => {
  assert.equal(barTone(BT(), '2026-11-19'), '');
  assert.equal(barTone(BT({ inst_competition: null }), '2026-11-19'), '');       // waiting for the demand result
  assert.equal(barTone(BT({ flag_count: 3 }), '2026-11-19'), '');                // signals without a warning
  assert.equal(barTone(BT({ unknown_count: 4 }), '2026-11-19'), '');
  assert.equal(barTone(BT({ is_spac: true, sub_end: '2026-11-25' }), '2026-11-19'), '');
});

test('barTone: a decline warning is the only thing that turns a coming bar red', () => {
  assert.equal(barTone(BT({ warning: 'strong' }), '2026-11-19'), 'risk');
  assert.equal(barTone(BT({ warning: 'warn' }), '2026-11-19'), 'risk');
  assert.equal(barTone(BT({ prediction: { prob: { warn: true } } }), '2026-11-19'), 'risk');
});

test('barTone: on the deadline day the stock still counts as coming (a warning stays red)', () => {
  assert.equal(barTone(BT({ sub_end: '2026-11-19', warning: 'strong' }), '2026-11-19'), 'risk');
  assert.equal(barTone(BT({ sub_end: '2026-11-19' }), '2026-11-19'), '');
});

test('barTone: the day after the deadline every bar is "done" (grey), warned, waiting or spac alike', () => {
  assert.equal(barTone(BT({ sub_end: '2026-11-18', warning: 'strong' }), '2026-11-19'), 'done');
  assert.equal(barTone(BT({ sub_end: '2026-11-18', inst_competition: null }), '2026-11-19'), 'done');
  assert.equal(barTone(BT({ is_spac: true, sub_end: '2026-11-18' }), '2026-11-19'), 'done');
});

test('barTone: a listed stock is "done"', () => {
  assert.equal(barTone(BT({ first_close: 12000, final_price: 10000 }), '2026-11-19'), 'done');
  assert.equal(barTone(BT({ first_close: 12000, final_price: 10000, sub_end: '2026-11-18' }), '2026-11-19'), 'done');
});

import { offerInfoRows } from './calendar.js';

const UC = {
  final_price: 19000, band_low: 19000, band_high: 23000, retail_deposit_pct: 50, refund_date: '2026-11-23',
  offer_amount_mil: 15200, total_shares: 800000, retail_shares: 200000, industry: '소프트웨어',
  brokers: [
    { name: '유진투자증권', shares: 160000, limit_text: '16,000 ~ 20,000 주', limit_max: 20000 },
    { name: '신영증권', shares: 40000, limit_text: '1,300 주', limit_max: 1300 },
  ],
  revenue_mil: 12345, net_income_mil: -3600, demand_start: '2026-11-09', demand_end: '2026-11-13', inst_count: 150,
};

test('factGrid: a price without a band is shown plainly; a band without an exact price is "확정 전"', () => {
  assert.equal(factGrid({ final_price: 8000 }, '2026-11-10')[0].v, '8,000원');
  assert.deepEqual(factGrid({ band_low: 10500, band_high: 13000 }, '2026-11-10')[0], { k: '공모가', v: '10,500~13,000원', s: '확정 전', unknown: false, today: false });
});

test('offerInfoRows: amount, shares, brokers, industry, financials, demand period, institutions', () => {
  const rows = offerInfoRows({ ...UC, retail_competition: 128.456, inst_count: 150 });
  assert.deepEqual(rows, [
    { k: '공모금액', v: '152억 원' },
    { k: '공모주식', v: '총 800,000주 · 일반 200,000주 (25%)' },
    { k: '유진투자증권', v: '160,000주 · 한도 16,000~20,000주' },
    { k: '신영증권', v: '40,000주 · 한도 1,300주' },
    { k: '업종', v: '소프트웨어' },
    { k: '매출액', v: '123억 원' },
    { k: '순이익', v: '-36억 원' },
    { k: '수요예측', v: '11/9~11/13', tip: 'demand' },
    { k: '참여 기관', v: '150곳' },
    { k: '일반청약 경쟁률', v: '128.46:1', tip: 'retail_competition' },
  ]);
});

test('offerInfoRows: rows without a value are left out; nothing known gives no rows', () => {
  assert.deepEqual(offerInfoRows({ no: 1, name: 'x' }), []);
  const rows = offerInfoRows({ offer_amount_mil: 40000, brokers: [] });
  assert.deepEqual(rows, [{ k: '공모금액', v: '400억 원' }]);
  assert.deepEqual(offerInfoRows({ total_shares: 5000000 }), [{ k: '공모주식', v: '총 5,000,000주' }]);
  assert.deepEqual(offerInfoRows({ brokers: [{ name: '가증권', shares: 10000, limit_text: '-', limit_max: null }] }), [{ k: '가증권', v: '10,000주' }]);
});

test('offerInfoRows: a large amount gets a thousands separator', () => {
  assert.equal(offerInfoRows({ offer_amount_mil: 152000 })[0].v, '1,520억 원');
});

test('factGrid: a band whose ends are equal (a spac) is shown as one price, not "2,000~2,000"', () => {
  assert.equal(factGrid({ band_low: 2000, band_high: 2000 }, '2026-11-10')[0].v, '2,000원');
  assert.equal(factGrid({ final_price: 2000, band_low: 2000, band_high: 2000 }, '2026-11-10')[0].s, '희망 2,000원');
});

test('offerInfoRows: a retail share that is still a range is shown as a range, without a percentage', () => {
  const rows = offerInfoRows({ total_shares: 2170000, retail_shares: 542500, retail_shares_high: 651000 });
  assert.deepEqual(rows, [{ k: '공모주식', v: '총 2,170,000주 · 일반 542,500~651,000주' }]);
  assert.equal(offerInfoRows({ total_shares: 800000, retail_shares: 200000, retail_shares_high: null })[0].v, '총 800,000주 · 일반 200,000주 (25%)');
});

test('offerInfoRows: a broker limit shows the range, a single number, or nothing', () => {
  const rows = offerInfoRows({ brokers: [
    { name: 'A증권', shares: 160000, limit_text: '16,000 ~ 20,000 주', limit_max: 20000 },
    { name: 'B증권', shares: 40000, limit_text: '1,300 주', limit_max: 1300 },
    { name: 'C증권', shares: 10000, limit_text: '-', limit_max: null },
  ] });
  assert.deepEqual(rows.map(r => r.v), ['160,000주 · 한도 16,000~20,000주', '40,000주 · 한도 1,300주', '10,000주']);
});

test('offerInfoRows: small amounts keep one decimal and never print -0', () => {
  const v = mil => offerInfoRows({ offer_amount_mil: mil })[0].v;
  assert.equal(v(15200), '152억 원');
  assert.equal(offerInfoRows({ net_income_mil: -3556 })[0].v, '-36억 원');
  assert.equal(offerInfoRows({ net_income_mil: -30 })[0].v, '-0.3억 원');
  assert.equal(v(40), '0.4억 원');
  assert.equal(v(0), '0억 원');
  assert.equal(offerInfoRows({ net_income_mil: -1 })[0].v, '0억 원');   // rounds to 0.0: no "-0.0"
  assert.equal(offerInfoRows({ net_income_mil: -40 })[0].v, '-0.4억 원');
});

import { layoutWeek } from './calendar.js';

// The lane rule the calendar used before (one "last column" per lane), kept here as the reference for the regression test.
function oldLanes(barSegs) {
  const sorted = [...barSegs].sort((a, b) => a.c0 - b.c0 || a.c1 - b.c1);
  const laneEnd = [];
  return sorted.map(seg => {
    let lane = laneEnd.findIndex(end => end < seg.c0);
    if (lane < 0) { lane = laneEnd.length; laneEnd.push(-1); }
    laneEnd[lane] = seg.c1;
    return { seg, lane };
  });
}
const B = (c0, c1, id) => ({ c0, c1, id });
const M = (c0, id) => ({ c0, mark: { no: id } });
const lanesOf = (res, kind) => res.items.filter(i => (kind === 'mark' ? i.seg.mark : !i.seg.mark)).map(i => [i.seg.id ?? i.seg.mark.no, i.lane, i.c0, i.c1]);

test('layoutWeek (a): bars alone are laid out exactly like the old lane rule', () => {
  const bars = [B(0, 1, 'A'), B(1, 2, 'B'), B(2, 2, 'C'), B(3, 5, 'D')];
  const res = layoutWeek(bars, []);
  assert.deepEqual(lanesOf(res, 'bar'), [['A', 0, 0, 1], ['B', 1, 1, 2], ['C', 0, 2, 2], ['D', 0, 3, 5]]);
  assert.equal(res.lanes, 2);
  // many pseudo-random weeks: same lane for every bar as the old rule
  let seed = 7;
  const rnd = n => (seed = (seed * 1103515245 + 12345) % 2147483648) % n;
  for (let t = 0; t < 300; t++) {
    const segs = Array.from({ length: rnd(8) }, (_, k) => { const c0 = rnd(7); return B(c0, c0 + rnd(7 - c0), k); });
    const expected = oldLanes(segs).map(x => [x.seg.id, x.lane]);
    const got = layoutWeek(segs, []).items.map(i => [i.seg.id, i.lane]);
    assert.deepEqual(got, expected, JSON.stringify(segs));
  }
});

test('layoutWeek (b): a mark goes into the topmost lane whose day cell is free (no new lane)', () => {
  const res = layoutWeek([B(0, 1, 'A'), B(3, 4, 'B')], [M(2, 'm')]);
  assert.deepEqual(lanesOf(res, 'mark')[0].slice(0, 2), ['m', 0]);   // cell 2 is free in lane 0
  assert.equal(res.lanes, 1);
});

test('layoutWeek (c): a mark runs from its own day cell to the right over free cells, up to the last column', () => {
  const monday = layoutWeek([], [M(0, 'm')]);
  assert.deepEqual(lanesOf(monday, 'mark')[0], ['m', 0, 0, 6]);                 // (1) free to the right: all the way to column 6
  const open = layoutWeek([B(0, 0, 'A')], [M(3, 'm')]);
  assert.deepEqual(lanesOf(open, 'mark')[0], ['m', 0, 3, 6]);                   // (3) the empty cells after the month's last day are free too
});

test('layoutWeek (c2): the next cell taken by a bar stops the mark at its own cell; a taken cell further right stops it before that cell', () => {
  const next = layoutWeek([B(3, 4, 'B')], [M(2, 'm')]);
  assert.deepEqual(lanesOf(next, 'mark')[0], ['m', 0, 2, 2]);                   // (2) the bar starts in the very next cell: just its own cell
  const tight = layoutWeek([B(0, 1, 'A'), B(3, 4, 'B')], [M(2, 'm')]);
  assert.deepEqual(lanesOf(tight, 'mark')[0], ['m', 0, 2, 2]);                  // (2) lane 0: cells 0-1 and 3-4 taken: only its own cell
  const apart = layoutWeek([B(0, 1, 'A'), B(4, 5, 'B')], [M(2, 'm')]);
  assert.deepEqual(lanesOf(apart, 'mark')[0], ['m', 0, 2, 3]);                  // stops before the bar at 4
});

test('layoutWeek (d): when no lane has the day cell free a new lane is added', () => {
  const res = layoutWeek([B(0, 2, 'A'), B(1, 3, 'B')], [M(2, 'm')]);   // lane 0: 0-2, lane 1: 1-3: cell 2 taken in both
  assert.deepEqual(lanesOf(res, 'mark')[0], ['m', 2, 2, 6]);
  assert.equal(res.lanes, 3);
});

test('layoutWeek (e): two marks on the same day take two lanes; marks on different days share a lane (the first stops before the second)', () => {
  const same = layoutWeek([], [M(2, 'x'), M(2, 'y')]);
  assert.deepEqual(lanesOf(same, 'mark').map(m => [m[0], m[1]]), [['x', 0], ['y', 1]]);   // (4)
  assert.equal(same.lanes, 2);
  const apart = layoutWeek([], [M(1, 'x'), M(4, 'y')]);
  assert.deepEqual(lanesOf(apart, 'mark'), [['x', 0, 1, 3], ['y', 0, 4, 6]]);
  assert.equal(apart.lanes, 1);
});

test('layoutWeek (f): the number of lanes (0 when empty)', () => {
  assert.equal(layoutWeek([], []).lanes, 0);
  assert.equal(layoutWeek([B(0, 6, 'A')], []).lanes, 1);
  assert.equal(layoutWeek([B(0, 6, 'A'), B(0, 6, 'B'), B(0, 6, 'C')], [M(3, 'm')]).lanes, 4);
});


test('splitSegments: a value is cut at " · " only; a value without it stays one piece', () => {
  assert.deepEqual(splitSegments('하락 74% · 23개'), ['하락 74%', '23개']);
  assert.deepEqual(splitSegments('125,000원 (10주 250,000원의 50%) · 희망 상단 기준'), ['125,000원 (10주 250,000원의 50%)', '희망 상단 기준']);
  assert.deepEqual(splitSegments('A · B · C'), ['A', 'B', 'C']);
  assert.deepEqual(splitSegments('95,000원'), ['95,000원']);
  assert.deepEqual(splitSegments('하락·상승'), ['하락·상승']);   // a dot without spaces is not a separator
  assert.deepEqual(splitSegments(''), ['']);
  assert.deepEqual(splitSegments(null), ['']);
});


// --- detail screen: verdict header, fact grid, signal table ---
const sig = (key, label, value, flag, rule, severity) => ({ key, label, value, flag, rule, severity });
const UCAST_SIGNALS = [
  sig('price_position', '공모가 위치', 19000, true, '하단 이하', 0.0),
  sig('inst_competition', '기관 경쟁률', 173.4, true, '300대 1 미만', 0.42),
  sig('lockup', '의무보유확약', 0.57, true, '5% 미만', 0.886),
  sig('below_band', '하단 미만 신청', 56.17, true, '20% 이상', 1.81),
  sig('float', '유통가능물량', 36.81, true, '35% 이상', 0.05),
  sig('mood', '최근 시장 분위기', 0.6, true, '5/10 이상', 0.2),
];
const UCAST = { ...UC, no: 2352, first_close: null, inst_competition: 173.4, signals: UCAST_SIGNALS, warning: 'strong', flag_count: 6, unknown_count: 0,
  prediction: { open_down: { warn: true, warned: 10, caught: 7, strong_warned: 10, strong_caught: 7, n_down: 18 } }, sub_start: '2026-11-18', sub_end: '2026-11-19', listing_date: '2026-11-30' };
const UC2 = { ...UC, sub_start: '2026-11-18', sub_end: '2026-11-19', listing_date: '2026-11-30', first_close: null };

test('signalRows: risk first (largest severity first), then normal, then unknown; each row has value text and its rule', () => {
  const rows = signalRows({ signals: [
    sig('float', '유통가능물량', 20, false, '35% 이상', 0.57),
    sig('below_band', '하단 미만 신청', null, null, '20% 이상', null),
    sig('inst_competition', '기관 경쟁률', 173.4, true, '300대 1 미만', 1.73),
    sig('lockup', '의무보유확약', 0.57, true, '5% 미만', 8.77),
  ] });
  assert.deepEqual(rows.map(r => [r.label, r.text, r.rule, r.tone]), [
    ['의무보유확약', '0.57%', '5% 미만', 'risk'],
    ['기관 경쟁률', '173대 1', '300대 1 미만', 'risk'],
    ['유통가능물량', '20%', '35% 이상', 'ok'],
    ['하단 미만 신청', '확인 불가', '20% 이상', 'unknown'],
  ]);
});

test('signalRows: price position and market mood wording; old data without rule says 확인 불가 in the rule column', () => {
  const by = Object.fromEntries(signalRows(UCAST).map(r => [r.label, r]));
  assert.equal(by['공모가 위치'].text, '하단 확정');
  assert.equal(by['최근 시장 분위기'], undefined);   // the market mood is a reference line, not a signal row (see moodReference)
  assert.equal(signalRows({ signals: [{ key: 'price_position', label: '공모가 위치', value: 21000, flag: false }] })[0].text, '21,000원');
  const old = signalRows({ signals: [{ key: 'lockup', label: '의무보유확약', value: 0.57, flag: true }] })[0];
  assert.equal(old.rule, '확인 불가');
  assert.equal(old.tone, 'risk');
});

test('signalRows: without severity the original order of the risk rows is kept', () => {
  const rows = signalRows({ signals: [
    { key: 'lockup', label: 'A', value: 1, flag: true, rule: '5% 미만' },
    { key: 'float', label: 'B', value: 40, flag: true, rule: '35% 이상' },
  ] });
  assert.deepEqual(rows.map(r => r.label), ['A', 'B']);
});

test('trustText: the past hit record as a sentence', () => {
  assert.equal(trustText({ warned: 10, caught: 7, n_down: 18 }, false), '과거에 이 경고가 나온 10번 중 7번은 실제로 하락했어요');
  assert.equal(trustText({ strong_warned: 4, strong_caught: 3, warned: 10, caught: 7, n_down: 18 }, true), '과거에 이 경고가 나온 4번 중 3번은 실제로 하락했어요');
  assert.equal(trustText({ precision: 0.62, recall: 0.5 }, false), '과거에 이 경고가 나온 경우의 62%는 실제로 하락했어요');
  assert.equal(trustText({}, false), null);
});

test('verdictHeader: warning box, no-warning line, waiting, spac and listed stocks', () => {
  assert.deepEqual(verdictHeader(UCAST), { kind: 'warn', title: '강한 하락 경고', gauge: null, trust: '과거에 이 경고가 나온 10번 중 7번은 실제로 하락했어요', conflict: false, shift: null, predictionConflict: null });
  const calm = verdictHeader({ ...UCAST, warning: null, signals: [sig('lockup', '확약', 9, false, '5% 미만', 0.5)], prediction: {} });
  assert.deepEqual(calm, { kind: 'ok', title: '하락 경고 없음', gauge: null, trust: null, conflict: false, shift: null, predictionConflict: null });
  assert.equal(verdictHeader({ ...UCAST, warning: null, prediction: { conflict: true } }).conflict, true);
  assert.deepEqual(verdictHeader({ ...UCAST, inst_competition: null }), { kind: 'wait', title: '기관 수요예측 결과가 아직 없어요', gauge: null, trust: '수요예측 11/9~11/13', conflict: false, shift: null, predictionConflict: null });
  assert.equal(verdictHeader({ ...UCAST, first_close: 21000 }), null);
  assert.equal(verdictHeader({ ...UCAST, is_spac: true }), null);
});

test('verdictHeader: a positive opening prediction with a larger error adds one warning note', () => {
  const v = verdictHeader({ ...UCAST, prediction: { conflict: true, open: { return: 0.4047, mae: 0.4074 }, close: { return: 0.23, mae: 0.60 } } });
  assert.equal(v.predictionConflict, '가격 예측은 +40%지만 오차(±41%p)가 커서 경고를 우선해요');
  assert.equal(v.conflict, false);
});

test('verdictHeader: a positive closing prediction can disagree with a model-only warning', () => {
  const prediction = { prob: { warn: true }, close: { return: 0.12, mae: 0.08 } };
  const v = verdictHeader({ ...UCAST, warning: null, prediction });
  assert.equal(v.kind, 'warn');
  assert.equal(v.title, '하락 경고');
  assert.equal(v.predictionConflict, '가격 예측은 +12%지만 하락 경고와 엇갈려요');
  const post = verdictHeader({ ...UCAST, warning: null, prediction: { ...prediction, open_down: { warn: true } } });
  assert.equal(post.predictionConflict, v.predictionConflict);
});

test('verdictHeader: a model-only warning still uses a warning box with no price forecast', () => {
  const ipo = { ...UCAST, warning: null, signals: [], prediction: { prob: { warn: true } } };
  const verdict = verdictHeader(ipo);
  assert.equal(verdict.kind, 'warn');
  assert.equal(verdict.title, '하락 경고');
  assert.equal(badgeInfo(ipo).text, `⚠ ${verdict.title}`);
  assert.equal(verdict.predictionConflict, null);
});

test('verdictHeader: no prediction note for a non-positive opening forecast or no warning', () => {
  const close = { return: 0.12, mae: 0.12 };
  assert.equal(verdictHeader({ ...UCAST, prediction: { close } }).predictionConflict,
    '가격 예측은 +12%지만 오차(±12%p)가 커서 경고를 우선해요');
  for (const ret of [-0.2, 0]) {
    assert.equal(verdictHeader({ ...UCAST, prediction: { open: { return: ret }, close } }).predictionConflict, null);
  }
  const v = verdictHeader({ ...UCAST, warning: null, prediction: { conflict: true, close, prob: { warn: true }, open_down: { warn: false } } });
  assert.equal(v.predictionConflict, null);
  assert.equal(v.conflict, true);
});

test('patternSummary: counts for risk and safe rows, a percentage of stocks in the heading', () => {
  const patterns = [
    { label: '안전 패턴', kind: 'safe', n: 83, close_down: 8 / 83 },
    { label: '청약 전 패턴', kind: 'risk', phase: 'pre', n: 23, close_down: 17 / 23, open_down: 12 / 23 },
    { label: '청약 후 패턴', kind: 'risk', phase: 'post', n: 10, close_down: 0.64, open_down: 0.24 },
  ];
  assert.deepEqual(patternSummary(patterns), {
    title: '과거 패턴 3개 · 최대 74%가 공모가 아래 마감',
    rows: [
      { label: '청약 전 패턴', text: '23개 중 17개 공모가 아래 마감', kind: 'risk' },
      { label: '청약 후 패턴', text: '10개 중 6개 공모가 아래 마감 · 시초가 아래 2개', kind: 'risk' },
      { label: '안전 패턴', text: '83개 중 8개 공모가 아래 마감', kind: 'safe' },
    ],
  });
});

test('patternSummary: an unknown close rate stays a dash, and zero is a measured rate', () => {
  const pattern = { label: '청약 후 패턴', kind: 'risk', phase: 'post', n: 10, close_down: null, open_down: 0 };
  assert.deepEqual(patternSummary([pattern]), { title: '과거 패턴 1개',
    rows: [{ label: '청약 후 패턴', text: '- · 시초가 아래 0개', kind: 'risk' }] });
  assert.equal(patternSummary([{ ...pattern, close_down: 0 }]).title, '과거 패턴 1개 · 최대 0%가 공모가 아래 마감');
  assert.equal(patternSummary([]), null);
});

test('verdictHeader: no warning but 2+ risk signals gives a grey caution box with the count in the title, never listing the signals', () => {
  const v = verdictHeader({ ...UCAST, warning: null, prediction: {} });
  assert.equal(v.kind, 'caution');
  assert.equal(v.title, '하락 경고 아님 · 위험\u00a0신호\u00a05개');   // six flagged signals, but the market mood is not counted
  const one = verdictHeader({ ...UCAST, warning: null, signals: [UCAST_SIGNALS[0], { ...UCAST_SIGNALS[1], flag: false }], prediction: {} });
  assert.equal(one.kind, 'ok');
  assert.equal(one.title, '하락 경고 없음');
});

test('verdictHeader: the caution box starts at exactly 2 risk signals', () => {
  const two = verdictHeader({ ...UCAST, warning: null, signals: [UCAST_SIGNALS[0], UCAST_SIGNALS[1]], prediction: {} });
  assert.equal(two.kind, 'caution');
  assert.equal(two.title, '하락 경고 아님 · 위험\u00a0신호\u00a02개');
  assert.equal(verdictHeader({ ...UCAST, warning: null, signals: [UCAST_SIGNALS[0]], prediction: {} }).kind, 'ok');
});

// A stock whose pre-subscription judgment differs from the one after the subscription closed (the open-price model).
const SHIFT = { ...UCAST, warning: null, warning_pre: 'strong', retail_competition: 172.0,
  prediction: { open_down: { p_down: 0.213, threshold: 0.25, warn: false } } };

test('verdictHeader: the judgment changed after the subscription (strong warning before, none now)', () => {
  const v = verdictHeader(SHIFT);
  assert.equal(v.kind, 'caution');   // UCAST carries 5 counted risk signals (+ the market mood reference)
  assert.deepEqual(v.shift, { change: '청약 전: 강한 하락 경고에서 바뀜', note: '일반청약 172대 1 반영' });
  assert.deepEqual(v.gauge, { p: 21, t: 25, label: '첫날 공모가보다 낮게 시작할 확률' });
});

test('verdictHeader: the judgment changed the other way (none before, warning now)', () => {
  const v = verdictHeader({ ...SHIFT, warning: 'warn', warning_pre: null, prediction: { open_down: { p_down: 0.31, threshold: 0.25, warn: true, warned: 16, caught: 10 } } });
  assert.equal(v.kind, 'warn');
  assert.deepEqual(v.shift, { change: '청약 전: 경고 없음에서 바뀜', note: '일반청약 172대 1 반영' });
  assert.deepEqual(v.gauge, { p: 31, t: 25, label: '첫날 공모가보다 낮게 시작할 확률' });
  const sw = verdictHeader({ ...SHIFT, warning: 'warn', warning_pre: 'strong', prediction: SHIFT.prediction });   // strong before, plain warning now: also a change
  assert.equal(sw.shift.change, '청약 전: 강한 하락 경고에서 바뀜');
});

test('verdictHeader: no transition lines when both judgments agree, without an open-price model, or in old data', () => {
  assert.equal(verdictHeader({ ...SHIFT, warning_pre: null }).shift, null);                          // none before, none now
  assert.equal(verdictHeader({ ...UCAST, warning_pre: 'strong' }).shift, null);                      // warning and pre agree
  assert.equal(verdictHeader({ ...SHIFT, prediction: { prob: { p_down: 0.36 } } }).shift, null);     // before the subscription closed: no open_down
  const old = { ...SHIFT }; delete old.warning_pre;
  assert.equal(verdictHeader(old).shift, null);                                                       // data from before the field existed
  assert.equal(verdictHeader({ ...SHIFT, retail_competition: null }).shift.note, '일반청약 경쟁률 반영');
});

test('factGrid: four cells with real values, sub text and unknowns', () => {
  assert.deepEqual(factGrid(UC2, '2026-11-19'), [
    { k: '공모가', v: '19,000원', s: '희망 19,000~23,000원', unknown: false, today: false },
    { k: '최소 증거금', v: '95,000원', s: '10주 기준, 증거금 50%', unknown: false, today: false, tip: 'deposit' },
    { k: '청약', v: '11/18~11/19', s: '오늘 마감', extra: '환불 11/23', unknown: false, today: true },
    { k: '상장', v: '11/30', s: '', unknown: false, today: false },
  ]);
});

test('factGrid: before the price is fixed, unknown values and the subscription state words', () => {
  const g = factGrid({ ...UC2, final_price: null }, '2026-11-10');
  assert.equal(g[0].v, '19,000~23,000원'); assert.equal(g[0].s, '확정 전');
  assert.equal(g[1].v, '115,000원'); assert.equal(g[1].s, '10주 기준, 증거금 50%, 희망 상단 기준');
  assert.equal(g[2].s, '예정');
  assert.equal(factGrid(UC2, '2026-11-25')[2].s, '청약 마감');
  const u = factGrid({ no: 1, name: 'x', sub_start: '2026-11-18', sub_end: '2026-11-19' }, '2026-11-18');
  assert.deepEqual(u.map(x => [x.v, x.unknown]), [['확인 불가', true], ['확인 불가', true], ['11/18~11/19', false], ['미정', true]]);
  assert.equal(u[2].extra, '환불일 확인 불가');
  assert.equal(u[3].s, '');
});

test('detail: the refund day sits on its own line in the subscription cell, without the status colour', async () => {
  const app = appFixture('#2343');
  await app.load([{ ...UC2, no: 2343 }]);
  const facts = app.get('detail').textContent;
  assert.ok(facts.includes('환불 11/23'));
  assert.ok(!facts.includes('상장 · 환불'));
});

test('resultGrid: price, open and first close with changes, and the listing day', () => {
  const g = resultGrid({ final_price: 10000, open_price: 12000, first_close: 9000, listing_date: '2026-11-30' });
  assert.deepEqual(g.map(x => [x.k, x.v, x.s]), [
    ['공모가', '10,000원', ''], ['시초가', '12,000원', '+20%'], ['첫날 종가', '9,000원', '-10%'], ['상장일', '11/30', ''],
  ]);
  assert.deepEqual(g.map(x => Object.keys(x).sort().join()), ['k,s,v', 'k,s,tip,v', 'k,s,v', 'k,s,v']);   // plain: no colour flag for a fall; only the open price carries a tip
  assert.equal(g[1].tip, 'open_price');
  assert.equal(resultGrid({ final_price: 10000, open_price: null, first_close: 9000 }).length, 2);   // no open price, no listing day: just two cells
});

test('resultGrid and badgeInfo report unavailable returns for invalid offer prices', () => {
  for (const final_price of [null, undefined, 0, -1, NaN, Infinity, '', '10000']) {
    const ipo = { final_price, open_price: 12000, first_close: 9000 };
    const [offer, open, close] = resultGrid(ipo);
    assert.equal(offer.v, '확인 불가');
    assert.equal(offer.unknown, true);
    assert.deepEqual([open.v, close.v], ['12,000원', '9,000원']);
    assert.deepEqual([open.s, close.s], ['수익률 확인 불가', '수익률 확인 불가']);
    assert.deepEqual(badgeInfo(ipo), { text: '수익률 확인 불가', tone: 'done' });
  }
});

test('resultGrid keeps an available close when the opening price is invalid', () => {
  const [, open, close] = resultGrid({ final_price: 10000, open_price: Infinity, first_close: 9000 });
  assert.deepEqual([open.v, open.s, close.v, close.s], ['확인 불가', '수익률 확인 불가', '9,000원', '-10%']);
});

test('signalRows: equal severities (0) keep the original order and the price position at the bottom sorts last among risks', () => {
  const rows = signalRows({ signals: [
    sig('price_position', 'A', 19000, true, '하단 이하', 0),
    sig('float', 'B', 40, true, '35% 이상', 0),
    sig('lockup', 'C', 0.5, true, '5% 미만', 0.9),
  ] });
  assert.deepEqual(rows.map(r => r.label), ['C', 'A', 'B']);
});


// --- today strip, past weeks, withdrawn stocks ---
const S = (no, name, o = {}) => ({ no, name, first_close: null, ...o });
const STRIP_TODAY = '2026-11-20';

test('todayStrip 오늘: the first of listing today > last day > first day, with "외 N건" for the other stocks of today', () => {
  const rows = todayStrip([
    S(1, '마감주', { sub_start: '2026-11-19', sub_end: STRIP_TODAY }),
    S(2, '시작주', { sub_start: STRIP_TODAY, sub_end: '2026-11-21' }),
    S(3, '상장주', { sub_start: '2026-11-10', sub_end: '2026-11-11', listing_date: STRIP_TODAY }),
  ], new Set(), STRIP_TODAY);
  const r = rows.find(x => x.k === '오늘');
  assert.deepEqual([r.v, r.sub, r.more, r.no], ['상장주', '상장', '외 2건', 3]);
  const one = todayStrip([S(1, '마감주', { sub_start: '2026-11-19', sub_end: STRIP_TODAY })], new Set(), STRIP_TODAY).find(x => x.k === '오늘');
  assert.deepEqual([one.v, one.sub, one.more], ['마감주', '청약 마감', '']);
  assert.equal(todayStrip([S(1, 'x', { sub_start: '2026-11-25', sub_end: '2026-11-26' })], new Set(), STRIP_TODAY).find(x => x.k === '오늘'), undefined);   // no row without a stock
});

test('todayStrip: there is no "다음 청약" row any more (the first group of the list says it)', () => {
  const ipos = [S(1, '가', { sub_start: '2026-11-23', sub_end: '2026-11-24' })];
  assert.deepEqual(todayStrip(ipos, new Set(), STRIP_TODAY), []);
});

test('todayStrip 내 상장일: the earliest listing day of what I applied for; undated has its own wording; no applied stock: no row', () => {
  const ipos = [
    S(1, '가', { listing_date: '2026-12-02' }), S(2, '나', { listing_date: '2026-11-27' }), S(3, '다', { listing_date: null }),
    S(4, '이미', { listing_date: '2026-11-12', first_close: 5000 }), S(5, '미신청', { listing_date: '2026-11-25' }),
  ];
  const mine = r => r.find(x => x.k === '내 상장일');
  const r = mine(todayStrip(ipos, new Set([1, 2, 3, 4]), STRIP_TODAY));
  assert.deepEqual([r.v, r.more, r.sub, r.risk], ['11/27 나', '외 1건', '', false]);
  assert.equal(mine(todayStrip(ipos, new Set([3]), STRIP_TODAY)).v, '상장일 미정');
  assert.deepEqual(todayStrip(ipos, new Set(), STRIP_TODAY), []);                     // no applied stock: no row, no strip
  assert.equal(mine(todayStrip(ipos, new Set([4]), STRIP_TODAY)), undefined);          // applied but already listed: nothing waiting
});

test('todayStrip 내 상장일: a decline warning among the applied stocks is counted in red in the sub text; the order stays by date', () => {
  const warn = { warning: 'strong', inst_competition: 900 };
  const ipos = [S(1, '가', { listing_date: '2026-11-27' }), S(2, '나', { listing_date: '2026-11-30', ...warn }), S(3, '다', { listing_date: '2026-12-01', ...warn })];
  const r = todayStrip(ipos, new Set([1, 2, 3]), STRIP_TODAY).find(x => x.k === '내 상장일');
  assert.deepEqual([r.v, r.sub, r.risk, r.more], ['11/27 가', '⚠ 하락 경고 2건', true, '외 2건']);
  const listed = todayStrip([S(2, '나', { listing_date: '2026-11-30', first_close: 5000, final_price: 4000, ...warn }), ipos[0]], new Set([1, 2]), STRIP_TODAY)[0];
  assert.equal(listed.risk, false);                                                    // an already listed stock is not a warning
});

test('todayStrip: withdrawn stocks appear in no row', () => {
  const w = S(1, '철회', { withdrawn: '2026-11-20', sub_start: STRIP_TODAY, sub_end: '2026-11-21', listing_date: '2026-12-02' });
  const rows = todayStrip([w, S(2, '다음', { sub_start: '2026-11-23', sub_end: '2026-11-24' })], new Set([1]), STRIP_TODAY);
  assert.deepEqual(rows, []);
});

test('pastWeeks: the weeks of the shown month that end before today, only in the month that contains today', () => {
  const weeks = monthGrid(2026, 11);                                   // Nov 2026: Mon 11/2 .. weeks of 1-1, 2-8, 9-15, 16-22, 23-29, 30
  assert.deepEqual(pastWeeks(weeks, '2026-11-20', 2026, 11), { count: 3, from: '2026-11-01', to: '2026-11-15' });
  assert.deepEqual(pastWeeks(weeks, '2026-11-01', 2026, 11), { count: 0, from: null, to: null });     // the first week is this week
  assert.deepEqual(pastWeeks(weeks, '2026-11-30', 2026, 11), { count: 5, from: '2026-11-01', to: '2026-11-29' });   // month end: last week stays open
  assert.deepEqual(pastWeeks(weeks, '2026-11-20', 2026, 10), { count: 0, from: null, to: null });     // another month
  assert.deepEqual(pastWeeks(weeks, '2026-12-03', 2026, 11), { count: 0, from: null, to: null });
});

test('countBarsIn: distinct bars overlapping the folded date range', () => {
  const bars = [{ no: 1, start: '2026-11-03', end: '2026-11-04' }, { no: 2, start: '2026-11-14', end: '2026-11-17' }, { no: 3, start: '2026-11-16', end: '2026-11-17' }];
  assert.equal(countBarsIn(bars, '2026-11-01', '2026-11-15'), 2);
  assert.equal(countBarsIn(bars, '2026-11-18', '2026-11-30'), 0);
});

const WD = S(7, '철회주', { withdrawn: '2026-11-20', sub_start: '2026-11-23', sub_end: '2026-11-24', listing_date: '2026-12-02', inst_competition: 100, warning: 'strong', flag_count: 4 });

test('withdrawn: badge, bar tone, day status and verdict', () => {
  assert.deepEqual(badgeInfo(WD), { text: '철회', tone: 'done' });
  assert.equal(barTone(WD, '2026-11-20'), 'done');
  assert.equal(dayStatus({ ...WD, listing_date: '2026-11-20' }, '2026-11-20'), null);
  assert.deepEqual(verdictHeader(WD), { kind: 'wait', title: '청약이 철회됐어요', gauge: null, trust: null, conflict: false, shift: null, predictionConflict: null });
  assert.equal(factGrid(WD, '2026-11-20')[1].s, '철회됨');
});

test('withdrawn: list groups, alarms and listing marks', () => {
  const ipos = [WD, S(8, '정상', { sub_start: '2026-11-23', sub_end: '2026-11-24' })];
  const g = groupForList(ipos, '2026-11-20', new Set());
  assert.deepEqual(g.upcoming.map(i => i.no), [8]);
  assert.deepEqual(nos(pastSections(ipos, '2026-11-20').find(g => g.key === 'withdrawn').rows), [7]);
  const mine = groupForList(ipos, '2026-11-20', new Set([7]));
  assert.deepEqual(mine.applied.map(i => i.no), [7]);                  // applied: stays in "신청한 청약"
  assert.deepEqual(listingAlarms(ipos, new Set([7, 8]), '2026-11-20T00:00:00Z'), []);
  assert.deepEqual(listingMarks(ipos, new Set([7]), 2026, 12), []);
  assert.equal(barLabel({ name: '철회주', risk: false, applied: false, withdrawn: true }), '철회주');
});

test('showApplyButton: a withdrawn stock offers the button only to take the mark off; a listed one never', () => {
  assert.equal(showApplyButton(S(1, 'x'), new Set()), true);
  assert.equal(showApplyButton(WD, new Set()), false);
  assert.equal(showApplyButton(WD, new Set([7])), true);
  assert.equal(showApplyButton(S(2, 'y', { first_close: 5000 }), new Set([2])), false);
});

test('pushPanelState: nothing before the permission is known; off tells where to turn it on; on says it is receiving', () => {
  assert.equal(pushPanelState(null), null);
  assert.equal(pushPanelState(undefined), null);
  assert.deepEqual(pushPanelState('denied'), { status: 'off', text: '알림 권한이 꺼져 있어요. 휴대폰 설정에서 공모주 달력 알림을 켜 주세요' });
  assert.equal(pushPanelState('prompt').status, 'off');
  assert.deepEqual(pushPanelState('granted'), { status: 'on', text: '공모주 알림을 받고 있어요' });
});

test('pushTargetNo: the stock number after the # of the push link, else null', () => {
  assert.equal(pushTargetNo('https://egoist-yun.github.io/ipo-alert/#2352'), 2352);
  assert.equal(pushTargetNo(' https://s/#7 '), 7);
  for (const bad of ['', null, undefined, 'https://s/', 'https://s/#record', 'https://s/#12x']) assert.equal(pushTargetNo(bad), null);
});

test('listingMarks: risk is true for a not-yet-listed stock with a decline warning, false for a listed or a plain one', () => {
  const base = { first_close: null, listing_date: '2026-11-26', inst_competition: 900 };
  const marks = listingMarks([
    { no: 1, name: 'a', ...base, warning: 'strong' }, { no: 2, name: 'b', ...base },
    { no: 3, name: 'c', ...base, warning: 'strong', first_close: 5000, final_price: 4000, listing_date: '2026-11-10' },
  ], new Set([1, 2, 3]), 2026, 11);
  assert.deepEqual(marks.map(m => [m.no, m.risk]), [[3, false], [1, true], [2, false]]);
});

test('groupForList upcoming: from today to 30 days ahead, running stocks included', () => {
  const T = '2026-11-18';
  const ipos = [
    mk(1, '2026-11-16', '2026-11-18'),                       // deadline today: running
    mk(2, '2026-12-18', '2026-12-19'),                       // exactly 30 days ahead: in
    mk(3, '2026-12-19', '2026-12-20'),                       // 31 days: out
    mk(4, '2026-12-02', '2026-12-03'), mk(5, '2026-11-17', '2026-11-17'),   // 5 is over
  ];
  assert.equal(UPCOMING_DAYS, 30);
  assert.deepEqual(nos(groupForList(ipos, T, new Set()).upcoming), [1, 4, 2]);
});

test('groupForList upcoming: applied and withdrawn stocks stay out', () => {
  const T = '2026-11-18';
  const ipos = [mk(1, '2026-11-20', '2026-11-21'), mk(2, '2026-11-20', '2026-11-21', { withdrawn: '2026-11-19' }), mk(3, '2026-11-22', '2026-11-23')];
  assert.deepEqual(nos(groupForList(ipos, T, new Set([1])).upcoming), [3]);
});

test('countMarksIn: my listing marks inside a date range', () => {
  const marks = [{ no: 1, date: '2026-11-03' }, { no: 2, date: '2026-11-15' }, { no: 3, date: '2026-11-16' }];
  assert.equal(countMarksIn(marks, '2026-11-01', '2026-11-15'), 2);
  assert.equal(countMarksIn(marks, '2026-11-17', '2026-11-30'), 0);
});

import { GLOSSARY, offerInfoRows as offerRowsForTips } from './calendar.js';
test('every tip key sent by offerInfoRows, factGrid and resultGrid exists in GLOSSARY', () => {
  const rows = offerRowsForTips({ demand_start: '2026-11-09', demand_end: '2026-11-13', retail_competition: 12.3 });
  const cells = resultGrid({ final_price: 10000, open_price: 12000, first_close: 9000, listing_date: '2026-11-30' });
  const tips = [...rows, ...cells, ...factGrid({}, STRIP_TODAY)].map(x => x.tip).filter(Boolean);
  assert.deepEqual(tips.sort(), ['demand', 'deposit', 'open_price', 'retail_competition']);
  for (const t of tips) assert.ok(GLOSSARY[t], t);
});

test('GLOSSARY: every tappable term has a short plain explanation', () => {
  for (const k of ['price_position', 'inst_competition', 'lockup', 'below_band', 'float', 'mood', 'retail_competition', 'demand', 'open_price',
    'warning', 'patterns', 'average_error', 'spac', 'deposit']) {
    assert.ok(GLOSSARY[k], k);
    assert.ok(GLOSSARY[k].length <= 80, `${k} is ${GLOSSARY[k].length} chars`);
    assert.ok(GLOSSARY[k].endsWith('요.'), k);
  }
});

test('signal table: one note explains missing values and leaves each risk rule intact', () => {
  const reported = sig('float', '유통가능물량', 0, false);
  const rows = signalRows({ signals: [reported, sig('lockup', '확약', null, null, '5% 미만'),
    sig('below_band', '하단 미만 신청', null, null, '20% 이상')] });
  assert.deepEqual(rows.map(r => [r.text, r.rule]), [
    ['0%', '확인 불가'], ['확인 불가', '5% 미만'], ['확인 불가', '20% 이상'],
  ]);
  assert.ok(rows.every(r => !r.reason));
  assert.equal(calendar.signalTableNote(rows), '‘확인 불가’는 공개 자료에서 값을 찾지 못한 항목이에요.');
  assert.equal(calendar.signalTableNote(signalRows({ signals: [reported] })), null);
  assert.equal(calendar.signalTableNote([]), null);
});

test('minimumDeposit: use the confirmed price or the top of the band, with a known deposit rate', () => {
  const ipo = { final_price: 19000, band_high: 23000, retail_deposit_pct: 50 };
  assert.equal(minimumDeposit(ipo), '95,000원');
  assert.equal(minimumDeposit({ ...ipo, final_price: null }), '115,000원');
  assert.equal(minimumDeposit({ ...ipo, retail_deposit_pct: null }), null);
  assert.equal(minimumDeposit({ retail_deposit_pct: 50 }), null);
  assert.equal(minimumDeposit({ ...ipo, retail_deposit_pct: 0 }), '0원');
});

test('filterListGroups: all filter combinations affect only upcoming rows', () => {
  const groups = { applied: [{ no: 1, is_spac: true }, { no: 5 }], upcoming: [
    { no: 2, is_spac: true, underwriters: ['NH투자증권'] }, { no: 3 }, { no: 4, underwriters: ['NH투자증권'] },
  ] };
  const mine = new Set(['NH투자증권']);
  for (const [opts, visible] of [
    [{ mine: false, noSpac: false }, [2, 3, 4]],
    [{ mine: true, noSpac: false }, [2, 4]],
    [{ mine: false, noSpac: true }, [3, 4]],
    [{ mine: true, noSpac: true }, [4]],
  ]) {
    const result = filterListGroups(groups, opts, mine);
    assert.deepEqual([nos(result.applied), nos(result.upcoming)], [[1, 5], visible]);
  }
  const opts = { mine: true, noSpac: true };
  const result = filterListGroups(groups, opts, new Set());
  assert.deepEqual(nos(result.upcoming), [3, 4]);
});

test('filterListGroups: keep applied rows when every upcoming row is filtered out', () => {
  const groups = { applied: [{ no: 1, is_spac: true }], upcoming: [
    { no: 2, is_spac: true, underwriters: ['NH투자증권'] }, { no: 3 },
  ] };
  const mine = new Set(['NH투자증권']);
  assert.deepEqual(filterListGroups(groups, { mine: true, noSpac: true }, mine),
    { applied: groups.applied, upcoming: [] });
  assert.deepEqual(filterListGroups(groups, { mine: false, noSpac: false }, mine), groups);
});

test('upcomingByWeek: Monday starts a new week and subscriptions in progress stay in this week', () => {
  const rows = [mk(1, '2026-11-21', '2026-11-25'), mk(2, '2026-11-29', '2026-11-29'),
    mk(3, '2026-11-30', '2026-12-01'), mk(4, '2026-12-06', '2026-12-07'), mk(5, '2026-12-07', '2026-12-08')];
  const groups = today => upcomingByWeek(rows, today).map(g => [g.key, nos(g.rows)]);
  assert.deepEqual(groups('2026-11-22'), [['this', [1]], ['next', [2]], ['later', [3, 4, 5]]]);
  assert.deepEqual(groups('2026-11-23'), [['this', [1, 2]], ['next', [3, 4]], ['later', [5]]]);
});

test('upcomingByWeek: omit empty weeks after the 30-day window and list filters are applied', () => {
  const rows = [mk(1, '2026-12-01', '2026-12-02', { is_spac: true }),
    mk(2, '2026-12-23', '2026-12-24', { underwriters: ['NH투자증권'] }),
    mk(3, '2026-12-24', '2026-12-25', { underwriters: ['NH투자증권'] })];
  const groups = groupForList(rows, '2026-11-23', new Set());
  assert.deepEqual(nos(groups.upcoming), [1, 2]);
  const filtered = filterListGroups(groups, { mine: true, noSpac: true }, new Set(['NH투자증권']));
  assert.deepEqual(upcomingByWeek(filtered.upcoming, '2026-11-23'), [{ key: 'later', rows: [rows[1]] }]);
  assert.deepEqual(upcomingByWeek([], '2026-11-23'), []);
});

test('defaultUpcomingWeek: prefer this week, then the first visible week, then none', () => {
  const thisWeek = { key: 'this', rows: [mk(1, '2026-11-25', '2026-11-26')] };
  const nextWeek = { key: 'next', rows: [mk(2, '2026-11-30', '2026-12-01')] };
  const later = { key: 'later', rows: [mk(3, '2026-12-07', '2026-12-08')] };
  assert.equal(defaultUpcomingWeek([thisWeek, nextWeek, later]), 'this');
  assert.equal(defaultUpcomingWeek([nextWeek, later]), 'next');
  assert.equal(defaultUpcomingWeek([later]), 'later');
  assert.equal(defaultUpcomingWeek([]), null);
});

test('pastSections: waiting, results and withdrawn are disjoint and waiting uses listing dates', () => {
  const rows = [mk(1, '2026-11-09', '2026-11-10'), mk(2, '2026-11-11', '2026-11-12', { listing_date: '2026-11-26' }),
    mk(3, '2026-11-18', '2026-11-19', { listing_date: '2026-11-23' }), mk(4, '2026-11-20', '2026-11-23'),
    mk(5, '2026-11-24', '2026-11-25', { withdrawn: '2026-11-23', first_close: 2200 }),
    mk(6, '2026-11-12', '2026-11-13', { first_close: 0 })];
  const groups = pastSections(rows, '2026-11-23');
  assert.deepEqual(groups.map(g => [g.key, g.count]), [['waiting', 3], ['results', 1], ['withdrawn', 1]]);
  assert.deepEqual(nos(groups[0].rows), [3, 2, 1]);
  assert.equal(dayStatus(groups[0].rows[0], '2026-11-23'), '오늘 상장');
  assert.deepEqual(nos(groups[1].months[0].rows), [6]);
  assert.deepEqual(nos(groups[2].rows), [5]);
});

test('pastSections: results use descending listing months and days, with undated results last', () => {
  const rows = [mk(1, '2026-10-22', '2026-10-23', { name: '래블업', first_close: 14170, listing_date: '2026-11-03' }),
    mk(2, '2026-12-22', '2026-12-23', { first_close: 15000, listing_date: '2027-01-04' }),
    mk(3, '2026-10-20', '2026-10-21', { first_close: 18000, is_spac: true, listing_date: '2026-11-13' }),
    mk(4, null, null, { first_close: 21000, listing_date: '2026-12-02' }),
    mk(5, '2027-01-05', '2027-01-06', { first_close: 23000 })];
  const groups = pastSections(rows, '2027-01-10');
  assert.deepEqual(groups.map(g => [g.key, g.count]), [['results', 5]]);
  assert.deepEqual(groups[0].months.map(g => [g.month, nos(g.rows)]),
    [['2027-01', [2]], ['2026-12', [4]], ['2026-11', [3, 1]], [null, [5]]]);
});

test('pastSections: omit empty sections', () => {
  assert.deepEqual(pastSections([], '2026-11-23'), []);
  assert.deepEqual(pastSections([mk(6, '2026-11-23', '2026-11-24')], '2026-11-23'), []);
});

test('KST calendar date changes month and year at 15:00 UTC on December 31', () => {
  assert.equal(calendar.kstToday(new Date('2026-12-31T14:59:59Z')), '2026-12-31');
  assert.equal(calendar.kstToday(new Date('2026-12-31T15:00:00Z')), '2027-01-01');
});

test('list filter settings persist independently and safely fall back if storage is blocked', () => {
  const data = new Map([['ipo-filter-mine', 'broken']]);
  const storage = { setItem: (k, v) => data.set(k, v), getItem: k => data.get(k) };
  assert.deepEqual(readListFilters(storage), { mine: false, noSpac: false });
  saveListFilters(storage, { mine: true, noSpac: false });
  assert.equal(data.get('ipo-filter-mine'), '1');
  assert.equal(data.get('ipo-filter-nospac'), '0');
  assert.deepEqual(readListFilters(storage), { mine: true, noSpac: false });
  assert.deepEqual(readListFilters(), { mine: false, noSpac: false });
  assert.doesNotThrow(() => saveListFilters(undefined, { mine: false, noSpac: true }));
});

test('dayAriaLabel: name the weekday from the ISO calendar date', () => {
  assert.equal(dayAriaLabel('2026-11-23'), '23일 월요일');
  assert.equal(dayAriaLabel('2026-11-24'), '24일 화요일');
  assert.equal(dayAriaLabel('2026-11-29'), '29일 일요일');
  assert.equal(dayAriaLabel(''), null);
});

test('monthShiftFromKey: only unmodified arrows on the calendar list move the month', () => {
  const right = { key: 'ArrowRight' };
  assert.equal(monthShiftFromKey(right, 'list'), 1);
  assert.equal(monthShiftFromKey({ key: 'ArrowLeft' }, 'list'), -1);
  assert.equal(monthShiftFromKey({ key: 'ArrowDown' }, 'list'), 0);
  for (const view of ['detail', 'record', undefined]) assert.equal(monthShiftFromKey(right, view), 0);
  for (const prop of ['altKey', 'ctrlKey', 'metaKey', 'shiftKey', 'isComposing', 'defaultPrevented']) {
    assert.equal(monthShiftFromKey({ ...right, [prop]: true }, 'list'), 0, prop);
  }
  assert.equal(monthShiftFromKey({ ...right, target: { isContentEditable: true } }, 'list'), 0);
  for (const tag of ['input', 'textarea', 'select', '[role="textbox"]']) {
    const target = { closest: selector => selector.split(', ').includes(tag) ? target : null };
    assert.equal(monthShiftFromKey({ ...right, target }, 'list'), 0, tag);
  }
});

test('predictionRangeLabel: express coverage as a frequency, marking rounded values', () => {
  assert.equal(predictionRangeLabel(0.8), '예상 범위 (과거 10번 중 8번 이 안에 들어왔어요)');
  assert.equal(predictionRangeLabel(0.804878), '예상 범위 (과거 10번 중 약 8번 이 안에 들어왔어요)');
  assert.equal(predictionRangeLabel(null), '예상 범위');
});

test('splitSimilarStocks: keep the first five in order and offer the rest only when present', () => {
  const items = Array.from({ length: 7 }, (_, index) => ({ no: index + 1 }));
  assert.deepEqual(splitSimilarStocks(items), { first: items.slice(0, 5), more: items.slice(5) });
  assert.deepEqual(splitSimilarStocks(items.slice(0, 3)), { first: items.slice(0, 3), more: [] });
  assert.deepEqual(splitSimilarStocks(), { first: [], more: [] });
});

// --- decision clarity: probability line, mood as a reference, counts without the market mood ---
import { riskCount, moodReference, signalCountText } from './calendar.js';

// Enki WhiteHat shaped data: lockup is the only counted risk, the market mood is flagged, two signals are unknown.
const ENKI_SIGNALS = [
  sig('price_position', '공모가 위치', 16500, false, '하단 이하', 0),
  sig('inst_competition', '기관 경쟁률', 933.57, false, '300대 1 미만', 0),
  sig('lockup', '의무보유확약', 1.78, true, '5% 미만', 0.644),
  sig('below_band', '하단 미만 신청', null, null, '20% 이상', null),
  sig('float', '유통가능물량', null, null, '35% 이상', null),
  sig('mood', '최근 시장 분위기', 0.7, true, '5/10 이상', 0.4),
];
const ENKI = { no: 2343, name: '엔키화이트햇', first_close: null, is_spac: false, inst_competition: 933.57, signals: ENKI_SIGNALS, warning: 'warn',
  flag_count: 2, unknown_count: 2, sub_start: '2026-12-01', sub_end: '2026-12-02',
  prediction: { prob: { p_down: 0.39831, threshold: 0.35, warn: true, warned: 19, caught: 11 }, open_down: null } };

test('verdictHeader: a warning states the pre-subscription probability and the warning threshold in one line', () => {
  const v = verdictHeader(ENKI);
  assert.equal(v.kind, 'warn');
  assert.deepEqual(v.gauge, { p: 40, t: 35, label: '첫날 공모가보다 낮게 마칠 확률' });
  assert.equal(v.trust, '과거에 이 경고가 나온 19번 중 11번은 실제로 하락했어요');
});

test('verdictHeader: after the subscription closed the probability line follows the open-price model', () => {
  const closed = { ...ENKI, prediction: { prob: ENKI.prediction.prob, open_down: { p_down: 0.62, threshold: 0.3, warn: true, warned: 16, caught: 10 } } };
  assert.deepEqual(verdictHeader(closed).gauge, { p: 62, t: 30, label: '첫날 공모가보다 낮게 시작할 확률' });
  const calm = verdictHeader({ ...ENKI, warning: null, prediction: { open_down: { p_down: 0.2, threshold: 0.3, warn: false } } });
  assert.equal(calm.kind, 'ok');
  assert.deepEqual(calm.gauge, { p: 20, t: 30, label: '첫날 공모가보다 낮게 시작할 확률' });
});

test('verdictHeader: no gauge without a probability, and the gauge stays when the judgment changed', () => {
  assert.equal(verdictHeader({ ...ENKI, prediction: {} }).gauge, null);
  assert.equal(verdictHeader({ ...ENKI, prediction: undefined, warning: 'warn' }).gauge, null);
  assert.equal(verdictHeader({ ...ENKI, prediction: { prob: { p_down: null, threshold: 0.35, warn: true } } }).gauge, null);
  assert.equal(verdictHeader({ ...ENKI, prediction: { prob: { p_down: 0.4, warn: true } } }).gauge, null);   // no threshold: nothing to compare with
  const shifted = verdictHeader(SHIFT);
  assert.ok(shifted.shift);
  assert.ok(shifted.gauge);
  assert.equal(verdictHeader({ ...ENKI, inst_competition: null }).gauge, null);
  assert.equal(verdictHeader({ ...ENKI, withdrawn: '2026-11-30' }).gauge, null);
});

test('signalRows: risk, then normal, then unknown, and no market mood row', () => {
  assert.deepEqual(signalRows(ENKI).map(r => [r.label, r.tone]), [
    ['의무보유확약', 'risk'], ['공모가 위치', 'ok'], ['기관 경쟁률', 'ok'], ['하단 미만 신청', 'unknown'], ['유통가능물량', 'unknown']]);
});

test('riskCount and signalCountText leave the market mood out; old data without signals keeps flag_count', () => {
  assert.equal(riskCount(ENKI), 1);
  assert.equal(signalCountText(ENKI), '5개 중 1개');
  assert.equal(riskCount({ flag_count: 3 }), 3);
  assert.equal(riskCount({}), 0);
  assert.equal(riskCount({ signals: [], flag_count: 2 }), 0);
  assert.equal(signalCountText({ signals: [] }), '0개 중 0개');
});

test('moodReference: one reference line only; nothing when the mood is unknown', () => {
  assert.deepEqual(moodReference(ENKI), { text: '참고 · 최근 공모주 10개 중 7개 하락' });
  const calm = moodReference({ signals: [sig('mood', '최근 시장 분위기', 0.2, false, '5/10 이상', 0)] });
  assert.equal(calm.text, '참고 · 최근 공모주 10개 중 2개 하락');
  assert.equal(moodReference({ signals: [sig('mood', '최근 시장 분위기', null, null, '5/10 이상', null)] }), null);
  assert.equal(moodReference({ signals: [] }), null);
  assert.equal(moodReference({}), null);
});

test('no warning: the market mood plus one more flagged signal is no longer a caution box', () => {
  const v = verdictHeader({ ...ENKI, warning: null, prediction: {} });
  assert.equal(v.kind, 'ok');
  assert.equal(v.title, '하락 경고 없음');
  const two = [...ENKI_SIGNALS.slice(0, 2), ENKI_SIGNALS[2], sig('float', '유통가능물량', 40, true, '35% 이상', 0.1), ENKI_SIGNALS[5]];
  assert.equal(verdictHeader({ ...ENKI, warning: null, prediction: {}, signals: two }).kind, 'caution');
});

test('badgeInfo and bars count risk signals without the market mood', () => {
  const calm = { ...ENKI, warning: null, prediction: {} };
  assert.deepEqual(badgeInfo(calm), { text: '신호 1개', tone: 'wait' });   // flag_count says 2 (lockup + mood)
  assert.equal(barsForMonth([{ ...calm, sub_start: '2026-12-01', sub_end: '2026-12-02' }], 2026, 12)[0].flagCount, 1);
  const two = [...ENKI_SIGNALS.slice(0, 2), ENKI_SIGNALS[2], sig('float', '유통가능물량', 40, true, '35% 이상', 0.1)];
  assert.equal(badgeInfo({ ...calm, signals: two }).tone, 'caution');
});

// ---- price prediction section: where the conflict note sits, and the folded similar stocks ----
const PRICE_PREDICTION = {
  ...ENKI.prediction,
  features: ['lockup', 'mcap', 'bio'],
  open: { price: 22440, return: 0.36, mae: 0.42, direction_acc: 0.7 },
  knn: { n: 10, down_count: 3, median: 0.36, price_low: 15000, price_high: 31000,
    items: ['가', '나', '다', '라', '마', '바', '사'].map((name, i) => ({ no: 100 + i, name, return: 0.1 * (i + 1) })) },
};
const modelBlock = detail => detail.querySelectorAll('details').find(d => d.querySelector('summary').textContent === '모델 · 가격 예측 참고');

test('similarBasis: names the inputs the model chose, and says when institutional competition is not one of them', () => {
  const s = similarBasis({ features: ['lockup', 'mcap', 'bio'] }, 10);
  assert.equal(s.basis, '고른 기준: 의무보유확약 비율, 시가총액(공모가 기준), 바이오 여부');
  assert.equal(s.note, '최근 상장 종목 중에서 이 값들의 차이를 같은 비중으로 합쳐 가까운 순서로 10개를 골랐어요. 기관 경쟁률은 비교에 쓰지 않아요.');
  assert.ok(!similarBasis({ features: ['comp', 'lockup'] }, 10).note.includes('기관 경쟁률은 비교에'));
  assert.equal(similarBasis({ features: ['lockup'] }).note.includes('가장 가까운 종목을 골랐어요'), true);
  assert.equal(similarBasis({ features: ['unknown_key'] }, 10), null);
  assert.equal(similarBasis({}, 10), null);
  assert.equal(similarBasis(undefined, 10), null);
});

test('detail: the note on a disagreeing price prediction is under 시초가 예상, not in the warning box', async () => {
  const app = appFixture('#2343', { now: '2026-12-05T03:00:00Z' });
  await app.load([{ ...ENKI, prediction: PRICE_PREDICTION }]);
  const detail = app.get('detail');
  const note = '가격 예측은 +36%지만 오차(±42%p)가 커서 경고를 우선해요';
  assert.ok(!detail.querySelector('.verdict').textContent.includes('가격 예측은'));
  const block = modelBlock(detail);
  const at = block.children.findIndex(el => el.className?.includes('kv') && el.textContent.includes('시초가 예상'));
  assert.ok(at > 0);
  assert.equal(block.children[at + 1].className, 'model-note');
  assert.equal(block.children[at + 1].textContent, note);
});

test('detail: with no warning there is no disagreement note anywhere', async () => {
  const app = appFixture('#2343', { now: '2026-12-05T03:00:00Z' });
  await app.load([{ ...ENKI, warning: null, prediction: { ...PRICE_PREDICTION, prob: { p_down: 0.2, threshold: 0.35, warn: false } } }]);
  const detail = app.get('detail');
  assert.ok(!detail.textContent.includes('경고를 우선해요'));
});

test('detail: the similar past IPOs are folded, with the count in the summary and the criteria inside', async () => {
  const app = appFixture('#2343', { now: '2026-12-05T03:00:00Z' });
  await app.load([{ ...ENKI, prediction: PRICE_PREDICTION }]);
  const similar = modelBlock(app.get('detail')).querySelector('.similar');
  assert.equal(similar.querySelector('summary').textContent, '비슷했던 과거 공모주 10개 중 3개가 첫날 공모가 아래로 마감했어요');
  assert.equal(similar.attributes.open, undefined);
  const paragraphs = similar.children.filter(el => el.tag === 'p').map(el => el.textContent);
  assert.equal(paragraphs[0], '고른 기준: 의무보유확약 비율, 시가총액(공모가 기준), 바이오 여부');
  assert.ok(paragraphs[1].endsWith('기관 경쟁률은 비교에 쓰지 않아요.'));
  const rows = similar.children.filter(el => el.className?.includes('kv')).map(el => el.textContent);
  assert.ok(rows.some(text => text.includes('가운데 값')));
  // match the whole name cell: '가운데 값' also starts with '가'
  const names = similar.children.filter(el => el.className?.includes('kv')).map(el => el.querySelector('.k').textContent);
  assert.deepEqual(names.filter(name => ['가', '나', '다', '라', '마', '바', '사'].includes(name)), ['가', '나', '다', '라', '마']);
  assert.equal(similar.querySelector('details').querySelector('summary').textContent, '나머지 2개 보기');
});

test('detail: the folded similar IPOs still render without the model inputs list or the later seven stocks', async () => {
  const app = appFixture('#2343', { now: '2026-12-05T03:00:00Z' });
  await app.load([{ ...ENKI, prediction: { ...PRICE_PREDICTION, features: undefined, knn: { ...PRICE_PREDICTION.knn, items: [] } } }]);
  const similar = modelBlock(app.get('detail')).querySelector('.similar');
  assert.equal(similar.querySelector('summary').textContent, '비슷했던 과거 공모주 10개 중 3개가 첫날 공모가 아래로 마감했어요');
  assert.equal(similar.children.filter(el => el.tag === 'p').length, 0);
  assert.equal(similar.querySelector('details'), null);
});

// Detail action order: which buttons the detail screen shows, and which one leads, depends on the subscription period.
const OPEN = { no: 31, name: '청약주', sub_start: '2026-12-09', sub_end: '2026-12-10', underwriters: ['한국투자증권'] };
const acts = (over, { applied = false, today = '2026-12-09', hasBrokers = true } = {}) =>
  calendar.subscribeActions({ ...OPEN, ...over }, new Set(applied ? [31] : []), today, hasBrokers);

test('subscribeActions: before the subscription opens there is nothing to report, only the opening date', () => {
  assert.deepEqual(acts({}, { today: '2026-12-08' }), { opensOn: '2026-12-09', showApply: false, applySecondary: true, promoteBrokers: false });
  assert.equal(acts({}, { today: '2026-12-08', applied: true }).showApply, true);  // an earlier mark can still be removed
});

test('subscribeActions: while open the broker buttons lead and the mark button steps back, first and last day alike', () => {
  for (const today of ['2026-12-09', '2026-12-10']) {
    assert.deepEqual(acts({}, { today }), { opensOn: null, showApply: true, applySecondary: true, promoteBrokers: true });
  }
});

test('subscribeActions: with no broker button on screen the mark button stays the leading one', () => {
  assert.deepEqual(acts({}, { hasBrokers: false }), { opensOn: null, showApply: true, applySecondary: false, promoteBrokers: false });
});

test('subscribeActions: a decline warning or an existing mark promotes nothing', () => {
  for (const over of [{ inst_competition: 100, warning: 'warn' }, { inst_competition: 100, warning: 'strong' }]) {
    assert.deepEqual(acts(over), { opensOn: null, showApply: true, applySecondary: true, promoteBrokers: false });
  }
  assert.deepEqual(acts({}, { applied: true }), { opensOn: null, showApply: true, applySecondary: true, promoteBrokers: false });
});

test('subscribeActions: after the deadline the mark button leads again; listed and withdrawn keep their old rules', () => {
  assert.deepEqual(acts({}, { today: '2026-12-11', hasBrokers: false }), { opensOn: null, showApply: true, applySecondary: false, promoteBrokers: false });
  assert.equal(acts({ first_close: 5000 }, { applied: true, hasBrokers: false }).showApply, false);
  assert.equal(acts({ withdrawn: true }, { today: '2026-12-08', hasBrokers: false }).showApply, false);
  assert.equal(acts({ withdrawn: true }, { today: '2026-12-08', hasBrokers: false }).opensOn, null);
  assert.equal(acts({ withdrawn: true }, { applied: true, hasBrokers: false }).showApply, true);
});

// The current month shows this week and the next one; the weeks after that fold into one line.
const DEC = monthGrid(2026, 12);
const BAR = (no, start, end = start) => ({ no, name: `s${no}`, start, end });
const later = (bars, today, marks = [], year = 2026, month = 12) => calendar.laterWeeks(monthGrid(year, month), bars, marks, today, year, month);

test('laterWeeks: from the first week, everything after next week folds', () => {
  assert.deepEqual(later([BAR(1, '2026-12-15')], '2026-12-04'), { fromIndex: 2, from: '2026-12-14', to: '2026-12-31', count: 1, mine: 0 });
});

test('laterWeeks: counts only subscriptions that start in the folded range, not one already shown that runs into it', () => {
  assert.equal(later([BAR(1, '2026-12-11', '2026-12-14'), BAR(2, '2026-12-14', '2026-12-15')], '2026-12-04').count, 1);
});

test('laterWeeks: mid-month the fold starts two weeks after today', () => {
  assert.deepEqual(later([BAR(1, '2026-12-29')], '2026-12-16'), { fromIndex: 4, from: '2026-12-28', to: '2026-12-31', count: 1, mine: 0 });
});

test('laterWeeks: a listing day of mine alone keeps the fold and is counted', () => {
  const l = later([], '2026-12-04', [{ no: 9, date: '2026-12-18' }, { no: 8, date: '2026-12-08' }]);
  assert.equal(l.fromIndex, 2);
  assert.equal(l.count, 0);
  assert.equal(l.mine, 1);
});

test('laterWeeks: nothing folds with nothing there, near the month end, or in another month', () => {
  const none = { fromIndex: DEC.length, from: null, to: null, count: 0, mine: 0 };
  assert.deepEqual(later([BAR(1, '2026-12-08')], '2026-12-04'), none);
  assert.deepEqual(later([BAR(1, '2026-12-29')], '2026-12-23'), none);
  assert.deepEqual(later([BAR(1, '2026-12-29')], '2026-12-30'), none);
  assert.equal(later([BAR(1, '2027-01-20')], '2026-12-04', [], 2027, 1).fromIndex, monthGrid(2027, 1).length);
});

test('calendar: the later weeks open and close from one line, and fold again after leaving the month', async () => {
  const app = appFixture('', { now: '2026-12-04T03:00:00Z' });
  await app.load([{ no: 1, name: 'L', sub_start: '2026-12-21', sub_end: '2026-12-22' }]);
  const weeks = () => app.get('weeks').querySelectorAll('.week').length;
  const fold = () => app.get('weeks').querySelector('.later');
  assert.equal(weeks(), 2);
  assert.equal(fold().getAttribute('aria-expanded'), 'false');
  const label = fold().textContent;
  assert.equal(label, '12/14~12/31 청약 1건');
  fold().click();
  assert.equal(weeks(), 5);
  assert.equal(fold().getAttribute('aria-expanded'), 'true');
  assert.equal(fold().textContent, label);
  assert.equal(app.focused(), fold());
  app.get('next').click();
  app.get('prev').click();
  assert.equal(weeks(), 2);
});

test('detail: the line for a price estimate that disagrees with the signals is in plain words', async () => {
  const app = appFixture('#5');
  await app.load([{ no: 5, name: 'C', final_price: 10000, inst_competition: 900, prediction: { conflict: true } }]);
  assert.ok(app.get('detail').textContent.includes('가격 예측은 오를 것으로 보지만, 위험 신호가 많아요.'));
});

test('detail: the verdict box shows the probability as a big number with a bar and its warning line', async () => {
  const app = appFixture('#6');
  await app.load([{ no: 6, name: 'G', final_price: 10000, inst_competition: 900, retail_competition: 524, warning_pre: 'warn',
    prediction: { open_down: { p_down: 0.16, threshold: 0.3, warn: false } } }]);
  const box = app.get('detail').querySelector('.verdict');
  assert.equal(box.querySelector('.gauge-value').textContent, '16%첫날 공모가보다 낮게 시작할 확률');
  assert.equal(box.querySelector('.gauge-fill').getAttribute('style'), 'width:16%');
  assert.equal(box.querySelector('.gauge-mark').getAttribute('style'), 'left:30%');
  assert.equal(box.querySelector('.gauge-rule').textContent, '30%부터 경고');
  assert.equal(box.querySelector('.shift').textContent, '청약 전: 하락 경고에서 바뀜');
  assert.equal(box.querySelector('.shift-note').textContent, '일반청약 524대 1 반영');
});

test('detail: the verdict box never lists risk signals; they stay in the table below', async () => {
  const app = appFixture('#7');
  await app.load([{ no: 7, name: 'W', final_price: 10000, inst_competition: 100, warning: 'warn',
    signals: [{ key: 'lockup', label: '의무보유확약', value: 1.8, flag: true, rule: '5% 미만', severity: 1 }] }]);
  const box = app.get('detail').querySelector('.verdict');
  assert.equal(box.querySelector('.why'), null);
  assert.ok(!box.textContent.includes('의무보유확약'));
  assert.equal('why' in calendar.verdictHeader({ no: 7, inst_competition: 100, warning: 'warn' }), false);
});

test('detail: how often this warning was right sits directly under the warning title, above the gauge', async () => {
  const app = appFixture('#8');
  await app.load([{ no: 8, name: 'T', final_price: 10000, inst_competition: 100, warning: 'strong',
    prediction: { open_down: { p_down: 0.62, threshold: 0.3, warn: true, strong_warned: 9, strong_caught: 7 } } }]);
  const box = app.get('detail').querySelector('.verdict');
  assert.deepEqual(box.children.map(el => el.className || el.tag), ['has-tip', 'trust', 'gauge']);
});

// ---- Listed stocks keep the judgment saved before listing; screen cleanup ----
const judged = (o = {}) => ({ no: 77, name: 'A', listing_date: '2026-11-30', judgment: 'strong', down: true, change: -0.26, ...o });
const LEDGER = { since: '2026-11-18', post: model({ items: [judged()] }), pre: model({ items: [judged({ no: 88, name: 'B', judgment: 'none', down: false, change: 0.06 })] }) };

test('listedVerdict: the saved judgment next to what really happened, the after-subscription one first', () => {
  const listed = no => ({ no, first_close: 9000 });
  assert.deepEqual(calendar.listedVerdict(listed(77), LEDGER), { kind: 'warn', when: '청약 마감 뒤 판단', title: '강한 하락 경고', actual: '실제: 공모가보다 낮게 시작' });
  assert.deepEqual(calendar.listedVerdict(listed(88), LEDGER), { kind: 'ok', when: '청약 전 판단', title: '경고 없음', actual: '실제: 공모가 이상에서 마감' });
  const both = { post: LEDGER.post, pre: { items: [judged({ judgment: 'none' })] } };
  assert.equal(calendar.listedVerdict(listed(77), both).when, '청약 마감 뒤 판단');
  assert.equal(calendar.listedVerdict({ no: 77 }, LEDGER), null);       // not listed yet
  assert.equal(calendar.listedVerdict(listed(5), LEDGER), null);        // nothing saved
  assert.equal(calendar.listedVerdict(listed(77), null), null);
  assert.equal(calendar.listedVerdict(listed(77), { post: model() }), null);  // data from before items existed
});

test('detail: a listed stock shows the saved judgment above its result numbers', async () => {
  const app = appFixture('#77');
  await app.load(undefined, LEDGER);
  const box = app.get('detail').querySelector('.verdict');
  assert.equal(box.className, 'verdict warn');
  assert.equal(box.textContent, '청약 마감 뒤 판단강한 하락 경고실제: 공모가보다 낮게 시작');
  const order = app.get('detail').querySelector('.panel').children.map(el => el.className);
  assert.ok(order.indexOf('verdict warn') < order.indexOf('facts result'));
});

test('record screen lists which stocks each count came from, and a row opens the stock', async () => {
  const app = appFixture('#record');
  await app.load(undefined, LEDGER);
  const rows = app.get('record').querySelectorAll('.row');
  assert.deepEqual(rows.map(el => el.textContent), ['B경고 없음 · 첫날 마지막 가격+6%', 'A강한 하락 경고 · 첫날 시작 가격-26%']);
  assert.deepEqual(rows.map(el => el.querySelector('.badge').className), ['badge gain', 'badge loss']);
  rows[1].click();
  assert.equal(app.location.hash, '#77');
});

test('signalCountTone: red only with a warning or two or more risk signals', () => {
  assert.equal(calendar.signalCountTone({ flag_count: 1, inst_competition: 9 }), '');
  assert.equal(calendar.signalCountTone({ flag_count: 0, inst_competition: 9 }), '');
  assert.equal(calendar.signalCountTone({ flag_count: 2, inst_competition: 9 }), 'risk');
  assert.equal(calendar.signalCountTone({ flag_count: 1, inst_competition: 9, warning: 'warn' }), 'risk');
});

test('factGrid: a withdrawn stock shows no deposit and no listing or refund day', () => {
  const g = factGrid({ ...WD, final_price: 10000, retail_deposit_pct: 50, refund_date: '2026-11-27' }, '2026-11-20');
  assert.deepEqual(g.map(c => c.k), ['공모가', '청약']);
  assert.ok(!g[1].extra);
});

test('detail: the model fold does not repeat the probability already shown in the box', async () => {
  const app = appFixture('#2343', { now: '2026-12-05T03:00:00Z' });
  const prob = { p_down: 0.4, threshold: 0.35, warn: true };
  await app.load([{ ...ENKI, warning: null, prediction: { ...PRICE_PREDICTION, prob, open_down: { p_down: 0.16, threshold: 0.3, warn: false } } }]);
  const text = modelBlock(app.get('detail')).textContent;
  assert.ok(!text.includes('16%'));
  assert.ok(text.includes('청약 전 판단: 첫날 공모가보다 낮게 마칠 확률'));
  assert.ok(text.includes('40%'));
  const headings = modelBlock(app.get('detail')).querySelectorAll('.model-heading').map(el => el.textContent);
  assert.ok(headings.includes('참고: 가격 예측'));  // the error margin stays on the rows only
});

test('detail: when the box shows the pre-subscription probability, the fold has no probability section', async () => {
  const app = appFixture('#2343', { now: '2026-12-05T03:00:00Z' });
  await app.load([{ ...ENKI, prediction: { ...PRICE_PREDICTION, prob: { p_down: 0.4, threshold: 0.35, warn: true }, open_down: null } }]);
  assert.ok(!modelBlock(app.get('detail')).textContent.includes('확률'));
});

test('past screen: says what the percentage is, and a closed subscription no longer shows its deposit', async () => {
  const app = appFixture('#past');
  const money = { final_price: 10000, retail_deposit_pct: 50 };
  await app.load([
    { no: 1, name: '대기주', sub_start: '2026-11-18', sub_end: '2026-11-19', listing_date: '2026-12-02', inst_competition: 100, ...money },
    { no: 2, name: '상장주', first_close: 9000, listing_date: '2026-11-20', ...money },
    { no: 3, name: '철회주', withdrawn: '2026-11-20', sub_start: '2026-11-30', sub_end: '2026-12-01', ...money },
  ]);
  const list = app.get('closed-list');
  assert.equal(list.querySelector('.result-note').textContent, '%는 공모가와 비교한 첫날 마지막 가격');
  assert.ok(list.querySelector('.result-note').className.includes('signal-note'));
  assert.ok(!list.textContent.includes('최소 증거금'));
});

// ---- small wording and rounding fixes ----
test('gauge: a probability just under the threshold is not rounded up onto the warning line', () => {
  const at = (p_down, threshold) => verdictHeader({ no: 1, inst_competition: 900, prediction: { open_down: { p_down, threshold, warn: p_down >= threshold } } }).gauge;
  assert.equal(at(0.296, 0.3).p, 29);
  assert.equal(at(0.301, 0.304).p, 29);
  assert.equal(at(0.3, 0.3).p, 30);
  assert.equal(at(0.16, 0.3).p, 16);
});

test('mood help says the line is not one of the counted risk signals', () => {
  assert.ok(calendar.GLOSSARY.mood.endsWith('위험 신호 개수에는 넣지 않아요.'));
});

test('verdictHeader: waiting for the demand forecast, the box says when it runs', () => {
  const wait = o => verdictHeader({ no: 1, inst_competition: null, ...o }).trust;
  assert.equal(wait({ demand_start: '2026-11-25', demand_end: '2026-12-01' }), '수요예측 11/25~12/1');
  assert.equal(wait({ demand_start: '2026-11-25' }), '수요예측 11/25부터');
  assert.equal(wait({}), null);
});

test('signalRows: a share known only by its ceiling says so and counts as normal', () => {
  const [row] = signalRows({ signals: [{ key: 'below_band', label: '하단 미만 신청', value: null, max: 0.63, flag: false, rule: '20% 이상' }] });
  assert.equal(row.text, '0.63% 이하');
  assert.equal(row.tone, 'ok');
});

test('signalRows: a share known only by its floor says so and counts as risk', () => {
  const [row] = signalRows({ signals: [{ key: 'below_band', label: '하단 미만 신청', value: null, min: 25, flag: true, rule: '20% 이상', severity: 0.25 }] });
  assert.equal(row.text, '25% 이상');
  assert.equal(row.tone, 'risk');
});
