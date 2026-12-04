import { monthGrid, barsForMonth, badgeInfo, staleHours, needsRefresh, recordRows, parseRoute, groupForList, listingLabel, readApplied, saveApplied, appliedAvailable, toggleApplied, listingAlarms, barLabel, markToast, dayStatus, listingMarks, barTone, offerInfoRows, layoutWeek, splitSegments, signalRows, signalCountText, moodReference, verdictHeader, patternSummary, GLOSSARY, factGrid, resultGrid, todayStrip, pastWeeks, countBarsIn, subscribeActions, pushPanelState, pushTargetNo, countMarksIn, laterWeeks, listedVerdict, signalCountTone } from './calendar.js';
import { dayAriaLabel, filterListGroups, readListFilters, saveListFilters, minimumDeposit, predictionRangeLabel, splitSimilarStocks, similarBasis, monthShiftFromKey, upcomingByWeek, defaultUpcomingWeek, pastSections, parseRouteHash, barsForWeek } from './calendar.js';
import { kstToday, signalTableNote, UPCOMING_DAYS } from './calendar.js';
import { brokerLinks, showBrokerButtons, isAndroid, brokerAction, isNativeApp, normalizeBroker, readMyBrokers, saveMyBrokers, toggleMyBroker, myBrokerMatches } from './brokers.js';

const $ = id => document.getElementById(id);
const loadedAt = Date.now();
const state = { ipos: [], year: 0, month: 0, selected: null, ledger: null, routed: false, tab: 'list', applied: new Set(), myBrokers: new Set(), hintNo: null, canApply: false, alarmOff: false, weekOpen: {}, withdrawnOpen: false, pastOpen: false, laterOpen: false, pastKey: '', push: { perm: null }, load: 'idle', filters: null };

function h(tag, props, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k === 'class') el.className = v;
    else if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? '' : v);
  }
  for (const kid of kids.flat()) {
    if (kid == null || kid === false) continue;
    el.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  }
  return el;
}

const md = iso => `${Number(iso.slice(5, 7))}/${Number(iso.slice(8, 10))}`;
const won = n => `${Number(n).toLocaleString('ko-KR')}원`;
const pct = (r, digits = 0) => `${r >= 0 ? '+' : ''}${(r * 100).toFixed(digits)}%`;

const calendarUrl = () => location.pathname + location.search;
const TAB_VIEWS = { list: 'v-list', past: 'v-past', record: 'v-record' };
let lastEntry = { view: 'list', tab: 'list' };
let pendingDetail;
let invalidDetail;
let focusTab;

// Keep one history entry above the calendar for either secondary tab.
function selectTab(view, hash, keyboard) {
  if (state.view === view) return;
  focusTab = keyboard ? view : null;
  if (view === 'list') { goBack(); return; }
  if (state.view === 'list') history.pushState({ app: true }, '', hash);
  else history.replaceState({ app: true }, '', hash);
  route();
}

function select(no) {
  if (!state.routed) { location.hash = String(no); return; }
  const hash = `#${no}`;
  if (parseRoute(hash, state.ipos).view !== 'detail' || state.selected === Number(no)) return;
  const entry = { app: true, tab: state.tab };
  if (state.view === 'detail') history.replaceState(entry, '', hash);
  else history.pushState(entry, '', hash);
  route();
}

function goBack() {
  if (state.view !== 'list' && !pendingDetail) history.back();
}

// Mark the initial entry before fetching. A hash added during fetch already has that entry underneath.
function seedHistory() {
  if (!history.state?.app) {
    const hash = location.hash;
    history.replaceState({ app: true }, '', calendarUrl());
    if (parseRouteHash(hash).view !== 'list') history.pushState({ app: true }, '', hash);
  }
  route();
}

