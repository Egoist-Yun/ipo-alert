import { myBrokerMatches, normalizeBroker } from './brokers.js';

const pad = n => String(n).padStart(2, '0');

function bounds(year, month) {
  const last = new Date(Date.UTC(year, month, 0)).getUTCDate();
  return [`${year}-${pad(month)}-01`, `${year}-${pad(month)}-${pad(last)}`];
}

export function monthGrid(year, month) {
  const [first, last] = bounds(year, month);
  const lastDay = Number(last.slice(8));
  const offset = (new Date(Date.UTC(year, month - 1, 1)).getUTCDay() + 6) % 7; // Monday = 0
  const cells = [...Array(offset).fill('')];
  for (let d = 1; d <= lastDay; d++) cells.push(`${year}-${pad(month)}-${pad(d)}`);
  while (cells.length % 7) cells.push('');
  const weeks = [];
  for (let i = 0; i < cells.length; i += 7) weeks.push(cells.slice(i, i + 7));
  return weeks;
}

const WEEKDAYS = ['일', '월', '화', '수', '목', '금', '토'];

export function dayAriaLabel(iso) {
  if (!validIsoDate(iso)) return null;
  const day = new Date(`${iso}T00:00:00Z`);
  return `${day.getUTCDate()}일 ${WEEKDAYS[day.getUTCDay()]}요일`;
}

function overlapping(ipos, year, month) {
  const [first, last] = bounds(year, month);
  return ipos.filter(i => i.sub_start && i.sub_end && i.sub_start <= last && i.sub_end >= first);
}

export function barsForMonth(ipos, year, month) {
  const [first, last] = bounds(year, month);
  return overlapping(ipos, year, month).map(i => ({
    no: i.no,
    name: i.name,
    start: i.sub_start < first ? first : i.sub_start,
    end: i.sub_end > last ? last : i.sub_end,
    contL: i.sub_start < first,
    contR: i.sub_end > last,
    flagCount: riskCount(i),
    isSpac: !!i.is_spac,
    hasResult: i.inst_competition != null,
    withdrawn: !!i.withdrawn,
  }));
}

export function barsForWeek(bars, week) {
  const real = week.filter(Boolean);
  const lo = real[0], hi = real.at(-1);
  return bars.filter(b => b.start <= hi && b.end >= lo).map(b => {
    const s = b.start < lo ? lo : b.start;
    const e = b.end > hi ? hi : b.end;
    return { b, c0: week.indexOf(s), c1: week.indexOf(e), contL: b.contL || s > b.start, contR: b.contR || e < b.end };
  });
}

export function listForMonth(ipos, year, month) {
  return overlapping(ipos, year, month).sort((a, b) => a.sub_start.localeCompare(b.sub_start) || a.no - b.no);
}

const MOOD_KEY = 'mood';

// Risk signals as the screen counts them. The market mood is left out: in the 2017~2023-06 check (412 stocks) it was not
// linked to a first-day decline (the direction was even opposite), so it is shown as a reference line instead. Data
// without a signals list (old data) keeps the stored flag_count.
export function riskCount(ipo) {
  if (!Array.isArray(ipo.signals)) return ipo.flag_count ?? 0;
  return ipo.signals.filter(s => s.flag === true && s.key !== MOOD_KEY).length;
}

function declineWarning(ipo) {
  if (ipo.warning === 'strong' || ipo.warning === 'warn') return ipo.warning;
  const p = ipo.prediction || {};
  return (p.open_down ? p.open_down.warn : p.prob?.warn) ? 'warn' : null;
}

function demandSchedule(ipo, todayIso) {
  const { demand_start: start, demand_end: end } = ipo;
  const hasStart = validIsoDate(start);
  const hasEnd = validIsoDate(end);
  if (!validIsoDate(todayIso) || (!hasStart && !hasEnd)) return null;
  if (hasStart && start > todayIso) return `수요예측 ${monthDay(start)}`;
  return hasStart && hasEnd && todayIso <= end ? '수요예측 중' : '대기 중';
}

export function badgeInfo(ipo, todayIso) {
  if (ipo.withdrawn) return { text: '철회', tone: 'done' };  // the offering was called off: grey, nothing else applies
  if (ipo.first_close != null) {  // Korean market colours: gains red, losses blue, flat grey
    const r = priceChange(ipo.first_close, ipo.final_price);
    if (r == null) return { text: UNKNOWN_RETURN, tone: 'done' };
    return { text: `${r > 0 ? '+' : ''}${r.toFixed(0)}%`, tone: r > 0 ? 'gain' : r < 0 ? 'loss' : 'done' };
  }
  if (ipo.is_spac) return { text: '스팩', tone: 'spac' };
  // Demand forecast dates belong in the schedule line so the badge area stays reserved for judgments.
  if (ipo.inst_competition == null) return { text: null, tone: 'none', schedule: demandSchedule(ipo, todayIso) };
  const flags = riskCount(ipo);
  const unknown = ipo.unknown_count ?? 0;
  const warning = declineWarning(ipo);
  if (warning) return { text: warning === 'strong' ? '⚠ 강한 하락 경고' : '⚠ 하락 경고', tone: 'risk' };  // the icon distinguishes a warning from a red gain
  if (flags > 0) return { text: `신호 ${flags}개`, tone: flags >= CAUTION_FLAGS ? 'caution' : 'wait' };  // 2+ signals use danger text on grey
  if (unknown >= 2) return { text: `확인 불가 ${unknown}`, tone: 'wait' };
  return { text: unknown ? `신호 없음 · 확인 불가 ${unknown}` : '신호 없음', tone: '' };
}

export function staleHours(updatedAt, nowMs) {
  const t = Date.parse(updatedAt);
  return Number.isNaN(t) ? null : Math.floor((nowMs - t) / 3600000);
}

export const REFRESH_AFTER_MS = 30 * 60 * 1000;

export function needsRefresh(loadedAtMs, nowMs, afterMs = REFRESH_AFTER_MS) {
  if (typeof loadedAtMs !== 'number' || nowMs < loadedAtMs) return false;
  return nowMs - loadedAtMs >= afterMs;
}

// "경고 16개 중 10개 적중 · 하락 12개 중 10개 포착": the validation counts behind a warning (percentages for older data).
export function warnText(w, strong) {
  const caught = strong ? w.strong_caught : w.caught;
  const warned = strong ? w.strong_warned : w.warned;
  if (caught != null && warned != null && w.n_down != null) {
    return `경고 ${warned}개 중 ${caught}개 적중 · 하락 ${w.n_down}개 중 ${caught}개 포착`;
  }
  const sp = strong ? w.strong_precision : w.precision;
  const sr = strong ? w.strong_recall : w.recall;
  return sp != null && sr != null ? `적중 ${(sp * 100).toFixed(0)}% · 하락의 ${(sr * 100).toFixed(0)}% 포착` : null;
}

