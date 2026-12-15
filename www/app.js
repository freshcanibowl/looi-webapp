/* $Looi Care & Rewards PWA client — synthetic only */
let token = sessionStorage.getItem('looi-token') || '';
const el = id => document.getElementById(id);

async function req(path, data) {
  const r = await fetch(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + token },
    body: JSON.stringify(data)
  });
  const j = await r.json().catch(() => ({ detail: 'bad response' }));
  if (!r.ok) throw new Error(j.detail || 'Denied');
  return j;
}
function show(v) { el('result').textContent = typeof v === 'string' ? v : JSON.stringify(v, null, 2); }
function busy(on) {
  el('result').textContent = on ? 'Working…' : el('result').textContent;
}

function money(m) { return 'RM ' + (m / 100).toFixed(2); }

function renderBenefits(v) {
  el('sec-benefits').hidden = false;
  const cells = [];
  for (const g of v.grants || []) {
    cells.push(`<div class="cell"><div class="num">${money(g.available_minor)}</div>
      <div class="lbl">Care available<br>${money(g.used_minor)} used · ${money(g.reserved_minor)} held</div></div>`);
  }
  for (const r of v.rewards || []) {
    cells.push(`<div class="cell"><div class="num">${r.available_points}</div>
      <div class="lbl">Reward points<br>${r.used_points} used · ${r.reserved_points} held</div></div>`);
  }
  for (const r of v.reservations || []) {
    const cls = r.status === 'SETTLED' ? 'ok' : (r.status === 'REVIEW_REQUIRED' ? 'bad' : 'hold');
    cells.push(`<div class="cell" style="flex-basis:100%"><span class="tag ${cls}">${r.status}</span>
      <div class="lbl">${r.id} · ${money(r.minor)}</div></div>`);
  }
  el('balances').innerHTML = cells.join('') || '<small>No benefits yet.</small>';
  const prot = v.protection || [];
  el('protection').innerHTML = prot.length
    ? prot.map(p => `<p><span class="tag bad">REVIEW</span> <small>${p.id} — ${p.reason}</small></p>`).join('')
    : '';
}

el('login').onclick = async () => {
  try {
    const j = await req('/login', { id: el('uid').value.trim(), password: el('pw').value });
    token = j.token; sessionStorage.setItem('looi-token', token);
    el('identity').textContent = 'Signed in as ' + el('uid').value.trim();
    el('pw').value = '';
    await refresh();
  } catch (e) {
    token = ''; el('identity').textContent = e.message;
  }
};
el('logout').onclick = async () => {
  try { await req('/api/logout', { synthetic: true }); } catch (e) {}
  token = ''; sessionStorage.removeItem('looi-token');
  el('identity').textContent = 'Signed out';
  el('sec-benefits').hidden = true; show('Ready.');
};
async function refresh() {
  try { renderBenefits(await req('/api/social_member_view', { synthetic: true })); }
  catch (e) { show(e.message); }
}
el('view').onclick = refresh;
el('act-reserve').onclick = async () => {
  try {
    const v = await req('/api/social_reserve', {
      synthetic: true, id: 'res-' + Date.now(),
      service: 'care-v1-service', eligibility: 'care-v1-eligible', grant_id: 'care-grant'
    });
    show(v); await refresh();
  } catch (e) { show(e.message); }
};
el('act-impact').onclick = async () => {
  try { show(await req('/api/social_impact', { synthetic: true, program: 'care-v1' })); }
  catch (e) { show(e.message); }
};
el('send').onclick = async () => {
  busy(true);
  try {
    show(await req('/api/' + encodeURIComponent(el('action').value.trim()), JSON.parse(el('payload').value)));
  } catch (e) { show(e.message); }
};

/* offline badge */
function upd() { el('offline-badge').hidden = navigator.onLine; }
addEventListener('online', upd); addEventListener('offline', upd); upd();

/* PWA service worker */
if ('serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js').catch(() => {});

if (token) { el('identity').textContent = 'Session restored'; refresh(); }