function renderCalendar(today = kstToday()) {
  const { year, month } = state;
  const title = $('month');
  const returnButton = $('current-month');
  const current = year === Number(today.slice(0, 4)) && month === Number(today.slice(5, 7));
  const restoreFocus = current && document.activeElement === returnButton;
  title.textContent = `${year}년 ${month}월`;
  returnButton.hidden = current;
  if (restoreFocus) title.focus({ preventScroll: true });
  const bars = barsForMonth(state.ipos, year, month);
  const marks = listingMarks(state.ipos, state.applied, year, month);  // listing days of the stocks I applied for
  const weeks = $('weeks');
  weeks.replaceChildren();
  const grid = monthGrid(year, month);
  // The weeks of the shown month that are already over fold into one line (only in the month that contains today).
  if (state.pastKey !== `${year}-${month}`) { state.pastKey = `${year}-${month}`; state.pastOpen = false; state.laterOpen = false; }
  const past = pastWeeks(grid, today, year, month);
  if (past.count) {
    const n = countBarsIn(bars, past.from, past.to);
    const mine = countMarksIn(marks, past.from, past.to);   // my listing days hidden in the folded weeks
    const fold = h('button', { class: 'past', type: 'button', 'aria-expanded': String(state.pastOpen),
      onclick: () => { state.pastOpen = !state.pastOpen; renderCalendar(); $('weeks').querySelector('.past')?.focus(); } },
      h('span', {}, `${md(past.from)}~${md(past.to)} 지난 청약 `, h('b', {}, `${n}건`), mine ? ` · 내 종목 ${mine}` : ''));
    weeks.append(fold);
  }
  const later = laterWeeks(grid, bars, marks, today, year, month);
  for (const [wi, week] of grid.entries()) {
    if (wi < past.count && !state.pastOpen) continue;
    if (wi >= later.fromIndex && !state.laterOpen) continue;
    const barSegs = barsForWeek(bars, week);
    // A listing mark is "dot + name": it starts in its own listing-day cell and runs right over the free cells (layoutWeek), placed after the bars.
    const markSegs = marks.filter(m => week.includes(m.date)).map(m => ({ mark: m, c0: week.indexOf(m.date) }));
    const { items } = layoutWeek(barSegs, markSegs);
    const el = h('div', { class: 'week' },
      week.map(d => d
        ? h('div', { class: `day${d === today ? ' today' : ''}`, role: 'img', 'aria-label': dayAriaLabel(d) }, Number(d.slice(8)))
        : h('div', { class: 'day empty', 'aria-hidden': 'true' })));
    const todayColumn = week.indexOf(today);
    if (todayColumn >= 0) el.append(h('span', { class: 'today-column', 'aria-hidden': 'true', style: `grid-column:${todayColumn + 1} / ${todayColumn + 2}` }));
    for (const { seg, lane, c0, c1 } of items) {
      const place = `grid-column:${c0 + 1} / ${c1 + 2};grid-row:${lane + 2}`;
      if (seg.mark) {
        const m = seg.mark;
        const mipo = state.ipos.find(i => i.no === m.no);
        const now = dayStatus(mipo, today) === '오늘 상장';
        el.append(h('button', {
          class: `bar mark${m.listed ? ' done' : ''}${m.risk ? ' risk' : ''}${now ? ' now' : ''}${state.selected === m.no ? ' selected' : ''}`,
          type: 'button',
          style: place,
          'aria-label': `${m.name} 상장일 ${md(m.date)}, 청약 신청함${m.risk ? ', 하락 경고' : ''}`,
          onclick: () => select(m.no),
        }, `${m.risk ? '⚠ ' : ''}${m.name}`));  // too long for the free cells: the bar's ellipsis cuts it
        continue;
      }
      const ipo = state.ipos.find(i => i.no === seg.b.no);
      const bt = barTone(ipo, today);  // a subscription that is over is "done" (and carries no warning mark)
      const label = barLabel({ name: seg.b.name, risk: bt === 'risk', applied: state.applied.has(ipo.no) });
      const badge = badgeInfo(ipo, today);
      const status = badge.schedule ?? badge.text?.replace(/^⚠ /, '') ?? '대기 중';
      const contL = seg.contL ? ' cont-l' : '';
      const contR = seg.contR ? ' cont-r' : '';
      el.append(h('button', {
        class: `bar ${bt}${seg.b.withdrawn ? ' withdrawn' : ''}${contL}${contR}${state.selected === seg.b.no ? ' selected' : ''}`,
        type: 'button',
        style: place,
        'aria-label': `${state.applied.has(ipo.no) ? '청약 신청함, ' : ''}${seg.b.withdrawn ? '청약 철회, ' : ''}${seg.b.name}, ${status}, 청약 ${md(ipo.sub_start)}~${md(ipo.sub_end)}`,
        onclick: () => select(seg.b.no),
      }, h('span', { class: 'bar-label' }, label)));
    }
    weeks.append(el);
  }
  if (later.from) {
    weeks.append(h('button', { class: 'past later', type: 'button', 'aria-expanded': String(state.laterOpen),
      onclick: () => { state.laterOpen = !state.laterOpen; renderCalendar(); $('weeks').querySelector('.later')?.focus(); } },
      h('span', {}, `${md(later.from)}~${md(later.to)} 청약 `, h('b', {}, `${later.count}건`), later.mine ? ` · 내 종목 ${later.mine}` : '')));
  }
}

function localStore() {
  try { return window.localStorage; } catch (e) { return undefined; }
}

function listRow(ipo, { big, applied, result } = {}) {
  const sub = !ipo.sub_end ? '' : ipo.sub_start ? `청약 ${md(ipo.sub_start)}~${md(ipo.sub_end)}` : `청약 마감 ${md(ipo.sub_end)}`;
  const listed = ipo.first_close != null;
  // Applied rows: the stock name leads, the sell day (listing date) is the second line; the subscription period is left out.
  // A today/tomorrow note (오늘 마감, 내일 상장 ...) comes first; for applied rows a listing note takes the place of the date.
  const today = kstToday();
  const ds = dayStatus(ipo, today);
  const rest = result ? listingLabel(ipo)
    : ipo.withdrawn && big ? '청약 철회 · 상장 취소'
    : big ? `${ds && ds.endsWith('상장') ? '' : `${listingLabel(ipo)} · `}시초가 매도`
    : [sub, (!listed || !sub) && ipo.listing_date && listingLabel(ipo)].filter(Boolean).join(' · ');
  const title = `${applied ? '✓ ' : ''}${ipo.name}`;
  const mine = !listed && !ipo.withdrawn ? myBrokerMatches(ipo, state.myBrokers).join(', ') : '';
  const badge = badgeInfo(ipo, today);
  const closed = ipo.sub_end && ipo.sub_end < today;
  const deposit = listed || closed || ipo.withdrawn ? null : minimumDeposit(ipo);
  const meta = [rest, badge.schedule, deposit && `최소 증거금 ${deposit}`].filter(Boolean).join(' · ');
  return h('button', { class: 'row', type: 'button', onclick: () => select(ipo.no) },
    h('span', {}, h('span', { class: `name${big ? ' big' : ''}` }, title),
      h('span', { class: 'meta' }, ds && h('span', { class: ds === '오늘 마감' ? 'deadline' : 'today' }, ds), ds && meta && ' · ', segs(meta, mine, '수요예측 중'))),
    badge.text && h('span', { class: `badge ${badge.tone}` }, badge.text));
}

function filterControls() {
  const chip = (key, text) => h('button', {
    class: 'filter-chip', id: `filter-${key}`, type: 'button', 'aria-pressed': String(state.filters[key]),
    onclick: () => {
      state.filters = { ...state.filters, [key]: !state.filters[key] };
      saveListFilters(localStore(), state.filters);
      renderList();
      $(`filter-${key}`).focus();
    },
  }, h('span', { class: 'filter-check', 'aria-hidden': 'true' }), text);
  return h('div', { class: 'list-filters' }, state.myBrokers.size > 0 && chip('mine', '내 증권사만'), chip('noSpac', '스팩 숨기기'));
}

function renderList() {
  const list = $('list');
  if (state.load !== 'ready') {
    const failed = state.load === 'failed';
    $('list-status').textContent = failed ? '데이터를 불러오지 못했어요. 잠시 뒤 다시 열어주세요.' : '불러오는 중이에요';
    list.replaceChildren(...(failed ? [h('button', { class: 'btn-medium retry', type: 'button', onclick: () => { list.focus(); loadIpos(); } }, '다시 불러오기')] : []));
    return;
  }
  $('list-status').textContent = '';
  const today = kstToday();
  const groups = groupForList(state.ipos, today, state.applied);
  const g = filterListGroups(groups, state.filters, state.myBrokers);
  const parts = [];
  // The applied group is the first of the list (just below the calendar), whatever month is shown.
  if (g.applied.length) {
    parts.push(h('section', { class: 'group' }, h('h3', {}, `신청한 청약 · ${g.applied.length}개`), g.applied.map(i => listRow(i, { big: true }))));
  }
  const weeks = upcomingByWeek(g.upcoming, today);
  const defaultOpen = defaultUpcomingWeek(weeks);
  parts.push(h('div', { class: 'upcoming-head' }, h('h2', { class: 'upcoming-title' }, `오늘부터 ${UPCOMING_DAYS}일`), filterControls()),
    ...weeks.map(group => upcomingGroup(group, group.key === defaultOpen)));
  if (!weeks.length) {
    parts.push(h('p', { class: 'msg' }, groups.upcoming.length ? '필터에 맞는 종목이 없어요.' : '30일 안에 청약이 없어요.'));
  }
  list.replaceChildren(...parts);
}