// Live record: predictions saved before listing, scored afterwards. Counts only (no percentages): the sample is small.
// The rules mirror ipo/ledger.py: a price equal to the offer price is not a decline.
const RECORD_MODELS = {
  pre: { title: '청약 전 판단', rule: '첫날 마지막 가격이 공모가보다 낮으면 하락' },
  post: { title: '청약 마감 뒤 판단', rule: '첫날 시작 가격이 공모가보다 낮으면 하락' },
};

// The row names the price its percentage compares: the past list shows the closing one for the same stock.
const RECORD_PRICE = { pre: '첫날 마지막 가격', post: '첫날 시작 가격' };

function recordItem({ no, name, judgment, change }, key) {
  const r = Number.isFinite(change) ? Number((change * 100).toFixed(0)) : null;
  return { no, name, text: `${LEVEL[judgment]} · ${RECORD_PRICE[key]}`, badge: r == null ? null : `${r > 0 ? '+' : ''}${r}%`, tone: r > 0 ? 'gain' : r < 0 ? 'loss' : 'done' };
}

// A listed stock: the judgment saved before its listing (the after-subscription one first) and what then happened.
export function listedVerdict(ipo, ledger) {
  if (ipo.first_close == null) return null;
  for (const [key, did] of [['post', '시작'], ['pre', '마감']]) {
    const item = ledger?.[key]?.items?.find(i => i.no === ipo.no);
    if (!item) continue;
    return { kind: item.judgment === 'none' ? 'ok' : 'warn', when: RECORD_MODELS[key].title, title: LEVEL[item.judgment],
      actual: `실제: 공모가${item.down ? '보다 낮게' : ' 이상에서'} ${did}` };
  }
  return null;
}

export function recordRows(ledger) {
  if (!ledger) return null;
  const models = [];
  let early = false;
  let resolved = 0;
  let pending = 0;
  for (const [key, text] of Object.entries(RECORD_MODELS)) {
    const m = ledger[key];
    if (!m || !m.saved) continue;
    const rows = [];
    const done = m.resolved ?? (m.saved - (m.pending ?? 0));
    if (done > 0) {
      rows.push(['하락 경고가 맞은 횟수', m.warned ? `경고 ${m.warned}번 중 ${m.caught}번` : '경고한 적 없음']);
      if (m.strong_warned) rows.push(['강한 하락 경고가 맞은 횟수', `경고 ${m.strong_warned}번 중 ${m.strong_caught}번`]);
      rows.push(['하락을 미리 알린 횟수', m.n_down ? `하락 ${m.n_down}번 중 ${m.caught}번` : '하락한 종목 없음']);
    }
    if (m.pending) rows.push(['결과를 기다리는 종목', `${m.pending}개`]);
    const items = (m.items || []).map(i => recordItem(i, key));
    models.push({ ...text, rows, ...(items.length && { items }) });
    resolved += done;
    pending += m.pending ?? 0;
    if (m.early) early = true;
  }
  return resolved ? { models, early, waiting: 0 } : { models: [], early, waiting: pending };
}

// The one-line conclusion at the top of the detail panel. Listed stocks and spacs have none (they show the result / nothing).
export function verdictInfo(ipo) {
  if (ipo.is_spac || ipo.first_close != null) return null;
  if (ipo.inst_competition == null) return { text: '기관 수요예측 결과가 아직 없어요.', tone: 'wait' };
  const warn = ipo.warning;
  if (warn) {
    const strong = warn === 'strong';
    return { text: strong ? '강한 하락 경고' : '하락 경고', tone: 'risk' };  // the hit counts live in the "과거 검증" row only
  }
  const unknown = ipo.unknown_count ?? 0;
  return { text: unknown ? `하락 경고 없음 · 확인 불가 ${unknown}개` : '하락 경고 없음', tone: '' };
}

// Route to a top-level tab or a stock detail.
export function parseRouteHash(hash) {
  const h = typeof hash === 'string' && hash.startsWith('#') ? hash.slice(1) : '';
  if (h === 'past' || h === 'record') return { view: h, no: null };
  if (/^\d+$/.test(h)) return { view: 'detail', no: Number(h) };
  return { view: 'list', no: null };
}

export function parseRoute(hash, ipos) {
  const route = parseRouteHash(hash);
  return route.view === 'detail' && !ipos?.some(i => i.no === route.no) ? { view: 'list', no: null } : route;
}

const kstDate = new Intl.DateTimeFormat('en-CA', {
  timeZone: 'Asia/Seoul', year: 'numeric', month: '2-digit', day: '2-digit',
});

export function kstToday(now = new Date()) {
  const { year, month, day } = Object.fromEntries(kstDate.formatToParts(now).map(({ type, value }) => [type, value]));
  return `${year}-${month}-${day}`;
}

export function monthShiftFromKey(ev, view) {
  if (view !== 'list' || (ev.key !== 'ArrowLeft' && ev.key !== 'ArrowRight')) return 0;
  if (ev.defaultPrevented || ev.isComposing || ev.altKey || ev.ctrlKey || ev.metaKey || ev.shiftKey) return 0;
  if (ev.target?.isContentEditable || ev.target?.closest?.('input, textarea, select, [role="textbox"]')) return 0;
  return ev.key === 'ArrowLeft' ? -1 : 1;
}

// The data has no closing time, so on the deadline day itself (sub_end === today) a stock still counts as running.
const runningSubscription = (ipo, todayIso) => ipo.first_close == null && ipo.sub_end >= todayIso && !ipo.withdrawn;
const waitingForListing = (ipo, applied) => applied.has(ipo.no) && ipo.first_close == null;
const byListingDate = (a, b) => (a.listing_date || '9999').localeCompare(b.listing_date || '9999') || a.no - b.no;

export const UPCOMING_DAYS = 30;
export function groupForList(ipos, todayIso, applied) {
  const waiting = i => waitingForListing(i, applied);
  const mine = ipos.filter(waiting).sort(byListingDate);
  const horizon = addDays(todayIso, UPCOMING_DAYS);
  return {
    applied: mine,
    upcoming: ipos.filter(i => !waiting(i) && runningSubscription(i, todayIso) && i.sub_start && i.sub_start <= horizon)
      .sort((a, b) => a.sub_start.localeCompare(b.sub_start) || a.no - b.no),
  };
}

