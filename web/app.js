import { monthGrid, barsForMonth, badgeInfo, staleHours, needsRefresh, recordRows, parseRoute, groupForList, listingLabel, readApplied, saveApplied, appliedAvailable, toggleApplied, listingAlarms, barLabel, markToast, dayStatus, listingMarks, barTone, offerInfoRows, layoutWeek, splitSegments, signalRows, verdictHeader, patternSummary, GLOSSARY, factGrid, resultGrid, todayStrip, pastWeeks, countBarsIn, showApplyButton, pushPanelState, pushTargetNo, countMarksIn } from './calendar.js';
import { dayAriaLabel, filterListGroups, readListFilters, saveListFilters, minimumDeposit, predictionRangeLabel, splitSimilarStocks, monthShiftFromKey } from './calendar.js';
import { brokerLinks, showBrokerButtons, isAndroid, brokerAction, isNativeApp, normalizeBroker, readMyBrokers, saveMyBrokers, toggleMyBroker, myBrokerMatches } from './brokers.js';

const $ = id => document.getElementById(id);
const loadedAt = Date.now();
const state = { ipos: [], accuracyNote: null, year: 0, month: 0, selected: null, ledger: null, routed: false, applied: new Set(), myBrokers: new Set(), hintNo: null, canApply: false, alarmOff: false, doneOpen: false, pastOpen: false, pastKey: '', push: { perm: null }, load: 'idle', filters: null };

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

function kstToday() {
  const parts = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Seoul' }).format(new Date());
  return parts; // YYYY-MM-DD
}

// Screens are chosen by the URL hash (#<no> detail, #record, none = list). Moves made inside the app push a history
// entry marked {app: true}, so "← 달력" and the phone's back key return to the list exactly as it was left.
function go(hash) {
  history.pushState({ app: true }, '', hash ? `#${hash}` : location.pathname + location.search);
  route();
}

function select(no) { go(String(no)); }

function goBack() {
  if (history.state && history.state.app) { history.back(); return; }
  history.replaceState(null, '', location.pathname + location.search);  // opened by a link: no list entry before it
  route();
}

function renderCalendar() {
  const { year, month } = state;
  $('month').textContent = `${year}년 ${month}월`;
  const bars = barsForMonth(state.ipos, year, month);
  const marks = listingMarks(state.ipos, state.applied, year, month);  // listing days of the stocks I applied for
  const today = kstToday();
  const weeks = $('weeks');
  weeks.replaceChildren();
  const grid = monthGrid(year, month);
  // The weeks of the shown month that are already over fold into one line (only in the month that contains today).
  if (state.pastKey !== `${year}-${month}`) { state.pastKey = `${year}-${month}`; state.pastOpen = false; }
  const past = pastWeeks(grid, today, year, month);
  if (past.count) {
    const n = countBarsIn(bars, past.from, past.to);
    const mine = countMarksIn(marks, past.from, past.to);   // my listing days hidden in the folded weeks
    const fold = h('button', { class: 'past', type: 'button', 'aria-expanded': String(state.pastOpen),
      onclick: () => { state.pastOpen = !state.pastOpen; renderCalendar(); $('weeks').querySelector('.past')?.focus(); } },
      h('span', {}, `${md(past.from)}~${md(past.to)} 지난 청약 `, h('b', {}, `${n}건`), mine ? ` · 내 종목 ${mine}` : ''));
    weeks.append(fold);
  }
  for (const [wi, week] of grid.entries()) {
    if (wi < past.count && !state.pastOpen) continue;
    const real = week.filter(Boolean);
    const lo = real[0], hi = real[real.length - 1];
    const barSegs = bars
      .map(b => ({ b, s: b.start < lo ? lo : b.start, e: b.end > hi ? hi : b.end }))
      .filter(x => x.s <= x.e)
      .map(x => ({ ...x, c0: week.indexOf(x.s), c1: week.indexOf(x.e) }));
    // A listing mark is "dot + name": it starts in its own listing-day cell and runs right over the free cells (layoutWeek), placed after the bars.
    const markSegs = marks.filter(m => week.includes(m.date)).map(m => ({ mark: m, c0: week.indexOf(m.date) }));
    const { items } = layoutWeek(barSegs, markSegs);
    const el = h('div', { class: 'week' },
      week.map(d => d
        ? h('div', { class: `day${d === today ? ' today' : ''}`, role: 'img', 'aria-label': dayAriaLabel(d) }, Number(d.slice(8)))
        : h('div', { class: 'day empty', 'aria-hidden': 'true' })));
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
      // A bar that crosses a week edge is cut square on that side and runs to the cell edge: it reads as "continues".
      const contL = seg.s > seg.b.start ? ' cont-l' : '';
      const contR = seg.e < seg.b.end ? ' cont-r' : '';
      el.append(h('button', {
        class: `bar ${bt}${seg.b.withdrawn ? ' withdrawn' : ''}${contL}${contR}${state.selected === seg.b.no ? ' selected' : ''}`,
        type: 'button',
        style: place,
        'aria-label': `${state.applied.has(ipo.no) ? '청약 신청함, ' : ''}${seg.b.withdrawn ? '청약 철회, ' : ''}${seg.b.name}, ${badgeInfo(ipo, today).text}, 청약 ${md(ipo.sub_start)}~${md(ipo.sub_end)}`,
        onclick: () => select(seg.b.no),
      }, h('span', { class: 'bar-label' }, label)));
    }
    weeks.append(el);
  }
}