const WEEK_LABELS = { this: '이번 주', next: '다음 주', later: '그 이후' };

function listGroupFold(title, rows, open, onToggle) {
  let shownOpen = open;
  const fold = h('details', { class: 'drop list-group-fold', open }, h('summary', {}, h('span', {}, title)), rows);
  fold.addEventListener('toggle', () => {
    // An initially open details also fires toggle. Remember changes made after rendering only.
    if (fold.open === shownOpen) return;
    shownOpen = fold.open;
    onToggle(shownOpen);
  });
  return fold;
}

function upcomingGroup({ key, rows }, defaultOpen) {
  return listGroupFold(`${WEEK_LABELS[key]} · ${rows.length}개`, rows.map(i => listRow(i)), state.weekOpen[key] ?? defaultOpen,
    open => { state.weekOpen[key] = open; });
}

function renderPast() {
  const sections = pastSections(state.ipos, kstToday());
  const labels = { waiting: '상장 대기', results: '상장 결과', withdrawn: '철회' };
  const pastRows = (rows, result = false) => rows.map(i => listRow(i, { applied: state.applied.has(i.no), result }));
  const groups = sections.map(section => {
    const title = `${labels[section.key]} · ${section.count}개`;
    if (section.key === 'withdrawn') {
      return listGroupFold(title, pastRows(section.rows), state.withdrawnOpen, open => { state.withdrawnOpen = open; });
    }
    const items = section.key === 'results' ? section.months.map(({ month, rows }) => {
      const date = month ? `${month.slice(0, 4)}년 ${Number(month.slice(5))}월` : '상장일 미정';
      return h('section', { class: 'group' }, h('h3', { class: 'result-month' }, `${date} · ${rows.length}개`), pastRows(rows, true));
    }) : pastRows(section.rows);
    const note = section.key === 'results' && h('p', { class: 'signal-note result-note' }, '%는 공모가와 비교한 첫날 마지막 가격');
    return h('section', { class: 'group' }, h('h2', {}, title), note, items);
  });
  $('closed-list').replaceChildren(...(groups.length ? groups : [h('p', { class: 'msg' }, '지난 청약이 없어요.')]));
}

// A short message that fades in at the bottom and goes away by itself (extension: TDS lists a Toast but gives no spec here).
let toastTimer = 0;
function showToast(text) {
  let el = document.getElementById('toast');
  if (!el) {
    el = h('div', { id: 'toast', class: 'toast', role: 'status', 'aria-live': 'polite' });
    document.body.append(el);
  }
  el.textContent = text;
  void el.offsetWidth;
  el.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove('show'), 3000);
}

// Alarm preferences stay on this device.
const notifier = () => (isNativeApp(window) ? window.Capacitor?.Plugins?.LocalNotifications : undefined);
const alarmBridge = () => window.Capacitor?.Plugins?.AlarmSync;
let legacyAlarmCleanup;
let alarmPermissionUpdated = false;

async function syncNativeAlarms(bridge) {
  if (!state.canApply) return;
  try {
    await bridge.setState({ applied: [...state.applied], myBrokers: [...state.myBrokers] });
    legacyAlarmCleanup ??= cancelLegacyAlarms().catch(e => {
      legacyAlarmCleanup = undefined;
      console.error(e);
    });
    await legacyAlarmCleanup;
  } catch (e) { console.error(e); }
}

async function cancelLegacyAlarms() {
  const LN = notifier();
  const storage = localStore();
  const key = 'ipo-native-alarms-migrated';
  if (!LN || storage.getItem(key)) return;
  const pending = (await LN.getPending()).notifications || [];
  if (pending.length) await LN.cancel({ notifications: pending.map(({ id }) => ({ id })) });
  storage.setItem(key, '1');
}

async function ensureAlarmPermission() {
  const LN = notifier();
  if (!LN) return true;
  try {
    let perm = await LN.checkPermissions();
    if (perm.display !== 'granted' && perm.display !== 'denied') perm = await LN.requestPermissions();
    state.alarmOff = perm.display !== 'granted';
    alarmPermissionUpdated = true;
  } catch (e) { console.error(e); }
  return !state.alarmOff;
}

// Schedule exactly the alarms listingAlarms() wants and cancel any other one this app had scheduled.
async function syncListingAlarms() {
  const LN = notifier();
  if (!LN) return;
  try {
    const wanted = listingAlarms(state.ipos, state.applied, new Date().toISOString());
    const pending = (await LN.getPending()).notifications || [];
    const stale = pending.filter(n => !wanted.some(w => w.id === n.id));
    if (stale.length) await LN.cancel({ notifications: stale.map(n => ({ id: n.id })) });
    if (!wanted.length) return;
    const perm = await LN.checkPermissions();
    state.alarmOff = perm.display !== 'granted';
    if (state.alarmOff) return;
    // allowWhileIdle, not an exact alarm (isExactNotification defaults to true in the plugin, which would open the system
    // "alarms & reminders" settings): it may arrive a few minutes late, but needs no special permission.
    await LN.schedule({ notifications: wanted.map(w => ({ id: w.id, title: w.title, body: w.body, extra: { no: w.no }, isExactNotification: false, schedule: { at: new Date(w.at), allowWhileIdle: true } })) });
  } catch (e) { console.error(e); }
}

function alarmNodes(ipo) {
  if (!notifier() || !state.applied.has(ipo.no) || !ipo.listing_date || ipo.first_close != null) return [];
  return state.alarmOff ? [h('p', { class: 'p' }, '알림이 꺼져 있어요')] : [];
}