// The input already excludes closed rows, so starts before this week are still running today.
export function upcomingByWeek(upcoming, todayIso) {
  const day = new Date(`${todayIso}T00:00:00Z`).getUTCDay();
  const thisSunday = addDays(todayIso, (7 - day) % 7);
  const nextSunday = addDays(thisSunday, 7);
  const rows = { this: [], next: [], later: [] };
  for (const ipo of upcoming) {
    const key = ipo.sub_start <= thisSunday ? 'this' : ipo.sub_start <= nextSunday ? 'next' : 'later';
    rows[key].push(ipo);
  }
  return Object.entries(rows).filter(([, items]) => items.length).map(([key, rows]) => ({ key, rows }));
}

export function defaultUpcomingWeek(visibleWeeks) {
  return visibleWeeks.some(week => week.key === 'this') ? 'this' : visibleWeeks[0]?.key ?? null;
}

export function pastSections(ipos, todayIso) {
  const waiting = ipos.filter(i => !i.withdrawn && i.first_close == null && i.sub_end && i.sub_end < todayIso).sort(byListingDate);
  const results = ipos.filter(i => !i.withdrawn && i.first_close != null)
    .sort((a, b) => (b.listing_date || '').localeCompare(a.listing_date || '') || b.no - a.no);
  const withdrawn = ipos.filter(i => i.withdrawn).sort((a, b) => (b.sub_end || '').localeCompare(a.sub_end || '') || b.no - a.no);
  const months = new Map();
  for (const ipo of results) {
    const month = ipo.listing_date?.slice(0, 7) || null;
    if (!months.has(month)) months.set(month, []);
    months.get(month).push(ipo);
  }
  return [
    { key: 'waiting', count: waiting.length, rows: waiting },
    { key: 'results', count: results.length, months: Array.from(months, ([month, rows]) => ({ month, rows })) },
    { key: 'withdrawn', count: withdrawn.length, rows: withdrawn },
  ].filter(section => section.count > 0);
}

export function filterListGroups(groups, filters, myBrokers) {
  const mine = filters.mine && myBrokers.size > 0;
  const matches = ipo => (!filters.noSpac || !ipo.is_spac) && (!mine || myBrokerMatches(ipo, myBrokers).length > 0);
  const upcoming = groups.upcoming.filter(matches);
  return { applied: groups.applied, upcoming };
}

const FILTER_MINE = 'ipo-filter-mine';
const FILTER_NO_SPAC = 'ipo-filter-nospac';

export function readListFilters(storage) {
  try {
    return { mine: storage.getItem(FILTER_MINE) === '1', noSpac: storage.getItem(FILTER_NO_SPAC) === '1' };
  } catch (e) {
    return { mine: false, noSpac: false };
  }
}

export function saveListFilters(storage, filters) {
  try {
    storage.setItem(FILTER_MINE, filters.mine ? '1' : '0');
    storage.setItem(FILTER_NO_SPAC, filters.noSpac ? '1' : '0');
  } catch (e) { /* storage blocked: filters still work for this visit */ }
}

export function listingLabel(ipo) {
  return ipo.listing_date ? `${Number(ipo.listing_date.slice(5, 7))}/${Number(ipo.listing_date.slice(8, 10))} 상장` : '상장일 미정';
}

// Which subscriptions the user applied for: kept only on this device (never sent anywhere: the repository is public).
const APPLIED_KEY = 'ipo-applied';

export function readApplied(storage) {
  try {
    const list = JSON.parse(storage.getItem(APPLIED_KEY));
    return new Set(Array.isArray(list) ? list.filter(Number.isInteger) : []);
  } catch (e) {
    return new Set();
  }
}

export function saveApplied(storage, set) {
  try { storage.setItem(APPLIED_KEY, JSON.stringify([...set].sort((a, b) => a - b))); } catch (e) { /* storage blocked: marking is off */ }
}

export function appliedAvailable(storage) {
  try {
    storage.setItem('ipo-storage-check', '1');
    storage.removeItem('ipo-storage-check');
    return true;
  } catch (e) {
    return false;
  }
}

export function toggleApplied(set, no) {
  const next = new Set(set);
  if (!next.delete(no)) next.add(no);
  return next;
}

// Whether the detail screen offers the apply/unapply button: not for a listed stock; a withdrawn stock only to take the mark off.
export function showApplyButton(ipo, applied) {
  if (ipo.first_close != null) return false;
  return !ipo.withdrawn || applied.has(ipo.no);
}

// Which action leads on the detail screen. Before the subscription opens there is nothing to report yet; while it is open
// the broker buttons (when on screen) lead, unless a decline warning or an existing mark means nothing should be pushed.
export function subscribeActions(ipo, applied, todayIso, hasBrokers) {
  const on = applied.has(ipo.no);
  const live = ipo.first_close == null && !ipo.withdrawn;
  const notStarted = live && Boolean(ipo.sub_start && ipo.sub_start > todayIso);
  const open = live && Boolean(ipo.sub_start && ipo.sub_start <= todayIso && ipo.sub_end >= todayIso);
  return {
    opensOn: notStarted ? ipo.sub_start : null,
    showApply: showApplyButton(ipo, applied) && (on || !notStarted),
    applySecondary: on || hasBrokers,
    promoteBrokers: hasBrokers && open && !on && badgeInfo(ipo, todayIso).tone !== 'risk',
  };
}

// Local alarm for each stock the user marked as applied: 08:30 KST on its listing day (pre-market orders open then).
// Pure: the app schedules exactly this list and cancels anything else it had scheduled.
export function listingAlarms(ipos, applied, nowIso) {
  const now = Date.parse(nowIso);
  if (Number.isNaN(now)) return [];
  return ipos
    .filter(i => applied.has(i.no) && !i.withdrawn && /^\d{4}-\d{2}-\d{2}$/.test(i.listing_date || ''))
    .map(i => ({ ipo: i, at: `${i.listing_date}T08:30:00+09:00` }))
    .filter(x => Date.parse(x.at) > now)
    .sort((a, b) => a.at.localeCompare(b.at) || a.ipo.no - b.ipo.no)
    .map(({ ipo, at }) => {
      const parts = [`오늘 ${ipo.name} 상장`];
      if (ipo.final_price) parts.push(`공모가 ${Number(ipo.final_price).toLocaleString('ko-KR')}원`);
      const warning = alarmWarning(ipo.warning);
      if (warning) parts.push(warning);
      return { id: ipo.no, at, title: '공모주 달력', body: parts.join(' · '), no: ipo.no };
    });
}

function alarmWarning(warning) {
  if (warning === 'strong') return '강한 하락 경고';
  return warning === 'warn' ? '하락 경고' : '';
}

const DEADLINE_ID_OFFSET = 1_000_000;
const MAX_ANDROID_ID = 2_147_483_647;