function localStore() {
  try { return window.localStorage; } catch (e) { return undefined; }
}

function listRow(ipo, { big, applied } = {}) {
  const sub = `청약 ${md(ipo.sub_start)}~${md(ipo.sub_end)}`;
  const listed = ipo.first_close != null;
  // Applied rows: the stock name leads, the sell day (listing date) is the second line; the subscription period is left out.
  // A today/tomorrow note (오늘 마감, 내일 상장 ...) comes first; for applied rows a listing note takes the place of the date.
  const today = kstToday();
  const ds = dayStatus(ipo, today);
  const rest = ipo.withdrawn && big ? '청약 철회 · 상장 취소'
    : big ? `${ds && ds.endsWith('상장') ? '' : `${listingLabel(ipo)} · `}시초가 매도`
    : (listed || !ipo.listing_date ? sub : `${sub} · ${listingLabel(ipo)}`);
  const title = `${applied ? '✓ ' : ''}${ipo.name}`;
  const mine = !listed && !ipo.withdrawn ? myBrokerMatches(ipo, state.myBrokers).join(', ') : '';
  const badge = badgeInfo(ipo, today);
  const deposit = listed ? null : minimumDeposit(ipo);
  const meta = deposit ? `${rest} · 최소 증거금 ${deposit}` : rest;
  return h('button', { class: 'row', type: 'button', onclick: () => select(ipo.no) },
    h('span', {}, h('span', { class: `name${big ? ' big' : ''}` }, title),
      h('span', { class: 'meta' }, ds && h('span', { class: ds === '오늘 마감' ? 'deadline' : 'today' }, ds), ds && ' · ', segs(meta, mine))),
    h('span', { class: `badge ${badge.tone}` }, badge.text));
}