function appliedNodes(ipo, actions) {
  if (!state.canApply || !actions.showApply) return [];
  const on = state.applied.has(ipo.no);
  return [h('button', {
    class: actions.applySecondary ? 'btn-large secondary' : 'btn-large', type: 'button', 'aria-pressed': on ? 'true' : 'false',
    onclick: async () => {
      state.applied = toggleApplied(state.applied, ipo.no);
      saveApplied(localStore(), state.applied);
      renderDetail();
      if (state.applied.has(ipo.no)) await ensureAlarmPermission();  // asked the first time a stock is marked
      const bridge = alarmBridge();
      if (bridge) await syncNativeAlarms(bridge); else await syncListingAlarms();
      renderDetail();
      // Tell what marking did: confirmed alarm, off, not available in a browser, or promised for a stock without a listing date.
      if (state.applied.has(ipo.no)) {
        const hasAlarm = listingAlarms(state.ipos, state.applied, new Date().toISOString()).some(x => x.no === ipo.no);
        const text = markToast({ native: !!notifier(), alarmOff: state.alarmOff, hasAlarm, hasListingDate: !!ipo.listing_date });
        if (text) showToast(text);
      }
    },
  }, on ? '신청 표시 취소' : '청약 신청했어요')];
}

function brokerNodes(ipo) {
  if (ipo.withdrawn || !showBrokerButtons(ipo, kstToday())) return [];
  if (!isAndroid(navigator.userAgent)) {
    return [];
  }
  const links = brokerLinks(ipo.underwriters);
  if (!links.length) return [];
  return [h('div', { class: 'brokers' }, links.map(l => brokerButton(l)))];
}

async function launchBroker(action) {
  const launcher = window.Capacitor?.Plugins?.AppLauncher;
  try {
    const res = await launcher.openUrl({ url: action.url });
    if (res && res.completed) return;
  } catch (e) { /* fall through to the Play Store */ }
  window.location.href = action.fallback;
}

const brokerLabel = link => [h('span', { class: 'nm' }, link.name), h('span', { class: 'sub' }, '앱 열기')];

function brokerButton(link) {
  const action = brokerAction(link, isNativeApp(window));
  if (action.type === 'launch') {
    return h('a', { class: 'broker', href: action.fallback, onclick: ev => { ev.preventDefault(); launchBroker(action); } }, brokerLabel(link));
  }
  return h('a', { class: 'broker', href: action.href }, brokerLabel(link));
}

// A text whose "·" pieces each stay on one line: the line may break only at a dot. Without a dot it is plain text.
function segs(text, mine, demandNow) {
  const parts = splitSegments(text);
  if (mine) parts.push(mine);
  if (parts.length < 2) return text;
  return parts.flatMap((p, i) => {
    const highlight = mine && i === parts.length - 1 ? ' mine' : p === demandNow ? ' demand-now' : '';
    return [i ? ' · ' : '', h('span', { class: `seg${highlight}` }, p)];
  });
}

// A dotted-underline term: pressing it (or its whole row/cell, see the panel click handler) opens the one speech bubble.
function term(text, tip) {
  if (!tip || !GLOSSARY[tip]) return text;
  return h('button', { type: 'button', class: 'term', 'data-tip': tip, 'aria-expanded': 'false', 'aria-controls': 'tip' }, text);
}

function kv(k, v, cls, tip) {
  const t = tip && GLOSSARY[tip] ? tip : null;
  return h('div', { class: `kv${t ? ' has-tip' : ''}` }, h('span', { class: 'k' }, term(k, t)), h('span', { class: `v ${cls || ''}` }, segs(v)));
}

// One speech bubble in the panel, reused for every term: below the pressed row/cell, or above it when the visible screen has no room.
function closeTip() {
  const box = $('detail');
  const tip = box.querySelector('.tip');
  if (tip) tip.classList.remove('open');
  for (const b of box.querySelectorAll('.term[aria-expanded="true"]')) b.setAttribute('aria-expanded', 'false');
}

// Top and bottom of the text lines inside a row/cell (not its padding or table-cell boxes), so the bubble sits close to the words.
function textExtent(holder) {
  const walker = document.createTreeWalker(holder, NodeFilter.SHOW_TEXT);
  let top = Infinity, bottom = -Infinity;
  for (let n = walker.nextNode(); n; n = walker.nextNode()) {
    if (!n.data.trim()) continue;
    const range = document.createRange();
    range.selectNodeContents(n);
    for (const rc of range.getClientRects()) { top = Math.min(top, rc.top); bottom = Math.max(bottom, rc.bottom); }
  }
  if (top === Infinity) { const r = holder.getBoundingClientRect(); return { top: r.top, bottom: r.bottom }; }
  return { top, bottom };
}

function toggleTip(holder) {
  const btn = holder.querySelector('.term');
  const panel = $('detail').querySelector('.panel');
  const tip = panel && panel.querySelector('.tip');
  if (!btn || !tip) return;
  const wasOpen = btn.getAttribute('aria-expanded') === 'true';
  closeTip();
  if (wasOpen) return;
  tip.textContent = GLOSSARY[btn.dataset.tip];
  const p = panel.getBoundingClientRect();
  const { top: textTop, bottom: textBottom } = textExtent(holder);
  const view = $('v-sub').getBoundingClientRect();
  // 4px gap between the tail tip and the text, plus the tail's 7px height. Below when it fits; otherwise above when it fits
  // under the top bar; when neither fits, on the roomier side (least cover of the top bar).
  const need = tip.offsetHeight + 4 + 7;
  const roomBelow = view.bottom - textBottom - 16;
  const bar = $('v-sub').querySelector('.topbar');
  const roomAbove = textTop - (bar ? bar.getBoundingClientRect().bottom : view.top);
  const below = roomBelow >= need || (roomAbove < need && roomBelow >= roomAbove);
  tip.className = `tip ${below ? 'below' : 'above'} reset`;
  tip.style.top = `${below ? textBottom - p.top + 4 + 7 : textTop - p.top - 4 - 7 - tip.offsetHeight}px`;
  const t = btn.getBoundingClientRect();
  const arrow = Math.min(Math.max(t.left + t.width / 2 - p.left - 5, 12), p.width - 22);
  tip.style.setProperty('--arrow', `${arrow}px`);
  // Apply the closed styles immediately so switching terms starts a fresh entrance.
  void tip.offsetHeight;
  tip.classList.remove('reset');
  tip.classList.add('open');
  btn.setAttribute('aria-expanded', 'true');
}

let nameObserver;