function validIsoDate(date) {
  if (typeof date !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(date) || date.startsWith('0000')) return false;
  const day = new Date(`${date}T00:00:00Z`);
  return Number.isFinite(day.getTime()) && day.toISOString().slice(0, 10) === date;
}

// Matches the native Android rules. Old APKs still schedule only listingAlarms().
export function nativeAlarms(ipos, applied, myBrokers, nowIso) {
  const now = Date.parse(nowIso);
  if (!Number.isFinite(now)) return [];
  const stocks = ipos.filter(i => Number.isInteger(i.no) && i.no > 0 && i.no <= MAX_ANDROID_ID);
  const alarms = listingAlarms(stocks.filter(i => validIsoDate(i.listing_date)), applied, nowIso);
  const mine = new Set([...myBrokers].map(normalizeBroker).filter(Boolean));
  if (!mine.size) return alarms;

  for (const ipo of stocks) {
    if (applied.has(ipo.no) || ipo.withdrawn || ipo.first_close != null ||
        ipo.no > MAX_ANDROID_ID - DEADLINE_ID_OFFSET || !validIsoDate(ipo.sub_end)) continue;
    const at = `${ipo.sub_end}T14:00:00+09:00`;
    if (Date.parse(at) <= now) continue;
    const brokers = myBrokerMatches(ipo, mine);
    if (!brokers.length) continue;
    const body = ['오늘 청약 마감', ipo.name, brokers.join(', ')];
    const warning = alarmWarning(ipo.warning);
    if (warning) body.push(warning);
    alarms.push({ id: DEADLINE_ID_OFFSET + ipo.no, at, title: '공모주 달력', body: body.join(' · '), no: ipo.no });
  }
  return alarms.sort((a, b) => a.at.localeCompare(b.at) || a.id - b.id);
}

// Text of a calendar bar: the name, "⚠ " in front for a risk stock, "✓ " in front of that when marked as applied.
// State words (대기 중, 스팩, 경고, 결과 %, 신호 개수) stay out of the bar: the colour and the list below already say them.
// Text is also available for wide continuation pieces. CSS hides it on narrow pieces.
export function barLabel({ name, risk, applied }) {  // a withdrawn stock is shown by tone (grey) and strikethrough, not by words
  return `${applied ? '✓ ' : ''}${risk ? '⚠ ' : ''}${name}`;
}

// The toast shown when a stock is marked as applied. Alarms exist only in the Android app, so a browser says so; the app
// confirms the alarm, reports switched-off notifications, or promises one for a stock whose listing date is not known yet
// (the app schedules it the next time it opens after the date appears). A listing date already in the past: nothing to say.
export function markToast({ native, alarmOff, hasAlarm, hasListingDate }) {
  if (!native) return '알림은 안드로이드 앱에서만 받을 수 있어요';
  if (hasAlarm) return alarmOff ? '알림이 꺼져 있어요' : '상장일 08:30에 알림으로 알려드릴게요, 몇 분 늦을 수 있어요';
  return hasListingDate ? null : '상장일이 정해지면 08:30에 알림을 예약할게요';
}

// A "today / tomorrow" note for a stock, by KST date strings (YYYY-MM-DD). Priority: listing today, listing tomorrow,
// last subscription day, first subscription day. Anything else (and already listed stocks): null.
export function dayStatus(ipo, todayIso) {
  if (ipo.first_close != null || ipo.withdrawn) return null;
  const t = Date.parse(`${todayIso}T00:00:00Z`);
  if (Number.isNaN(t)) return null;
  const tomorrow = new Date(t + 86400000).toISOString().slice(0, 10);
  if (ipo.listing_date === todayIso) return '오늘 상장';
  if (ipo.listing_date === tomorrow) return '내일 상장';
  if (ipo.sub_end === todayIso && ipo.sub_start && ipo.sub_start <= todayIso) return '오늘 마감';
  if (ipo.sub_start === todayIso) return '오늘 청약 시작';
  return null;
}

// The listing days (sell days) of the stocks the user applied for, inside one month: shown on the subscription calendar
// as one-day "상장" marks. Sorted by date, then stock number.
export function listingMarks(ipos, applied, year, month) {
  const [first, last] = bounds(year, month);
  return ipos
    .filter(i => applied.has(i.no) && !i.withdrawn && i.listing_date && i.listing_date >= first && i.listing_date <= last)
    .map(i => ({ no: i.no, name: i.name, date: i.listing_date, listed: i.first_close != null,
      risk: i.first_close == null && badgeInfo(i).tone === 'risk' }))  // a decline warning must stay visible on the day of selling
    .sort((a, b) => a.date.localeCompare(b.date) || a.no - b.no);
}

// The colour class of a calendar bar: colour only for what is still ahead. A subscription that is over (sub_end before
// today, KST date strings) or a stock that has listed is "done" (grey: past). A stock still to come is red when it has a
// decline warning (the deadline day itself still counts as coming) and blue (empty class) otherwise.
export function barTone(ipo, todayIso) {
  if (ipo.withdrawn || ipo.first_close != null || (ipo.sub_end && ipo.sub_end < todayIso)) return 'done';
  return badgeInfo(ipo).tone === 'risk' ? 'risk' : '';
}

// ---- Basic offering information for the detail screen ----
const fmtN = n => Number(n).toLocaleString('ko-KR');
const monthDay = iso => `${Number(iso.slice(5, 7))}/${Number(iso.slice(8, 10))}`;
// The data is in million KRW: 100 million = 1억. Under 1억 one decimal is kept; nothing prints as "-0".
const eok = mil => {
  const v = mil / 100;
  if (Math.abs(v) < 1) {
    const r = Number(v.toFixed(1));
    return r === 0 ? '0억 원' : `${r}억 원`;
  }
  return `${fmtN(Math.round(v))}억 원`;
};
const UNKNOWN = '확인 불가';
const UNKNOWN_RETURN = '수익률 확인 불가';
const validPrice = price => Number.isFinite(price) && price > 0;

function priceChange(price, offer) {
  if (!validPrice(price) || !validPrice(offer)) return null;
  const change = (price / offer - 1) * 100;
  return Number.isFinite(change) ? change : null;
}

// The facts needed to subscribe: price (with the band), the minimum amount, the period with its refund day, the listing day. Values that are not known
// say 확인 불가 and are never guessed (no assumed deposit rate). The minimum assumes 10 shares: the page does not show it.
// A text cut at " · " so each piece can be kept whole on one line (the screen wraps only at the dots).
export function splitSegments(text) {
  return String(text == null ? '' : text).split(' · ');
}