function filterControls(hidden) {
  const update = (filters, focusId) => {
    state.filters = filters;
    saveListFilters(localStore(), filters);
    renderList();
    $(focusId).focus();
  };
  const chip = (key, text) => h('button', {
    class: 'filter-chip', id: `filter-${key}`, type: 'button', 'aria-pressed': String(state.filters[key]),
    onclick: () => update({ ...state.filters, [key]: !state.filters[key] }, `filter-${key}`),
  }, text);
  const chips = h('div', { class: 'list-filters' }, state.myBrokers.size > 0 && chip('mine', '내 증권사만'), chip('noSpac', '스팩 숨기기'));
  const feedback = hidden > 0 && h('div', { class: 'filter-feedback' },
    h('span', { class: 'filter-count', role: 'status' }, `필터로 ${hidden}개 숨김`),
    h('button', { class: 'filter-chip', type: 'button',
      onclick: () => update({ mine: false, noSpac: false }, 'filter-noSpac'),
    }, '필터 해제'));
  return { chips, feedback };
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
  const groups = groupForList(state.ipos, state.year, state.month, kstToday(), state.applied);
  const g = filterListGroups(groups, state.filters, state.myBrokers);
  const parts = [];
  // The applied group is the first of the list (just below the calendar), whatever month is shown.
  if (g.applied.length) {
    parts.push(h('section', { class: 'group' }, h('h3', {}, `신청한 청약 · ${g.applied.length}개`), g.applied.map(i => listRow(i, { big: true }))));
  }
  const filters = filterControls(g.hidden);
  parts.push(h('section', { class: 'group' },
    h('div', { class: 'group-head' }, h('h3', {}, `다가오는 청약 · ${g.upcoming.length}개`), filters.chips),
    filters.feedback, g.upcoming.map(i => listRow(i))));
  if (g.done.length) {
    // Closed on every app start; opening it keeps it open only while the app stays open (month changes, back from a detail).
    const box = h('details', { class: 'drop done-group', open: state.doneOpen },
      h('summary', {}, h('span', {}, `청약 마감 · ${g.done.length}개`)),
      g.done.map(i => listRow(i, { applied: state.applied.has(i.no) })));
    box.addEventListener('toggle', () => { state.doneOpen = box.open; });
    parts.push(box);
  }
  if (!g.applied.length && !g.upcoming.length && !g.done.length) {
    parts.push(h('p', { class: 'msg' }, g.hidden ? '필터에 맞는 종목이 없어요.' : '30일 안에 청약이 없어요.'));
  }
  list.replaceChildren(...parts);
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

function appliedNodes(ipo) {
  if (!state.canApply || !showApplyButton(ipo, state.applied)) return [];
  const on = state.applied.has(ipo.no);
  return [h('button', {
    class: 'btn-large', type: 'button', 'aria-pressed': on ? 'true' : 'false',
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
function segs(text, mine) {
  const parts = splitSegments(text);
  if (mine) parts.push(mine);
  if (parts.length < 2) return text;
  return parts.flatMap((p, i) => [i ? ' · ' : '', h('span', { class: mine && i === parts.length - 1 ? 'seg mine' : 'seg' }, p)]);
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
  nodes.push(...(listed ? factNodes(resultGrid(ipo), 'result') : verdictNodes(ipo)));
  nodes.push(...appliedNodes(ipo), ...alarmNodes(ipo), ...brokerNodes(ipo));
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

// Keep the explanation of a conflicting price prediction inside the warning.
function verdictNodes(ipo) {
  const v = verdictHeader(ipo);
  if (!v) return [];
  const title = v.kind === 'warn' ? h('h2', { class: 'has-tip' }, term(v.title, 'warning')) : h('h2', {}, v.title);
  const box = h('div', { class: `verdict ${v.kind}` }, title,
    v.why && h('p', { class: 'why' }, v.why), v.trust && h('p', { class: 'trust' }, v.trust),
    v.shift && v.shift.map((t, i) => h('p', { class: i ? 'shift-note' : 'shift' }, t)),
    v.predictionConflict && h('p', { class: 'trust' }, v.predictionConflict));
  // no warning, but the signals and the price prediction disagree
  return [box, v.conflict && h('p', { class: 'p' }, '예측은 오를 쪽을 보지만, 위험 신호가 많아요.')].filter(Boolean);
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
    c.s && h('p', { class: `s${status}${kind === 'result' ? ' numeric' : ''}` }, c.s)); }))];
}

// The risk signals as a 3-column table: signal | this stock | the rule that makes it a risk.
function signalNodes(ipo) {
  const rows = signalRows(ipo);
  if (!rows.length) return [];
  const table = h('table', { class: 'sig' },
    h('thead', {}, h('tr', {}, h('th', {}, '신호'), h('th', {}, '이 종목'), h('th', {}, '위험 기준'))),
    h('tbody', {}, rows.map(r => h('tr', { class: GLOSSARY[r.key] ? 'has-tip' : null }, h('td', {}, term(r.label, r.key)),
      h('td', { class: `${r.tone === 'risk' ? 'hit' : r.tone === 'unknown' ? 'unk' : ''}${/[원%]$/.test(r.text) ? ' numeric' : ''}` }, r.text),
      h('td', { class: 'rule' }, r.rule, r.reason && h('small', { class: 'signal-reason' }, r.reason))))));
  return [h('section', { class: 'sec' }, h('h2', {}, '위험 신호 ', h('span', {}, `${rows.length}개 중 ${ipo.flag_count || 0}개`)), table)];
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
  if (p.prob) {
    nodes.push(h('h2', { class: 'model-heading' }, '청약 전 모델: 공모가 아래로 끝날 확률'));
    nodes.push(kv('첫날 종가 기준', `${(p.prob.p_down * 100).toFixed(0)}%`, p.prob.warn ? 'flag' : ''));
  }
  if (p.open_down) {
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
  for (const [key, label] of [['open', '시초가 예상'], ['close', '첫날 종가 예상']]) {
    const e = p[key];
    if (!e) continue;
    const title = key === 'open' ? h('span', { class: 'has-tip' }, term(label, 'open_price')) : label;
    const name = h('span', {}, title, e.uses_retail ? ' · 일반청약 반영' : '', ...averageErrorTerm(e.mae));
    inner.push(kv(name, `${won(e.price)} (${pct(e.return)})`, e.return < 0 ? 'flag' : ''));
    if (e.price_low != null) inner.push(kv(predictionRangeLabel(e.range_coverage), `${won(e.price_low)} ~ ${won(e.price_high)}`));
  }
  if (p.knn) {
    const k = p.knn;
    inner.push(h('p', { class: 'p' }, `비슷했던 과거 공모주 ${k.n}개 중 ${k.down_count}개가 첫날 공모가 아래로 마감했어요.`));
    inner.push(kv('비슷한 종목의 가운데 절반 범위', `${won(k.price_low)} ~ ${won(k.price_high)}`));
    inner.push(kv('가운데 값', pct(k.median)));
    const { first, more } = splitSimilarStocks(k.items || []);
    const stockRow = it => kv(it.name, pct(it.return));
    inner.push(...first.map(stockRow));
    if (more.length) inner.push(h('details', { class: 'drop' }, h('summary', {}, h('span', {}, `나머지 ${more.length}개 보기`)), more.map(stockRow)));
  }
  const e = p.open || p.close;
  const title = e ? ['참고: 가격 예측', ...averageErrorTerm(e.mae)] : ['참고: 비슷했던 과거 공모주'];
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
  else if (r.waiting) nodes.push(h('p', { class: 'p' }, `아직 판단하기 일러요 · 결과 대기 ${r.waiting}개`));
  else if (!r.rows.length) nodes.push(h('p', { class: 'p' }, '아직 저장된 예측이 없어요.'));
  else {
    if (ledger.since) nodes.push(h('p', { class: 'record-since' }, `${md(ledger.since)} 이후 상장 전에 저장한 예측`));
    for (const [label, value] of r.rows) nodes.push(kv(label, value));
    if (r.early) nodes.push(h('p', { class: 'p' }, '아직 판단하기 일러요.'));
  }
  $('record').replaceChildren(h('div', { class: 'panel' }, nodes), ...pushPanelNodes());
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
      if (no) location.hash = String(no);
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

// Detail / record open as a layer that slides in from the right over the list (push navigation) and slides back out.
// The list stays rendered and scrolled where it was underneath, so going back needs no scroll bookkeeping.
const reduceMotion = () => window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
let subToken = 0;

function openSub(animate) {
  const sub = $('v-sub');
  subToken++;
  sub.classList.remove('sub-in', 'sub-out');
  $('v-list').classList.remove('list-away', 'list-back');
  sub.hidden = false;
  sub.scrollTop = 0;
  $('v-list').inert = true;
  if (animate && !reduceMotion()) {
    void sub.offsetWidth;  // restart the animation when the layer was already animating
    sub.classList.add('sub-in');
    $('v-list').classList.add('list-away');  // parallax: the list slides left a little while the layer comes in
  }
}

function closeSub() {
  const sub = $('v-sub');
  if (sub.hidden) return;
  const token = ++subToken;
  $('v-list').inert = false;
  if (reduceMotion()) { sub.hidden = true; return; }
  sub.classList.remove('sub-in');
  sub.classList.add('sub-out');
  $('v-list').classList.remove('list-away');
  void sub.offsetWidth;
  $('v-list').classList.add('list-back');  // ...and slides back from the left while the layer leaves
  setTimeout(() => {
    if (token !== subToken) return;  // opened again meanwhile
    sub.hidden = true;
    sub.classList.remove('sub-out');
    $('v-list').classList.remove('list-back');
  }, 290);
}

function route() {
  const r = parseRoute(location.hash, state.ipos);
  const wasOpen = state.view && state.view !== 'list';
  state.view = r.view;
  state.selected = r.view === 'detail' ? r.no : null;
  state.hintNo = r.view === 'detail' && !state.myBrokers.size ? r.no : null;
  $('detail').hidden = r.view !== 'detail';
  $('record').hidden = r.view !== 'record';
  $('topbar-title').hidden = r.view !== 'detail';
  $('record-title').hidden = r.view !== 'record';
  if (r.view !== 'detail') watchStockName(null);
  const ipo = state.ipos.find(i => i.no === r.no);
  if (ipo && ipo.sub_start) {  // the list comes back on this stock's month
    state.year = Number(ipo.sub_start.slice(0, 4));
    state.month = Number(ipo.sub_start.slice(5, 7));
  }
  render();  // keep the list current underneath (applied marks may have changed)
  if (r.view === 'list') {
    closeSub();
  } else {
    if (ipo) $('topbar-title').textContent = ipo.name;
    openSub(state.routed && !wasOpen);
    if (r.view === 'detail') renderDetail(); else renderRecord();
  }
  state.routed = true;
}

function shift(delta) {
  let m = state.month + delta, y = state.year;
  if (m < 1) { m = 12; y--; } else if (m > 12) { m = 1; y++; }
  state.year = y; state.month = m;
  render();
}

// A kept-alive app (or a tab left in the background) would keep showing old data: reload when it comes back after 30+ minutes.
function reloadWhenStale() {
  if (document.visibilityState === 'visible' && needsRefresh(loadedAt, Date.now())) location.reload();
}
document.addEventListener('visibilitychange', reloadWhenStale);
window.addEventListener('pageshow', reloadWhenStale);

function init() {
  $('prev').addEventListener('click', () => shift(-1));
  $('next').addEventListener('click', () => shift(1));
  const LN = notifier();
  if (LN) LN.addListener('localNotificationActionPerformed', ev => {
    const no = ev.notification && ev.notification.extra && ev.notification.extra.no;
    if (no) location.hash = String(no);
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
  $('record-link').addEventListener('click', ev => { ev.preventDefault(); go('record'); });
  const today = kstToday();
  state.year = Number(today.slice(0, 4));
  state.month = Number(today.slice(5, 7));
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
    $('record-link').hidden = !state.ledger;
    const t = new Date(data.updated_at);
    $('updated').textContent = Number.isNaN(t.getTime()) ? '' : `마지막 갱신 ${t.toLocaleString('ko-KR', { timeZone: 'Asia/Seoul', month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' })}`;
    const hrs = staleHours(data.updated_at, Date.now());
    if (hrs != null && hrs >= 14) $('stale').textContent = `데이터가 ${hrs}시간 전 기준이에요. 최신이 아닐 수 있어요.`;
  } catch (e) {
    state.load = 'failed';
    renderList();
    return;
  }
  state.load = 'ready';
  window.addEventListener('hashchange', route);
  window.addEventListener('popstate', route);
  route();
  if (!alarmBridge()) syncListingAlarms();
  initPush();
}

init();