function watchStockName(heading) {
  nameObserver?.disconnect();
  nameObserver = null;
  if (!heading) return;
  const title = $('topbar-title');
  if (typeof IntersectionObserver !== 'function') {
    title.classList.add('visible');
    return;
  }
  const topbar = title.parentElement;
  const update = () => title.classList.toggle('visible', heading.getBoundingClientRect().bottom <= topbar.getBoundingClientRect().bottom);
  // The sticky bar covers part of the scroll viewport, so count that area as out of view.
  const observer = new IntersectionObserver(() => { if (nameObserver === observer) update(); },
    { root: $('v-sub'), rootMargin: `-${topbar.offsetHeight}px 0px 0px` });
  nameObserver = observer;
  update();
  observer.observe(heading);
}

function renderDetail() {
  const box = $('detail');
  const ipo = state.ipos.find(i => i.no === state.selected);
  if (!ipo) { watchStockName(null); box.replaceChildren(); return; }

  const listed = ipo.first_close != null;
  const brokers = (ipo.underwriters || []).filter(Boolean);
  const chips = brokers.map((name, index) => {
    if (!state.canApply) return h('span', { class: 'badge' }, name);
    return h('button', {
      type: 'button', class: 'badge broker-chip', 'aria-pressed': String(state.myBrokers.has(normalizeBroker(name))),
      onclick: () => {
        state.myBrokers = toggleMyBroker(state.myBrokers, name);
        saveMyBrokers(localStore(), state.myBrokers);
        const bridge = alarmBridge();
        if (bridge) syncNativeAlarms(bridge);
        renderList();
        renderDetail();
        box.querySelectorAll('.broker-chip')[index].focus({ preventScroll: true });
      },
    }, name);
  });
  if (ipo.is_spac) chips.unshift(h('span', { class: 'badge has-tip' }, term('스팩', 'spac')));
  if (ipo.market) chips.unshift(h('span', { class: 'badge' }, ipo.market));
  const heading = h('h1', { class: 'name' }, ipo.name);
  const nodes = [heading, h('div', { class: 'chips' }, chips)];
  if (state.canApply && state.hintNo === ipo.no && !listed && !ipo.withdrawn && brokers.length) {
    const hint = state.myBrokers.size ? '목록에 파란 글자로 표시돼요' : '계좌 있는 증권사를 눌러 두면 목록에 표시돼요';
    nodes.push(h('p', { class: 'broker-hint' }, hint));
  }
  // conclusion -> action -> numbers -> evidence
  nodes.push(...(listed ? [...listedNodes(ipo), ...factNodes(resultGrid(ipo), 'result')] : verdictNodes(ipo)));
  const brokerRow = brokerNodes(ipo);
  const actions = subscribeActions(ipo, state.applied, kstToday(), brokerRow.length > 0);
  if (actions.opensOn) nodes.push(h('p', { class: 'opens' }, `${md(actions.opensOn)}부터 청약할 수 있어요`));
  if (actions.promoteBrokers) brokerRow[0].classList.add('primary');
  nodes.push(...brokerRow, ...appliedNodes(ipo, actions), ...alarmNodes(ipo));
  if (!listed) nodes.push(...factNodes(factGrid(ipo, kstToday()), 'subscribe'));
  // The rest of the offering information is folded (closed by default); rows without a value are not shown.
  const offerRows = offerInfoRows(ipo);
  if (offerRows.length) nodes.push(h('details', { class: 'drop' }, h('summary', {}, h('span', {}, '공모 정보')), offerRows.map(r => kv(r.k, r.v, '', r.tip))));

  if (!ipo.is_spac && !ipo.withdrawn && ipo.inst_competition != null) {
    nodes.push(...signalNodes(ipo));
    nodes.push(...patternNodes(ipo));
    if (!listed) nodes.push(...modelNodes(ipo));
  }
  if (ipo.url) nodes.push(h('a', { class: 'btn-medium', href: ipo.url, target: '_blank', rel: 'noopener' }, '원문 보기'));
  nodes.push(h('p', { class: 'tip', id: 'tip', role: 'status' }));
  box.replaceChildren(h('div', { class: 'panel', onclick: ev => {
    const holder = ev.target.closest('.has-tip');
    if (holder) toggleTip(holder); else closeTip();
  } }, nodes));
  watchStockName(heading);
}

// The bar only repeats the number and the warning line written next to it, so it is hidden from screen readers.
function gaugeNode({ p, t, label }) {
  return h('div', { class: 'gauge' },
    h('p', { class: 'gauge-value' }, h('b', {}, `${p}%`), h('span', {}, label)),
    h('div', { class: 'gauge-track', 'aria-hidden': 'true' },
      h('span', { class: 'gauge-fill', style: `width:${p}%` }), h('span', { class: 'gauge-mark', style: `left:${t}%` })),
    h('p', { class: 'gauge-rule', style: `margin-left:${t}%` }, `${t}%부터 경고`));
}

// The verdict box. The note about a price prediction that disagrees with the warning is not here: it sits under the
// price estimate it talks about (see referenceNodes).
function verdictNodes(ipo) {
  const v = verdictHeader(ipo);
  if (!v) return [];
  const title = v.kind === 'warn' ? h('h2', { class: 'has-tip' }, term(v.title, 'warning')) : h('h2', {}, v.title);
  const box = h('div', { class: `verdict ${v.kind}` }, title,
    v.trust && h('p', { class: 'trust' }, v.trust),
    v.gauge && gaugeNode(v.gauge),
    v.shift && [h('p', { class: 'shift' }, v.shift.change), h('p', { class: 'shift-note' }, v.shift.note)]);
  // no warning, but the signals and the price prediction disagree
  return [box, v.conflict && h('p', { class: 'p' }, '가격 예측은 오를 것으로 보지만, 위험 신호가 많아요.')].filter(Boolean);
}

function listedNodes(ipo) {
  const v = listedVerdict(ipo, state.ledger);
  return v ? [h('div', { class: `verdict ${v.kind}` }, h('p', { class: 'shift-note' }, v.when), h('h2', {}, v.title), h('p', { class: 'trust' }, v.actual))] : [];
}

// A range like 18,000~25,000원 has no spaces: let it break after the "~" (never inside a number) when the cell is too narrow.
function breakAtTilde(text) {
  const parts = String(text).split('~');
  return parts.flatMap((p, i) => (i < parts.length - 1 ? [`${p}~`, h('wbr')] : [p]));
}