// The folded "공모 정보" rows: only what is known (a missing value leaves its row out). Amounts in 억 원, no colour for a loss.
export function offerInfoRows(ipo) {
  const rows = [];
  if (ipo.offer_amount_mil != null) rows.push({ k: '공모금액', v: eok(ipo.offer_amount_mil) });
  if (ipo.total_shares != null) {
    let retail = '';
    if (ipo.retail_shares != null && ipo.retail_shares_high != null) retail = ` · 일반 ${fmtN(ipo.retail_shares)}~${fmtN(ipo.retail_shares_high)}주`;  // still a range: no percentage
    else if (ipo.retail_shares != null) retail = ` · 일반 ${fmtN(ipo.retail_shares)}주 (${Number((ipo.retail_shares / ipo.total_shares * 100).toFixed(1))}%)`;
    rows.push({ k: '공모주식', v: `총 ${fmtN(ipo.total_shares)}주${retail}` });
  }
  for (const b of ipo.brokers || []) {
    if (b.shares == null) continue;
    const nums = String(b.limit_text || '').match(/\d[\d,]*/g) || [];
    const limits = nums.map(n => Number(n.replace(/,/g, '')));
    const limit = limits.length >= 2 ? `${fmtN(Math.min(...limits))}~${fmtN(Math.max(...limits))}`
      : limits.length === 1 ? fmtN(limits[0]) : (b.limit_max != null ? fmtN(b.limit_max) : null);
    rows.push({ k: b.name, v: `${fmtN(b.shares)}주${limit ? ` · 한도 ${limit}주` : ''}` });
  }
  if (ipo.industry) rows.push({ k: '업종', v: ipo.industry });
  if (ipo.revenue_mil != null) rows.push({ k: '매출액', v: eok(ipo.revenue_mil) });
  if (ipo.net_income_mil != null) rows.push({ k: '순이익', v: eok(ipo.net_income_mil) });
  if (ipo.demand_start && ipo.demand_end) rows.push({ k: '수요예측', v: `${monthDay(ipo.demand_start)}~${monthDay(ipo.demand_end)}`, tip: 'demand' });
  if (ipo.inst_count != null) rows.push({ k: '참여 기관', v: `${fmtN(ipo.inst_count)}곳` });
  if (ipo.retail_competition != null) rows.push({ k: '일반청약 경쟁률', v: `${fmtN(Number(ipo.retail_competition.toFixed(2)))}:1`, tip: 'retail_competition' });
  return rows;
}

// Lays out one week of the subscription calendar: bars (multi-day) and the one-day listing marks of the stocks I applied for.
// Every lane keeps a 7-cell occupancy row. Bars go first, in start-day order, into the topmost lane where all their cells are
// free (the same result as the older "last column per lane" rule). Then each mark takes the topmost lane whose day cell is free
// (a new lane if none), then runs right over the free cells of that lane, up to the day before the next mark's day.
export function layoutWeek(barSegs, markSegs) {
  const lanes = [];
  const newLane = () => { lanes.push(Array(7).fill(false)); return lanes.length - 1; };
  const free = (lane, c0, c1) => { for (let c = c0; c <= c1; c++) if (lane[c]) return false; return true; };
  const items = [];
  for (const seg of [...barSegs].sort((a, b) => a.c0 - b.c0 || a.c1 - b.c1)) {
    let li = lanes.findIndex(l => free(l, seg.c0, seg.c1));
    if (li < 0) li = newLane();
    for (let c = seg.c0; c <= seg.c1; c++) lanes[li][c] = true;
    items.push({ seg, lane: li, c0: seg.c0, c1: seg.c1 });
  }
  // A listing mark starts in its own day cell and runs right over the free cells of its lane (the name needs the room), but
  // never past the next mark's day (so two marks in one week can share a lane) and never past the last column.
  const marks = [...markSegs].sort((a, b) => a.c0 - b.c0);
  marks.forEach((seg, k) => {
    let li = lanes.findIndex(l => !l[seg.c0]);
    if (li < 0) li = newLane();
    const next = marks.slice(k + 1).find(m => m.c0 > seg.c0);
    const limit = next ? next.c0 - 1 : 6;
    let c1 = seg.c0;
    while (c1 < limit && !lanes[li][c1 + 1]) c1++;
    for (let c = seg.c0; c <= c1; c++) lanes[li][c] = true;
    items.push({ seg, lane: li, c0: seg.c0, c1 });
  });
  return { items, lanes: lanes.length };
}

// ---- Detail screen: verdict header, signal table, fact grid ----

const moodDenominator = rule => { const m = /\/(\d+)/.exec(rule || ''); return m ? Number(m[1]) : null; };

function signalText(s) {
  const v = s.value;
  if (v == null) {   // only a bound is known: the data marks which one settles the signal
    if (s.min != null) return `${s.min}% 이상`;
    return s.max != null ? `${s.max}% 이하` : UNKNOWN;
  }
  if (s.key === 'price_position') return s.flag === true ? '하단 확정' : `${fmtN(v)}원`;
  if (s.key === 'inst_competition') return `${Math.round(v)}대 1`;
  if (s.key === 'mood') {
    const n = moodDenominator(s.rule);
    return n ? `${Math.round(v * n)}/${n} 하락` : `${Math.round(v * 100)}%`;
  }
  return `${v}%`;
}

// The signal table rows: risk first (largest severity first), then normal, then unknown (a reassuring value must not sink
// below "확인 불가" rows). The market mood is not a row (see moodReference). The rule column comes from the data
// (ipo/signals.py is its only source); data written before the rule existed says 확인 불가 there.
export function signalRows(ipo) {
  const rows = (ipo.signals || []).filter(s => s.key !== MOOD_KEY).map((s, i) => ({
    key: s.key, label: s.label, text: signalText(s), rule: s.rule || UNKNOWN, severity: s.severity ?? null, i,
    tone: s.flag === true ? 'risk' : s.flag == null ? 'unknown' : 'ok',
  }));
  const order = { risk: 0, ok: 1, unknown: 2 };
  rows.sort((a, b) => order[a.tone] - order[b.tone] || (a.tone === 'risk' ? (b.severity ?? -1) - (a.severity ?? -1) : 0) || a.i - b.i);
  return rows.map(({ i, ...r }) => r);
}

// The table title: "<rows> out of which flagged", the market mood excluded on both sides.
export function signalCountText(ipo) {
  return `${signalRows(ipo).length}개 중 ${riskCount(ipo)}개`;
}

// Red only when there is something to heed: a decline warning, or enough risk signals (the same line as the list badge).
export function signalCountTone(ipo) {
  return declineWarning(ipo) || riskCount(ipo) >= CAUTION_FLAGS ? 'risk' : '';
}

