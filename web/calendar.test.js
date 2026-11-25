import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { monthGrid, barsForMonth, listForMonth, needsRefresh, splitSegments, signalRows, evidenceLine, trustText, verdictHeader, factGrid, resultGrid, todayStrip, pastWeeks, countBarsIn, showApplyButton, pushPanelState, pushTargetNo, countMarksIn, UPCOMING_DAYS } from './calendar.js';
import { dayAriaLabel, filterListGroups, readListFilters, saveListFilters, minimumDeposit, predictionRangeLabel, splitSimilarStocks, monthShiftFromKey } from './calendar.js';

const A = { no: 77, name: 'A', sub_start: '2026-11-27', sub_end: '2026-11-30', flag_count: 2, is_spac: false };

test('bar spans month boundary', () => {
  assert.deepEqual(barsForMonth([A], 2026, 11).map(b => [b.start, b.end]), [['2026-11-27', '2026-11-30']]);
  const dec = [{ ...A, sub_end: '2026-12-01' }];
  assert.deepEqual(barsForMonth(dec, 2026, 11).map(b => [b.start, b.end]), [['2026-11-27', '2026-11-30']]);
  assert.deepEqual(barsForMonth(dec, 2026, 12).map(b => [b.start, b.end]), [['2026-12-01', '2026-12-01']]);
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
  assert.deepEqual(badgeInfo({ ...base, flag_count: 5, warning: 'warn' }), { text: '하락 경고', tone: 'risk' });
});
test('badgeInfo: waiting and spac', () => {
  assert.deepEqual(badgeInfo({ ...base, inst_competition: null }), { text: '대기 중', tone: 'wait' });
  assert.deepEqual(badgeInfo({ ...base, is_spac: true }), { text: '스팩', tone: 'spac' });
});

test('badgeInfo: a pending demand forecast shows its KST schedule', () => {
  const ipo = { ...base, inst_competition: null, demand_start: '2026-12-02', demand_end: '2026-12-08' };
  assert.deepEqual(badgeInfo(ipo, '2026-11-24'), { text: '수요예측 12/2', tone: 'wait' });
  for (const today of ['2026-12-02', '2026-12-05', '2026-12-08']) {
    assert.deepEqual(badgeInfo(ipo, today), { text: '수요예측 중', tone: 'wait' });
  }
  assert.equal(badgeInfo(ipo, '2026-12-09').text, '대기 중');
  assert.equal(badgeInfo(ipo).text, '대기 중');
  assert.equal(badgeInfo({ ...ipo, inst_competition: 100 }, '2026-11-24').text, '신호 없음');
});

test('badgeInfo: missing or invalid demand dates fall back to waiting when needed', () => {
  const ipo = { ...base, inst_competition: null, demand_start: '2026-12-02', demand_end: '2026-12-08' };
  for (const demand_start of [null, '2026-12-2', '2027-02-30', '미정']) {
    assert.equal(badgeInfo({ ...ipo, demand_start }, '2026-11-24').text, '대기 중');
  }
  assert.equal(badgeInfo({ ...ipo, demand_end: null }, '2026-11-24').text, '수요예측 12/2');
  assert.equal(badgeInfo({ ...ipo, demand_end: '2026-12-32' }, '2026-12-05').text, '대기 중');
});
test('staleHours counts whole hours since update', () => {
  assert.equal(staleHours('2026-11-17T08:00:00+09:00', Date.parse('2026-11-18T00:00:00+09:00')), 16);
  assert.equal(staleHours('garbage', Date.now()), null);
});

test('badgeInfo: model warning shows even when signals are few', () => {
  const warn = { ...base, flag_count: 1, prediction: { prob: { warn: true } } };
  assert.deepEqual(badgeInfo(warn), { text: '하락 경고', tone: 'risk' });
  const openWarn = { ...base, prediction: { prob: { warn: false }, open_down: { warn: true } } };
  assert.deepEqual(badgeInfo(openWarn), { text: '하락 경고', tone: 'risk' });
});

test('badgeInfo: after subscription the open-price judgment replaces the pre-subscription one', () => {
  const calmAfter = { ...base, flag_count: 1, prediction: { prob: { warn: true }, open_down: { warn: false } } };
  assert.deepEqual(badgeInfo(calmAfter), { text: '신호 1개', tone: 'wait' });
});