// A 2-column grid of big numbers (no cards): name, value, small note.
function factNodes(cells, kind) {
  return [h('section', { class: `facts ${kind}` }, cells.map(c => {
    const tip = c.tip && GLOSSARY[c.tip] ? c.tip : null;
    const status = c.today && c.s === '오늘 마감' ? ' deadline' : c.today || c.s === '청약 중' ? ' today' : '';
    return h('div', { class: `fact${tip ? ' has-tip' : ''}` },
    h('p', { class: 'k' }, term(c.k, tip)),
    h('p', { class: `v${c.unknown ? ' unknown' : ''}${c.v.endsWith('원') ? ' numeric' : ''}` }, breakAtTilde(c.v)),
    c.s && h('p', { class: `s${status}${kind === 'result' ? ' numeric' : ''}` }, c.s),
    c.extra && h('p', { class: 's' }, c.extra)); }))];
}

// The risk signals as a 3-column table: signal | this stock | the rule that makes it a risk.
function signalNodes(ipo) {
  const rows = signalRows(ipo);
  if (!rows.length) return [];
  const table = h('table', { class: 'sig' },
    h('thead', {}, h('tr', {}, h('th', {}, '신호'), h('th', {}, '이 종목'), h('th', {}, '위험 기준'))),
    h('tbody', {}, rows.map(r => h('tr', { class: GLOSSARY[r.key] ? 'has-tip' : null }, h('td', {}, term(r.label, r.key)),
      h('td', { class: `${r.tone === 'risk' ? 'hit' : r.tone === 'unknown' ? 'unk' : ''}${/[원%]$/.test(r.text) ? ' numeric' : ''}` }, r.text),
      h('td', { class: 'rule' }, r.rule)))));
  const note = signalTableNote(rows);
  const mood = moodReference(ipo);   // the market mood: a reference under the table, not one of the counted signals
  return [h('section', { class: 'sec' }, h('h2', {}, '위험 신호 ', h('span', { class: signalCountTone(ipo) }, signalCountText(ipo))), table,
    note && h('p', { class: 'signal-note' }, note),
    mood && h('p', { class: 'p mood-ref has-tip' }, term(mood.text, 'mood')))];
}

function patternNodes(ipo) {
  const summary = patternSummary(ipo.patterns || []);
  if (!summary) return [];
  const rows = summary.rows.map(p => kv(p.label, p.text, p.kind === 'risk' ? 'flag' : ''));
  const help = h('p', { class: 'p pattern-help' }, h('span', { class: 'has-tip' }, term('과거 패턴', 'patterns')));
  return [h('details', { class: 'drop' }, h('summary', {}, h('span', {}, summary.title)), help, rows)];
}

function probabilityNodes(ipo) {
  const p = ipo.prediction;
  if (!p || (!p.knn && !p.open && !p.close && !p.prob && !p.open_down)) {
    const why = p && p.accuracy
      ? '과거 기록으로 검증했을 때 기준보다 정확하지 않아서 보여주지 않아요.'
      : '비교할 과거 기록이 아직 부족해요.';
    return [h('p', { class: 'p' }, `예측을 만들지 못했어요. ${why}`)];
  }
  const nodes = [];
  // The number in the verdict box is not repeated here.
  const shown = verdictHeader(ipo)?.gauge ? (p.open_down ? 'open_down' : 'prob') : null;
  if (p.prob && shown !== 'prob') {
    nodes.push(h('h2', { class: 'model-heading' }, '청약 전 판단: 첫날 공모가보다 낮게 마칠 확률'));
    nodes.push(kv('첫날 종가 기준', `${(p.prob.p_down * 100).toFixed(0)}%`, p.prob.warn ? 'flag' : ''));
  }
  if (p.open_down && shown !== 'open_down') {
    nodes.push(h('h2', { class: 'model-heading' }, '청약 마감 후 참고: 시초가가 공모가 아래일 확률'));
    nodes.push(kv('일반청약 경쟁률 반영', `${(p.open_down.p_down * 100).toFixed(0)}%`, p.open_down.warn ? 'flag' : ''));
  }
  return nodes;
}

function averageErrorTerm(mae) {
  return Number.isFinite(mae) ? [' (', h('span', { class: 'has-tip' }, term('평균 오차', 'average_error')), ` ±${(mae * 100).toFixed(0)}%p)`] : [];
}

function referenceNodes(ipo) {
  const p = ipo.prediction;
  if (!p || (!p.open && !p.close && !p.knn)) return [];
  const inner = [];
  // The warning said one thing and the price estimate another: say so under the estimate the warning was weighed against
  // (the same one verdictHeader picks: the open-price estimate, else the first-day close).
  const conflict = (verdictHeader(ipo) || {}).predictionConflict;
  const conflictKey = p.open ? 'open' : 'close';
  for (const [key, label] of [['open', '시초가 예상'], ['close', '첫날 종가 예상']]) {
    const e = p[key];
    if (!e) continue;
    const title = key === 'open' ? h('span', { class: 'has-tip' }, term(label, 'open_price')) : label;
    const name = h('span', {}, title, e.uses_retail ? ' · 일반청약 반영' : '', ...averageErrorTerm(e.mae));
    inner.push(kv(name, `${won(e.price)} (${pct(e.return)})`, e.return < 0 ? 'flag' : ''));
    if (conflict && key === conflictKey) inner.push(h('p', { class: 'model-note' }, conflict));
    if (e.price_low != null) inner.push(kv(predictionRangeLabel(e.range_coverage), `${won(e.price_low)} ~ ${won(e.price_high)}`));
  }
  if (p.knn) {
    const k = p.knn;
    const basis = similarBasis(p, k.n);
    const { first, more } = splitSimilarStocks(k.items || []);
    const stockRow = it => kv(it.name, pct(it.return));
    // Folded: the count in the summary is the answer most people need; the criteria and the stocks open below it.
    inner.push(h('details', { class: 'drop similar' },
      h('summary', {}, h('span', {}, `비슷했던 과거 공모주 ${k.n}개 중 ${k.down_count}개가 첫날 공모가 아래로 마감했어요`)),
      basis && h('p', { class: 'p' }, basis.basis),
      basis && h('p', { class: 'model-note' }, basis.note),
      kv('비슷한 종목의 가운데 절반 범위', `${won(k.price_low)} ~ ${won(k.price_high)}`),
      kv('가운데 값', pct(k.median)),
      first.map(stockRow),
      more.length ? h('details', { class: 'drop' }, h('summary', {}, h('span', {}, `나머지 ${more.length}개 보기`)), more.map(stockRow)) : null));
  }
  const e = p.open || p.close;
  const title = e ? '참고: 가격 예측' : '참고: 비슷했던 과거 공모주';
  return [h('h2', { class: 'model-heading' }, title), ...inner];
}