// The market mood as one reference line under the table (not counted): null when the value is unknown.
export function moodReference(ipo) {
  const s = (ipo.signals || []).find(x => x.key === MOOD_KEY);
  if (!s || s.value == null) return null;
  const n = moodDenominator(s.rule);
  const text = n ? `최근 공모주 ${n}개 중 ${Math.round(s.value * n)}개 하락` : `최근 공모주 ${Math.round(s.value * 100)}% 하락`;
  return { text: `참고 · ${text}` };
}

export function signalTableNote(rows) {
  return rows.some(r => r.text === UNKNOWN) ? '‘확인 불가’는 공개 자료에서 값을 찾지 못한 항목이에요.' : null;
}

// How often this kind of warning was right in the past, as a sentence.
export function trustText(w, strong) {
  const caught = strong ? w.strong_caught : w.caught;
  const warned = strong ? w.strong_warned : w.warned;
  if (caught != null && warned != null) return `과거에 이 경고가 나온 ${warned}번 중 ${caught}번은 실제로 하락했어요`;
  const p = strong ? w.strong_precision : w.precision;
  return p != null ? `과거에 이 경고가 나온 경우의 ${Math.round(p * 100)}%는 실제로 하락했어요` : null;
}

// Plain-words help for terms on the detail screen.
export const GLOSSARY = {
  inst_competition: '기관이 사겠다고 한 주식이 배정 물량의 몇 배인지예요. 높을수록 인기가 많고, 낮으면 첫날 공모가 아래로 떨어진 경우가 많았어요.',
  lockup: '상장 뒤 일정 기간 팔지 않겠다고 약속한 기관 주문 비율이에요. 낮으면 첫날 바로 팔 수 있는 물량이 많아 가격이 눌리기 쉬워요.',
  below_band: '기관 주문 중 희망 가격 범위의 최저가보다 낮게 써낸 비율이에요. 높으면 기관들이 이 가격을 비싸다고 본다는 뜻이에요.',
  price_position: '공모가가 희망 가격 범위의 어디서 정해졌는지예요. 상단 이상이면 수요가 강했고, 하단 이하면 수요가 약했다는 뜻이에요.',
  float: '상장 첫날 바로 팔 수 있는 주식 비율이에요. 높으면 파는 물량이 몰려 가격이 내려가기 쉽고, 낮으면 그 부담이 적어요.',
  mood: '최근 상장한 공모주 가운데 첫날 공모가 아래로 끝난 비율이에요. 높으면 공모주 시장이 식어 있다는 뜻이에요. 위험 신호 개수에는 넣지 않아요.',
  retail_competition: '개인이 신청한 주식이 배정 물량의 몇 배인지예요. 높으면 인기가 많다는 뜻이지만, 그만큼 받는 주식 수는 줄어요.',
  demand: '청약 전에 기관들이 원하는 가격과 수량을 써내는 절차예요. 이 결과로 공모가가 정해져요.',
  open_price: '상장 첫날 처음 거래된 가격이에요. 공모가보다 낮으면 손해를 보고 시작해요.',
  warning: '첫날 가격이 공모가 아래일 가능성을 과거 공모주로 계산해요. 가능성이 모델의 기준 이상이면 경고를 표시해요.',
  patterns: '기관 경쟁률이나 의무보유확약처럼 같은 조건을 가진 과거 공모주가 첫날 어떻게 거래됐는지 모아 본 결과예요.',
  average_error: '과거 종목에서 예측 수익률과 실제 수익률이 평균적으로 얼마나 차이 났는지 보여줘요.',
  spac: '다른 회사와 합병할 목적으로 만든 회사예요. 합병할 회사를 찾기 전에 먼저 상장해요.',
  deposit: '청약을 신청할 때 미리 맡기는 돈이에요. 여기서는 10주를 신청할 때 필요한 금액을 보여줘요.',
};

const LEVEL = { strong: '강한 하락 경고', warn: '하락 경고', none: '경고 없음' };
// Risk signals needed for the grey "caution" box when there is no warning: 2+ signals started below the offer price
// in 42~53% of past stocks vs 9% for 0~1 (883 stocks, measured 2026-11-24).
const CAUTION_FLAGS = 2;

// After the subscription closes the judgment follows the open-price model and can differ from the pre-subscription one:
// a line saying what it was before says so (shown only when both are known and differ; data from before warning_pre existed shows nothing).
function judgmentShift(ipo, warning) {
  if (!(ipo.prediction || {}).open_down || ipo.warning_pre === undefined) return null;
  if (warning === (ipo.warning_pre || null)) return null;
  const retail = ipo.retail_competition != null ? `일반청약 ${Math.round(ipo.retail_competition)}대 1` : '일반청약 경쟁률';
  // The title above already says what the judgment is now: this line only says what it was.
  return { change: `청약 전: ${LEVEL[ipo.warning_pre || 'none']}에서 바뀜`, note: `${retail} 반영` };
}

// The big number and bar under the title: how likely the stock is to start/close below the offer price, and where the
// warning starts. Before the subscription closes it is the closing model, afterwards the open-price model.
function probabilityGauge(ipo) {
  const p = ipo.prediction || {};
  const [what, model] = p.open_down ? ['시작할', p.open_down] : ['마칠', p.prob || {}];
  if (!Number.isFinite(model.p_down) || !Number.isFinite(model.threshold)) return null;
  const t = Math.round(model.threshold * 100);
  // 29.6% must not print as 30% next to "30%부터 경고" while no warning is given.
  const rounded = Math.round(model.p_down * 100);
  const shown = model.p_down < model.threshold ? Math.min(rounded, t - 1) : rounded;
  return { p: shown, t, label: `첫날 공모가보다 낮게 ${what} 확률` };
}

function predictionConflict(prediction) {
  const point = prediction.open || prediction.close;
  if (!point || !(point.return > 0)) return null;
  const gain = (point.return * 100).toFixed(0);
  if (point.mae >= point.return) {
    return `가격 예측은 +${gain}%지만 오차(±${(point.mae * 100).toFixed(0)}%p)가 커서 경고를 우선해요`;
  }
  return `가격 예측은 +${gain}%지만 하락 경고와 엇갈려요`;
}

// When the demand forecast runs, for a stock still waiting for its result.
function demandDates({ demand_start: start, demand_end: end }) {
  if (!validIsoDate(start)) return null;
  return validIsoDate(end) ? `수요예측 ${monthDay(start)}~${monthDay(end)}` : `수요예측 ${monthDay(start)}부터`;
}