test('badgeInfo: warning level from the data wins', () => {
  assert.deepEqual(badgeInfo({ ...base, warning: 'strong' }), { text: '강한 하락 경고', tone: 'risk' });
  assert.deepEqual(badgeInfo({ ...base, warning: 'warn', prediction: { prob: { warn: true } } }), { text: '하락 경고', tone: 'risk' });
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

test('recordRows: counts only, per model, with a pending row and the too-early note', () => {
  const r = recordRows({ since: '2026-11-18', pre: model(), post: model({ saved: 0, resolved: 0, pending: 0, warned: 0, caught: 0, n_down: 0 }) });
  assert.deepEqual(r.rows, [
    ['청약 전 모델 (종가 기준)', '경고 2개 중 1개 적중 · 하락 2개 중 1개 포착'],
    ['청약 전 모델 강한 하락 경고', '1개 중 1개 적중'],
    ['청약 전 모델 결과 대기', '1개'],
  ]);
  assert.equal(r.early, true);
  assert.ok(r.rows.every(([, v]) => !v.includes('%')));
});

test('recordRows: nothing saved yet, or no ledger at all', () => {
  const none = model({ saved: 0, resolved: 0, pending: 0, warned: 0, caught: 0, strong_warned: 0, strong_caught: 0, n_down: 0 });
  assert.deepEqual(recordRows({ since: '2026-11-18', pre: none, post: none }).rows, []);
  assert.equal(recordRows(null), null);
});

test('recordRows: unresolved predictions produce a pending total and no score rows', () => {
  const pre = model({ saved: 2, resolved: 0, pending: 2, warned: 0, caught: 0, n_down: 0 });
  const post = model({ saved: 1, resolved: 0, pending: 1, warned: 0, caught: 0, n_down: 0 });
  assert.deepEqual(recordRows({ pre, post }), { rows: [], early: true, waiting: 3 });
  const mixed = recordRows({ pre: model(), post });
  assert.equal(mixed.waiting, 0);
  assert.deepEqual(mixed.rows.filter(([label]) => label.startsWith('청약 마감 후')), [['청약 마감 후 모델 결과 대기', '1개']]);
});

test('recordRows: enough declines drops the too-early note', () => {
  assert.equal(recordRows({ since: 'x', pre: model({ n_down: 10, early: false }), post: model({ saved: 0, early: false }) }).early, false);
});

import { verdictInfo } from './calendar.js';

test('badgeInfo: a listed stock shows its actual first-day return', () => {
  assert.deepEqual(badgeInfo({ ...base, first_close: 6000, final_price: 10000, flag_count: 3 }), { text: '-40%', tone: 'loss' });
  assert.deepEqual(badgeInfo({ ...base, first_close: 16500, final_price: 10000 }), { text: '+65%', tone: 'done' });
  assert.deepEqual(badgeInfo({ ...base, first_close: 10000, final_price: 10000 }), { text: '+0%', tone: 'done' });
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

test('groupForList: applied and not yet listed come first, whatever month is shown, by listing date', () => {
  assert.deepEqual(nos(groupForList(SET, 2026, 11, TODAY, APPLIED).applied), [1, 8]);
  assert.deepEqual(nos(groupForList(SET, 2026, 12, TODAY, APPLIED).applied), [1, 8]);
  assert.deepEqual(nos(groupForList(SET, 2027, 3, TODAY, APPLIED).applied), [1, 8]);
});

test('groupForList: an applied stock that already listed belongs to the finished group', () => {
  const g = groupForList(SET, 2026, 11, TODAY, APPLIED);
  assert.ok(nos(g.done).includes(2) && !nos(g.applied).includes(2));
});

test('groupForList: a closed, unlisted stock that was not applied for is finished; the deadline day is still upcoming', () => {
  const g = groupForList(SET, 2026, 11, TODAY, APPLIED);
  assert.ok(nos(g.done).includes(3));
  assert.ok(nos(g.upcoming).includes(4));  // sub_end === today: no closing time in the data, so it counts as running
});

test('groupForList: upcoming is sorted by subscription start, spacs included, applied stocks excluded', () => {
  assert.deepEqual(nos(groupForList(SET, 2026, 11, TODAY, APPLIED).upcoming), [4, 5, 6, 7]);
});

test('groupForList: finished is most recent first', () => {
  assert.deepEqual(nos(groupForList(SET, 2026, 11, TODAY, APPLIED).done), [3, 2]);
});

test('groupForList: a stock spanning two months shows in both months', () => {
  assert.ok(nos(groupForList(SET, 2026, 12, TODAY, APPLIED).upcoming).includes(7));
  assert.deepEqual(nos(groupForList(SET, 2026, 12, TODAY, APPLIED).done), []);
});

test('groupForList: empty groups are empty arrays; applied without a listing date goes last', () => {
  assert.deepEqual(groupForList([], 2026, 11, TODAY, new Set()), { applied: [], upcoming: [], done: [] });
  const g = groupForList([mk(9, '2026-11-16', '2026-11-17'), mk(1, '2026-11-16', '2026-11-17', { listing_date: '2026-11-26' })], 2026, 11, TODAY, new Set([9, 1]));
  assert.deepEqual(nos(g.applied), [1, 9]);
  assert.deepEqual(groupForList([{ no: 1, name: 'x' }], 2026, 11, TODAY, new Set()).upcoming, []);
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

test('barLabel: a one-day continuation piece carries the name too (the bar ellipsis cuts it), same marks as any bar', () => {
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

test('signalRows: risk first (largest severity first), then unknown, then normal; each row has value text and its rule', () => {
  const rows = signalRows({ signals: [
    sig('float', '유통가능물량', 20, false, '35% 이상', 0.57),
    sig('below_band', '하단 미만 신청', null, null, '20% 이상', null),
    sig('inst_competition', '기관 경쟁률', 173.4, true, '300대 1 미만', 1.73),
    sig('lockup', '의무보유확약', 0.57, true, '5% 미만', 8.77),
  ] });
  assert.deepEqual(rows.map(r => [r.label, r.text, r.rule, r.tone]), [
    ['의무보유확약', '0.57%', '5% 미만', 'risk'],
    ['기관 경쟁률', '173대 1', '300대 1 미만', 'risk'],
    ['하단 미만 신청', '확인 불가', '20% 이상', 'unknown'],
    ['유통가능물량', '20%', '35% 이상', 'ok'],
  ]);
});

test('signalRows: price position and market mood wording; old data without rule says 확인 불가 in the rule column', () => {
  const by = Object.fromEntries(signalRows(UCAST).map(r => [r.label, r]));
  assert.equal(by['공모가 위치'].text, '하단 확정');
  assert.equal(by['최근 시장 분위기'].text, '6/10 하락');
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

test('evidenceLine: the two most severe risk signals as short phrases (rounded like the mockup)', () => {
  assert.equal(evidenceLine(UCAST), '기관 주문 56%⁠가 희망가 하단 아래, 의무보유확약 0.6%');
  const one = { signals: [sig('inst_competition', '기관 경쟁률', 173.4, true, '300대 1 미만', 1.73), sig('lockup', '확약', 9, false, '5% 미만', 0.5)] };
  assert.equal(evidenceLine(one), '기관 경쟁률 173대 1');
  assert.equal(evidenceLine({ signals: [sig('lockup', '확약', 9, false, '5% 미만', 0.5)] }), '');
  const two = evidenceLine({ signals: [
    sig('price_position', '', 19000, true, '하단 이하', 1.0), sig('float', '', 36.81, true, '35% 이상', 1.05),
    sig('mood', '', 0.6, true, '5/10 이상', 1.2)] });
  assert.equal(two, '최근 공모주 10개 중 6개 하락, 유통가능물량 37%');
  assert.equal(evidenceLine({ signals: [sig('price_position', '', 19000, true, '하단 이하', 1.0)] }), '공모가가 희망 하단에 확정');
});

test('trustText: the past hit record as a sentence', () => {
  assert.equal(trustText({ warned: 10, caught: 7, n_down: 18 }, false), '과거 이 경고 10번 중 7번이 실제로 하락했어요');
  assert.equal(trustText({ strong_warned: 4, strong_caught: 3, warned: 10, caught: 7, n_down: 18 }, true), '과거 이 경고 4번 중 3번이 실제로 하락했어요');
  assert.equal(trustText({ precision: 0.62, recall: 0.5 }, false), '과거 이 경고의 62%가 실제로 하락했어요');
  assert.equal(trustText({}, false), null);
});

test('verdictHeader: warning box, no-warning line, waiting, spac and listed stocks', () => {
  assert.deepEqual(verdictHeader(UCAST), { kind: 'warn', title: '강한 하락 경고', why: '기관 주문 56%⁠가 희망가 하단 아래, 의무보유확약 0.6%', trust: '과거 이 경고 10번 중 7번이 실제로 하락했어요', conflict: false, shift: null, predictionConflict: null });
  const calm = verdictHeader({ ...UCAST, warning: null, signals: [sig('lockup', '확약', 9, false, '5% 미만', 0.5)], prediction: {} });
  assert.deepEqual(calm, { kind: 'ok', title: '하락 경고 없음', why: '', trust: null, conflict: false, shift: null, predictionConflict: null });
  assert.equal(verdictHeader({ ...UCAST, warning: null, prediction: { conflict: true } }).conflict, true);
  assert.deepEqual(verdictHeader({ ...UCAST, inst_competition: null }), { kind: 'wait', title: '기관 수요예측 결과가 아직 없어요', why: '', trust: null, conflict: false, shift: null, predictionConflict: null });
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
  assert.equal(verdict.title, badgeInfo(ipo).text);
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
  assert.equal(v.title, '하락 경고는 아니에요 · 위험\u00a0신호\u00a06개');
  assert.equal(v.why, '');
  const one = verdictHeader({ ...UCAST, warning: null, signals: [UCAST_SIGNALS[0], { ...UCAST_SIGNALS[1], flag: false }], prediction: {} });
  assert.equal(one.kind, 'ok');
  assert.equal(one.title, '하락 경고 없음');
  assert.equal(one.why, '위험 신호 1개, 모델 기준으로는 경고 아님');
});

test('verdictHeader: the caution box starts at exactly 2 risk signals', () => {
  const two = verdictHeader({ ...UCAST, warning: null, signals: [UCAST_SIGNALS[0], UCAST_SIGNALS[1]], prediction: {} });
  assert.equal(two.kind, 'caution');
  assert.equal(two.title, '하락 경고는 아니에요 · 위험\u00a0신호\u00a02개');
  assert.equal(verdictHeader({ ...UCAST, warning: null, signals: [UCAST_SIGNALS[0]], prediction: {} }).kind, 'ok');
});

// A stock whose pre-subscription judgment differs from the one after the subscription closed (the open-price model).
const SHIFT = { ...UCAST, warning: null, warning_pre: 'strong', retail_competition: 172.0,
  prediction: { open_down: { p_down: 0.213, threshold: 0.25, warn: false } } };

test('verdictHeader: the judgment changed after the subscription (strong warning before, none now)', () => {
  const v = verdictHeader(SHIFT);
  assert.equal(v.kind, 'caution');   // UCAST carries 6 risk signals
  assert.deepEqual(v.shift, ['시초가가 공모가보다 낮을 확률 21% (경고\u00a0기준\u00a025%)', '청약 전엔 강한 하락 경고였지만, 일반청약 경쟁률 172대 1을 반영해 경고 없음으로 바뀌었어요.']);
  assert.equal(v.why, '');   // the transition lines replace the risk-signal line
});

test('verdictHeader: the judgment changed the other way (none before, warning now)', () => {
  const v = verdictHeader({ ...SHIFT, warning: 'warn', warning_pre: null, prediction: { open_down: { p_down: 0.31, threshold: 0.25, warn: true, warned: 16, caught: 10 } } });
  assert.equal(v.kind, 'warn');
  assert.deepEqual(v.shift, ['시초가가 공모가보다 낮을 확률 31% (경고\u00a0기준\u00a025%)', '청약 전엔 경고가 없었지만, 일반청약 경쟁률 172대 1을 반영해 하락 경고로 바뀌었어요.']);
  const sw = verdictHeader({ ...SHIFT, warning: 'warn', warning_pre: 'strong', prediction: SHIFT.prediction });   // strong before, plain warning now: also a change
  assert.equal(sw.shift[1], '청약 전엔 강한 하락 경고였지만, 일반청약 경쟁률 172대 1을 반영해 하락 경고로 바뀌었어요.');
});

test('verdictHeader: no transition lines when both judgments agree, without an open-price model, or in old data', () => {
  assert.equal(verdictHeader({ ...SHIFT, warning_pre: null }).shift, null);                          // none before, none now
  assert.equal(verdictHeader({ ...UCAST, warning_pre: 'strong' }).shift, null);                      // warning and pre agree
  assert.equal(verdictHeader({ ...SHIFT, prediction: { prob: { p_down: 0.36 } } }).shift, null);     // before the subscription closed: no open_down
  const old = { ...SHIFT }; delete old.warning_pre;
  assert.equal(verdictHeader(old).shift, null);                                                       // data from before the field existed
  assert.equal(verdictHeader({ ...SHIFT, retail_competition: null }).shift[1], '청약 전엔 강한 하락 경고였지만, 일반청약 경쟁률을 반영해 경고 없음으로 바뀌었어요.');
});

test('factGrid: four cells with real values, sub text and unknowns', () => {
  assert.deepEqual(factGrid(UC2, '2026-11-19'), [
    { k: '공모가', v: '19,000원', s: '희망 19,000~23,000원', unknown: false, today: false },
    { k: '최소 증거금', v: '95,000원', s: '10주 기준, 증거금 50%', unknown: false, today: false, tip: 'deposit' },
    { k: '청약', v: '11/18~11/19', s: '오늘 마감', unknown: false, today: true },
    { k: '상장 · 환불', v: '11/30', s: '환불 11/23', unknown: false, today: false },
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
  assert.equal(u[3].s, '환불일 확인 불가');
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
  assert.deepEqual(verdictHeader(WD), { kind: 'wait', title: '청약이 철회됐어요', why: '', trust: null, conflict: false, shift: null, predictionConflict: null });
  assert.equal(factGrid(WD, '2026-11-20')[2].s, '철회됨');
});

test('withdrawn: list groups, alarms and listing marks', () => {
  const ipos = [WD, S(8, '정상', { sub_start: '2026-11-23', sub_end: '2026-11-24' })];
  const g = groupForList(ipos, 2026, 11, '2026-11-20', new Set());
  assert.deepEqual(g.upcoming.map(i => i.no), [8]);
  assert.deepEqual(g.done.map(i => i.no), [7]);                        // not applied: with the finished ones
  const mine = groupForList(ipos, 2026, 11, '2026-11-20', new Set([7]));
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

test('groupForList upcoming: the same for every shown month, from today to 30 days ahead, running stocks included', () => {
  const T = '2026-11-18';
  const ipos = [
    mk(1, '2026-11-16', '2026-11-18'),                       // deadline today: running
    mk(2, '2026-12-18', '2026-12-19'),                       // exactly 30 days ahead: in
    mk(3, '2026-12-19', '2026-12-20'),                       // 31 days: out
    mk(4, '2026-12-02', '2026-12-03'), mk(5, '2026-11-17', '2026-11-17'),   // 5 is over
  ];
  const up = (y, m) => nos(groupForList(ipos, y, m, T, new Set()).upcoming);
  assert.equal(UPCOMING_DAYS, 30);
  assert.deepEqual(up(2026, 11), [1, 4, 2]);
  assert.deepEqual(up(2026, 12), [1, 4, 2]);
  assert.deepEqual(up(2027, 5), [1, 4, 2]);
});

test('groupForList upcoming: applied and withdrawn stocks stay out', () => {
  const T = '2026-11-18';
  const ipos = [mk(1, '2026-11-20', '2026-11-21'), mk(2, '2026-11-20', '2026-11-21', { withdrawn: '2026-11-19' }), mk(3, '2026-11-22', '2026-11-23')];
  assert.deepEqual(nos(groupForList(ipos, 2026, 11, T, new Set([1])).upcoming), [3]);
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

test('signalRows: explain absent values while keeping the risk rule', () => {
  const rows = signalRows({ signals: [sig('float', '유통가능물량', 20, false, '35% 이상'), sig('lockup', '확약', null, null, '5% 미만')] });
  assert.equal(rows[0].rule, '5% 미만');
  assert.equal(rows[0].reason, '공개 자료에서 값을 확인하지 못했어요');
  assert.equal(rows[1].reason, null);
});

test('minimumDeposit: use the confirmed price or the top of the band, with a known deposit rate', () => {
  const ipo = { final_price: 19000, band_high: 23000, retail_deposit_pct: 50 };
  assert.equal(minimumDeposit(ipo), '95,000원');
  assert.equal(minimumDeposit({ ...ipo, final_price: null }), '115,000원');
  assert.equal(minimumDeposit({ ...ipo, retail_deposit_pct: null }), null);
  assert.equal(minimumDeposit({ retail_deposit_pct: 50 }), null);
  assert.equal(minimumDeposit({ ...ipo, retail_deposit_pct: 0 }), '0원');
});

test('filterListGroups: intersect both filters, keeping group order and counting only hidden list rows', () => {
  const groups = { applied: [{ no: 1, underwriters: ['NH투자증권'] }], upcoming: [
    { no: 2, is_spac: true, underwriters: ['NH투자증권'] }, { no: 3 }, { no: 4, underwriters: ['NH투자증권'] },
  ], done: [{ no: 5, underwriters: ['NH투자증권'] }, { no: 6, underwriters: ['한국투자증권'] }] };
  const mine = new Set(['NH투자증권']);
  const opts = { mine: true, noSpac: true };
  let result = filterListGroups(groups, opts, mine);
  assert.deepEqual([nos(result.applied), nos(result.upcoming), nos(result.done), result.hidden], [[1], [4], [5], 3]);
  result = filterListGroups(groups, opts, new Set());
  assert.deepEqual([nos(result.upcoming), result.hidden], [[3, 4], 1]);
  assert.deepEqual(filterListGroups(groups, { mine: false, noSpac: false }, mine), { ...groups, hidden: 0 });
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