// Both model sections in one folded block.
function modelNodes(ipo) {
  const inner = [...probabilityNodes(ipo), ...referenceNodes(ipo)];
  return inner.length ? [h('details', { class: 'drop' }, h('summary', {}, h('span', {}, '모델 · 가격 예측 참고')), inner)] : [];
}

function renderRecord() {
  const ledger = state.ledger;
  const r = recordRows(ledger);
  const nodes = [];
  if (!r) nodes.push(h('p', { class: 'p' }, '아직 기록이 없어요.'));
  else if (r.waiting) nodes.push(h('p', { class: 'p' }, `아직 결과가 나온 종목이 없어요 · 결과를 기다리는 종목 ${r.waiting}개`));
  else if (!r.models.length) nodes.push(h('p', { class: 'p' }, '아직 저장해 둔 판단이 없어요.'));
  else {
    if (ledger.since) nodes.push(h('p', { class: 'record-since' }, `${md(ledger.since)}부터 상장 전에 저장해 둔 판단이 실제로 맞았는지 세어요.`));
    for (const { title, rule, rows, items } of r.models) {
      nodes.push(h('h2', { class: 'record-model' }, title), h('p', { class: 'record-rule' }, rule));
      for (const [label, value] of rows) nodes.push(kv(label, value));
      for (const item of items || []) nodes.push(recordRow(item));
    }
    if (r.early) nodes.push(h('p', { class: 'p record-early' }, '아직 사례가 적어서 잘 맞는지 판단하기 일러요.'));
  }
  $('record').replaceChildren(h('div', { class: 'panel' }, nodes), ...pushPanelNodes());
}

// One counted stock under its model: the judgment saved before listing and the result.
function recordRow({ no, name, text, badge, tone }) {
  return h('button', { class: 'row', type: 'button', onclick: () => select(no) },
    h('span', {}, h('span', { class: 'name' }, name), h('span', { class: 'meta' }, text)),
    badge && h('span', { class: `badge ${tone}` }, badge));
}

// App push (FCM): only in the Android app whose build has the plugin; an older APK and any browser do nothing here.
const pusher = () => (isNativeApp(window) ? window.Capacitor?.Plugins?.PushNotifications : undefined);

function pushPanelNodes() {
  const view = pusher() ? pushPanelState(state.push.perm) : null;
  if (!view) return [];
  return [h('div', { class: 'panel' }, h('h2', { class: 'model-heading' }, '앱 알림'), h('p', { class: 'p' }, view.text))];
}

async function initPush() {
  const PN = pusher();
  if (!PN) return;
  try {
    PN.addListener('registrationError', e => console.error(e));
    PN.addListener('pushNotificationActionPerformed', ev => {
      const no = pushTargetNo(ev && ev.notification && ev.notification.data && ev.notification.data.url);
      if (no) select(no);
    });
    // Android does not show a push that arrives while the app is open: say it with the toast.
    PN.addListener('pushNotificationReceived', n => { if (n && (n.title || n.body)) showToast(n.title || n.body); });
    await PN.createChannel({ id: 'ipo-alerts', name: '공모주 알림', importance: 4 });
    let perm = await PN.checkPermissions();
    if (perm.receive !== 'granted' && perm.receive !== 'denied') perm = await PN.requestPermissions();
    state.push.perm = perm.receive;
    if (perm.receive === 'granted') await PN.register();
  } catch (e) { console.error(e); }
  renderRecord();
}

// The rows under the title: today, the next subscriptions, my next listing day (see todayStrip). Hidden when there is nothing.
function renderStrip() {
  const rows = todayStrip(state.ipos, state.applied, kstToday());
  const box = $('today-strip');
  box.hidden = !rows.length;
  box.replaceChildren(...rows.map(r => {
    const value = h('span', { class: `v${r.muted ? ' muted' : ''}` }, r.v,
      (r.sub || r.more) && h('small', {}, [r.sub && h('span', { class: r.risk ? 'risk' : r.sub.endsWith('마감') ? 'deadline' : 'now' }, r.sub), r.sub && r.more && ' · ', r.more]));
    const inner = [h('span', { class: 'k' }, r.k), value];
    return r.no == null ? h('div', { class: 'trow' }, inner)
      : h('button', { class: 'trow', type: 'button', onclick: () => select(r.no) }, inner);
  }));
}

function render() {
  renderStrip();
  renderCalendar();
  renderList();
}

// Detail slides over the current tab, which stays mounted at its scroll position.
const reduceMotion = () => window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
let subToken = 0;

function openSub(animate) {
  const sub = $('v-sub');
  subToken++;
  sub.classList.remove('sub-in', 'sub-out');
  $('v-main').classList.remove('list-away', 'list-back');
  sub.hidden = false;
  sub.scrollTop = 0;
  $('v-main').inert = true;
  if (animate && !reduceMotion()) {
    void sub.offsetWidth;  // restart the animation when the layer was already animating
    sub.classList.add('sub-in');
    $('v-main').classList.add('list-away');  // parallax while the layer comes in
  }
}

function closeSub() {
  const sub = $('v-sub');
  if (sub.hidden) return;
  const token = ++subToken;
  $('v-main').inert = false;
  if (reduceMotion()) { sub.hidden = true; return; }
  sub.classList.remove('sub-in');
  sub.classList.add('sub-out');
  $('v-main').classList.remove('list-away');
  void sub.offsetWidth;
  $('v-main').classList.add('list-back');
  setTimeout(() => {
    if (token !== subToken) return;  // opened again meanwhile
    sub.hidden = true;
    sub.classList.remove('sub-out');
    $('v-main').classList.remove('list-back');
  }, 290);
}