// The verdict header: kind 'warn' (red box), 'caution' (grey box: no warning but 2+ risk signals), 'ok' (plain line),
// 'wait' (no demand forecast yet); null for listed stocks and spacs.
export function verdictHeader(ipo) {
  if (ipo.withdrawn) return { kind: 'wait', title: '청약이 철회됐어요', gauge: null, trust: null, conflict: false, shift: null, predictionConflict: null };
  if (ipo.is_spac || ipo.first_close != null) return null;
  if (ipo.inst_competition == null) return { kind: 'wait', title: '기관 수요예측 결과가 아직 없어요', gauge: null, trust: demandDates(ipo), conflict: false, shift: null, predictionConflict: null };
  const p = ipo.prediction || {};
  // The detail box follows the list badge when the warning comes only from the model.
  const warning = declineWarning(ipo);
  const shift = judgmentShift(ipo, warning);
  if (warning) {
    const strong = warning === 'strong';
    return { kind: 'warn', title: strong ? '강한 하락 경고' : '하락 경고', gauge: probabilityGauge(ipo), trust: trustText(p.open_down || p.prob || {}, strong), conflict: false, shift, predictionConflict: predictionConflict(p) };
  }
  // no warning: the risk signals are not the reason for anything here, only counted
  const risks = riskCount(ipo);
  const gauge = probabilityGauge(ipo);
  const conflict = !!p.conflict;
  if (risks >= CAUTION_FLAGS) {
    return { kind: 'caution', title: `하락 경고 아님 · 위험\u00a0신호\u00a0${risks}개`, gauge, trust: null, conflict, shift, predictionConflict: null };
  }
  return { kind: 'ok', title: '하락 경고 없음', gauge, trust: null, conflict, shift, predictionConflict: null };
}

export function patternSummary(patterns = []) {
  if (!patterns.length) return null;
  const risks = patterns.filter(p => p.kind === 'risk');
  const safes = patterns.filter(p => p.kind === 'safe');
  const rates = risks.map(p => p.close_down).filter(rate => rate != null);
  const close = rates.length ? ` · 최대 ${(Math.max(...rates) * 100).toFixed(0)}%가 공모가 아래 마감` : '';
  const rows = [...risks, ...safes].map(p => {
    const closed = p.close_down == null ? '-' : `${p.n}개 중 ${Math.round(p.close_down * p.n)}개 공모가 아래 마감`;
    const open = p.phase === 'post' && p.open_down != null ? ` · 시초가 아래 ${Math.round(p.open_down * p.n)}개` : '';
    return { label: p.label, text: closed + open, kind: p.kind };
  });
  return { title: `과거 패턴 ${patterns.length}개${close}`, rows };
}

export function predictionRangeLabel(coverage) {
  if (!Number.isFinite(coverage) || coverage < 0 || coverage > 1) return '예상 범위';
  const hits = Math.round(coverage * 10);
  const approx = hits / 10 === coverage ? '' : '약 ';
  return `예상 범위 (과거 10번 중 ${approx}${hits}번 이 안에 들어왔어요)`;
}

export function splitSimilarStocks(items = []) {
  return { first: items.slice(0, 5), more: items.slice(5) };
}

// What "similar" means for the similar past IPOs: the model's own chosen inputs (ipo.prediction.features, the keys of
// ipo/predict.py FEATURES), compared one by one after scaling, closest first. A key this app does not know is left out
// rather than guessed. Competition among institutions is named when it is NOT one of the inputs, because it is the number
// people most expect to be matched.
const FEATURE_LABELS = {
  comp: '기관 경쟁률', lockup: '의무보유확약 비율', price_pos: '공모가 위치', below_band: '하단 미만 신청 비율',
  float: '유통가능물량', mood: '최근 시장 분위기', heat: '최근 시장 열기', offer_amt: '공모금액', kospi: '코스피 여부',
  bio: '바이오 여부', old_share: '구주매출 비율', loss: '적자 여부', revenue: '매출액', mcap: '시가총액(공모가 기준)',
  offer_ratio: '시가총액 대비 공모금액', psr: '시가총액 대비 매출', inst_count: '기관 참여 수',
};

export function similarBasis(prediction, count) {
  const features = Array.isArray((prediction || {}).features) ? prediction.features : [];
  const labels = features.map(key => FEATURE_LABELS[key]).filter(Boolean);
  if (!labels.length) return null;
  const picked = Number.isFinite(count) ? `${count}개를` : '가장 가까운 종목을';
  const missing = features.includes('comp') ? '' : ' 기관 경쟁률은 비교에 쓰지 않아요.';
  return {
    basis: `고른 기준: ${labels.join(', ')}`,
    note: `최근 상장 종목 중에서 이 값들의 차이를 같은 비중으로 합쳐 가까운 순서로 ${picked} 골랐어요.${missing}`,
  };
}

// Use the same 10-share assumption in the list and detail.
export function minimumDeposit(ipo) {
  const unit = ipo.final_price || ipo.band_high;
  return unit && ipo.retail_deposit_pct != null ? `${fmtN(Math.round(10 * unit * ipo.retail_deposit_pct / 100))}원` : null;
}

// The four numbers needed to subscribe (stocks not yet listed). today: true marks the sub text for the "today" colour.
export function factGrid(ipo, todayIso) {
  const band = ipo.band_low && ipo.band_high
    ? (ipo.band_low === ipo.band_high ? `${fmtN(ipo.band_low)}원` : `${fmtN(ipo.band_low)}~${fmtN(ipo.band_high)}원`) : null;
  const price = ipo.final_price
    ? { k: '공모가', v: `${fmtN(ipo.final_price)}원`, s: band ? `희망 ${band}` : '', unknown: false, today: false }
    : band ? { k: '공모가', v: band, s: '확정 전', unknown: false, today: false }
      : { k: '공모가', v: UNKNOWN, s: '', unknown: true, today: false };

  const minimum = minimumDeposit(ipo);
  const deposit = { k: '최소 증거금', v: minimum || UNKNOWN, unknown: !minimum, today: false, tip: 'deposit',
    s: minimum ? `10주 기준, 증거금 ${ipo.retail_deposit_pct}%${ipo.final_price ? '' : ', 희망 상단 기준'}` : '' };

  const ds = dayStatus(ipo, todayIso);
  let sub = '예정';
  if (ipo.withdrawn) sub = '철회됨';
  else if (ds) sub = ds;
  else if (ipo.sub_end && ipo.sub_end < todayIso) sub = '청약 마감';
  else if (ipo.sub_start && ipo.sub_start <= todayIso) sub = '청약 중';
  const period = ipo.sub_start && ipo.sub_end ? `${monthDay(ipo.sub_start)}~${monthDay(ipo.sub_end)}` : null;
  const subscription = { k: '청약', v: period || UNKNOWN, s: period ? sub : '', unknown: !period, today: !!ds };

  // The refund is money back from the subscription, so its day belongs to that cell, on a line of its own.
  if (!ipo.withdrawn) subscription.extra = ipo.refund_date ? `환불 ${monthDay(ipo.refund_date)}` : '환불일 확인 불가';

  const listing = { k: '상장', v: ipo.listing_date ? monthDay(ipo.listing_date) : '미정', s: '', unknown: !ipo.listing_date, today: false };
  // A withdrawn offering has nothing to pay, list or refund by the old schedule.
  return ipo.withdrawn ? [price, subscription] : [price, deposit, subscription, listing];
}