function route() {
  if (pendingDetail) {
    if (location.hash !== pendingDetail.origin) return;
    history.pushState({ app: true, tab: pendingDetail.tab }, '', pendingDetail.hash);
    pendingDetail = null;
  }
  const hash = location.hash;
  const address = parseRouteHash(hash);
  const ready = state.load === 'ready';
  const r = ready ? parseRoute(hash, state.ipos) : address;
  if (r.view !== address.view) {
    if (invalidDetail !== hash) {
      invalidDetail = hash;
      history.back();
    }
    return;
  }
  invalidDetail = null;
  if (!history.state?.app) {
    if (r.view === 'detail' && lastEntry.view === 'detail') {
      // Android added a fragment entry above a detail. Go to its tab and push once to discard both detail entries.
      const { tab } = lastEntry;
      pendingDetail = { hash, tab, origin: tab === 'list' ? '' : `#${tab}` };
      history.go(-2);
      return;
    }
    history.replaceState(r.view === 'detail' ? { app: true, tab: lastEntry.tab } : { app: true }, '');
  }
  const detail = r.view === 'detail';
  lastEntry = { view: r.view, tab: detail ? history.state.tab ?? 'list' : r.view };
  if (!ready) return;
  if (state.view === r.view && state.selected === r.no) return;  // Back can fire both popstate and hashchange
  const wasDetail = state.view === 'detail';
  const changedTab = !detail && state.tab !== r.view;
  state.tab = lastEntry.tab;
  state.view = r.view;
  state.selected = r.no;
  state.hintNo = detail && !state.myBrokers.size ? r.no : null;
  for (const [tab, id] of Object.entries(TAB_VIEWS)) $(id).hidden = tab !== state.tab;
  const nav = $('bottom-nav');
  nav.hidden = detail;
  for (const link of nav.querySelectorAll('a')) {
    if (link.dataset.view === state.tab) link.setAttribute('aria-current', 'page');
    else link.removeAttribute('aria-current');
  }
  if (state.routed && changedTab) window.scrollTo(0, 0);
  if (state.tab === 'list') render();
  else if (state.tab === 'past') renderPast();
  else renderRecord();
  if (detail) {
    $('topbar-title').textContent = state.ipos.find(i => i.no === r.no).name;
    openSub(state.routed && !wasDetail);
    renderDetail();
  } else {
    watchStockName(null);
    closeSub();
    if (focusTab === r.view) $(TAB_VIEWS[r.view]).querySelector('.title').focus({ preventScroll: true });
  }
  focusTab = null;
  state.routed = true;
}

function shift(delta) {
  let m = state.month + delta, y = state.year;
  if (m < 1) { m = 12; y--; } else if (m > 12) { m = 1; y++; }
  state.year = y; state.month = m;
  renderCalendar();
}

function setCalendarMonth(today) {
  state.year = Number(today.slice(0, 4));
  state.month = Number(today.slice(5, 7));
}

// A kept-alive app (or a tab left in the background) would keep showing old data: reload when it comes back after 30+ minutes.
function reloadWhenStale() {
  if (document.visibilityState === 'visible' && needsRefresh(loadedAt, Date.now())) location.reload();
}
document.addEventListener('visibilitychange', reloadWhenStale);
window.addEventListener('pageshow', reloadWhenStale);

function init() {
  seedHistory();
  window.addEventListener('hashchange', route);
  window.addEventListener('popstate', route);
  $('prev').addEventListener('click', () => shift(-1));
  $('next').addEventListener('click', () => shift(1));
  $('current-month').addEventListener('click', () => {
    const today = kstToday();
    setCalendarMonth(today);
    renderCalendar(today);
  });
  const LN = notifier();
  if (LN) LN.addListener('localNotificationActionPerformed', ev => {
    const no = ev.notification && ev.notification.extra && ev.notification.extra.no;
    if (no) select(no);
  });
  state.canApply = appliedAvailable(localStore());
  state.applied = state.canApply ? readApplied(localStore()) : new Set();
  state.myBrokers = state.canApply ? readMyBrokers(localStore()) : new Set();
  state.filters = readListFilters(localStore());
  const bridge = alarmBridge();
  if (bridge) {
    syncNativeAlarms(bridge);
    LN?.checkPermissions().then(perm => {
      if (alarmPermissionUpdated) return;
      state.alarmOff = perm.display !== 'granted';
      if (state.selected != null) renderDetail();
    }).catch(console.error);
  }
  $('back').addEventListener('click', goBack);
  // The bubble closes on a press outside the terms, Esc, and scrolling of the detail layer (it is #v-sub that scrolls, not the window).
  document.addEventListener('click', ev => { if (!ev.target.closest('#detail .panel')) closeTip(); });
  document.addEventListener('keydown', ev => {
    if (ev.key === 'Escape') closeTip();
    const delta = monthShiftFromKey(ev, state.view);
    if (!delta) return;
    ev.preventDefault();
    shift(delta);
  });
  $('v-sub').addEventListener('scroll', closeTip, { passive: true });
  window.addEventListener('hashchange', closeTip);
  window.addEventListener('resize', () => {
    closeTip();
    if (state.view === 'detail') watchStockName($('detail').querySelector('h1'));
  });
  for (const link of $('bottom-nav').querySelectorAll('a')) {
    link.addEventListener('click', ev => {
      if (ev.button || ev.altKey || ev.ctrlKey || ev.metaKey || ev.shiftKey) return;
      ev.preventDefault();
      selectTab(link.dataset.view, link.getAttribute('href'), ev.detail === 0);
    });
  }
  setCalendarMonth(kstToday());
  loadIpos();
}

async function loadIpos() {
  if (state.load === 'loading' || state.load === 'ready') return;
  state.load = 'loading';
  renderList();
  try {
    const res = await fetch('ipos.json', { cache: 'no-cache' });
    if (!res.ok) throw new Error(res.status);
    const data = await res.json();
    if (!Array.isArray(data?.ipos)) throw new Error('Invalid IPO data');
    state.ipos = data.ipos;
    state.ledger = data.ledger || null;
    const t = new Date(data.updated_at);
    $('updated').textContent = Number.isNaN(t.getTime()) ? '' : `마지막 갱신 ${t.toLocaleString('ko-KR', { timeZone: 'Asia/Seoul', month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' })}`;
    const hrs = staleHours(data.updated_at, Date.now());
    if (hrs != null && hrs >= 14) {
      for (const banner of document.querySelectorAll('.stale')) banner.textContent = `데이터가 ${hrs}시간 전 기준이에요. 최신이 아닐 수 있어요.`;
    }
  } catch (e) {
    state.load = 'failed';
    renderList();
    return;
  }
  state.load = 'ready';
  route();
  if (!alarmBridge()) syncListingAlarms();
  initPush();
}

init();