// A listed stock: the result instead of the verdict (price, open, first close with their changes, listing day).
export function resultGrid(ipo) {
  const base = ipo.final_price;
  const priceCell = (k, p, s) => validPrice(p) ? { k, v: `${fmtN(p)}원`, s } : { k, v: UNKNOWN, s, unknown: true };
  const change = p => {
    const r = priceChange(p, base);
    return r == null ? UNKNOWN_RETURN : `${r >= 0 ? '+' : ''}${r.toFixed(0)}%`;
  };
  const cells = [priceCell('공모가', base, '')];
  if (ipo.open_price != null) cells.push({ ...priceCell('시초가', ipo.open_price, change(ipo.open_price)), tip: 'open_price' });
  cells.push(priceCell('첫날 종가', ipo.first_close, change(ipo.first_close)));
  if (ipo.listing_date) cells.push({ k: '상장일', v: monthDay(ipo.listing_date), s: '' });
  return cells;
}


// ---- Today strip, folded past weeks ----
const addDays = (iso, n) => new Date(Date.parse(`${iso}T00:00:00Z`) + n * 86400000).toISOString().slice(0, 10);

// The rows under the title: what is on today and my next listing day (with a decline-warning count in red). Independent of the month shown.
// A row is {k, v, sub, risk, more, no, muted} (`risk`: the sub text is a warning, drawn red): `no` is the stock the row opens (null: not a button). Withdrawn stocks are left out.
export function todayStrip(ipos, applied, todayIso) {
  const live = ipos.filter(i => !i.withdrawn);
  const rows = [];

  const todayRank = i => {
    if (i.first_close != null) return 0;
    if (i.listing_date === todayIso) return 3;
    if (i.sub_end === todayIso && i.sub_start && i.sub_start <= todayIso) return 2;
    if (i.sub_start === todayIso) return 1;
    return 0;
  };
  const SUB = { 3: '상장', 2: '청약 마감', 1: '청약 시작' };
  const todays = live.filter(i => todayRank(i) > 0)
    .sort((a, b) => todayRank(b) - todayRank(a) || a.no - b.no);
  if (todays.length) {
    rows.push({ k: '오늘', v: todays[0].name, sub: SUB[todayRank(todays[0])], risk: false, more: todays.length > 1 ? `외 ${todays.length - 1}건` : '', no: todays[0].no, muted: false });
  }

  const waiting = live.filter(i => applied.has(i.no) && i.first_close == null);
  const dated = waiting.filter(i => i.listing_date && i.listing_date >= todayIso)
    .sort((a, b) => a.listing_date.localeCompare(b.listing_date) || a.no - b.no);
  const risky = dated.filter(i => badgeInfo(i).tone === 'risk').length;
  // No applied stock: no row (the list's first group already says what is coming).
  if (!waiting.length) return rows;
  if (!dated.length) rows.push({ k: '내 상장일', v: '상장일 미정', sub: '', risk: false, more: '', no: waiting[0].no, muted: true });
  else rows.push({ k: '내 상장일', v: `${monthDay(dated[0].listing_date)} ${dated[0].name}`, sub: risky ? `⚠ 하락 경고 ${risky}건` : '', risk: risky > 0,
    more: dated.length > 1 ? `외 ${dated.length - 1}건` : '', no: dated[0].no, muted: false });
  return rows;
}

// The weeks of the shown month that are over (their last real day is before today): folded into one line. Only for the month
// that contains today. Returns how many weeks and the date range they cover.
export function pastWeeks(weeks, todayIso, year, month) {
  const none = { count: 0, from: null, to: null };
  if (todayIso.slice(0, 7) !== `${year}-${pad(month)}`) return none;
  const over = [];
  for (const week of weeks) {
    const real = week.filter(Boolean);
    if (!real.length || real[real.length - 1] >= todayIso) break;
    over.push(real);
  }
  if (!over.length) return none;
  return { count: over.length, from: over[0][0], to: over[over.length - 1].slice(-1)[0] };
}

// The current month shows this week and the next one; the weeks after them fold into one line. Counts the subscriptions that
// start there (one already on screen that runs into it is not new) and my listing days. Nothing there: nothing folds.
export function laterWeeks(weeks, bars, marks, todayIso, year, month) {
  const none = { fromIndex: weeks.length, from: null, to: null, count: 0, mine: 0 };
  if (todayIso.slice(0, 7) !== `${year}-${pad(month)}`) return none;
  const fromIndex = weeks.findIndex(week => week.includes(todayIso)) + 2;
  const days = weeks.slice(fromIndex).flat().filter(Boolean);
  if (!days.length) return none;
  const from = days[0], to = days[days.length - 1];
  const count = new Set(bars.filter(b => b.start >= from && b.start <= to).map(b => b.no)).size;
  const mine = countMarksIn(marks, from, to);
  return count || mine ? { fromIndex, from, to, count, mine } : none;
}

// How many different calendar bars touch a date range (for the "지난 청약 N건" line).
export function countBarsIn(bars, from, to) {
  return bars.filter(b => b.start <= to && b.end >= from).length;
}

// ---- App push notifications (FCM topic) ----
// The panel on the record screen: only the notification permission matters (the app subscribes to the topic by itself).
// perm: the plugin's `receive` permission ('granted', 'denied', 'prompt' ...) or null while not known yet (no panel).
export function pushPanelState(perm) {
  if (perm == null) return null;
  if (perm !== 'granted') return { status: 'off', text: '알림 권한이 꺼져 있어요. 휴대폰 설정에서 공모주 달력 알림을 켜 주세요' };
  return { status: 'on', text: '공모주 알림을 받고 있어요' };
}

// The stock a push opens: the push carries the site link ".../#<no>" in data.url. Anything else: null.
export function pushTargetNo(url) {
  const m = /#(\d+)$/.exec(String(url || '').trim());
  return m ? Number(m[1]) : null;
}

// How many of my listing marks (see listingMarks) fall in a date range: shown on the folded past-weeks line.
export function countMarksIn(marks, from, to) {
  return marks.filter(m => m.date >= from && m.date <= to).length;
}
