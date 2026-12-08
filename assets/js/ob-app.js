/* Order Block app shell — sidebar, routing, Home dashboard, Trading Journal, Settings, new-pick alerts.
   Loaded after orderblock.html's main script, which exposes window.OB. */
(function(){
'use strict';
var OB = window.OB; if (!OB) return;
var $ = function(id){ return document.getElementById(id); };
var esc = OB.esc, G = OB.G, R = OB.R;
var GOLD = '#f3d576';

// ---------------------------------------------------------------- storage + prefs
var LS = {
  get: function(k, d){ try { var v = localStorage.getItem(k); return v == null ? d : JSON.parse(v); } catch(e) { return d; } },
  set: function(k, v){ try { localStorage.setItem(k, JSON.stringify(v)); } catch(e) {} }
};
var PREF = Object.assign({avatar: 0, name: '', phone: '', open: 'home', sound: false, visual: true, compact: false, mini: false}, LS.get('ob_prefs', {}));
function savePrefs(){ LS.set('ob_prefs', PREF); }

var AVS = [['▲','#10b981','#065f46'],['◆','#f43f5e','#881337'],['★','#8b5cf6','#4c1d95'],['⚡','#f59e0b','#92400e'],['☾','#6366f1','#312e81'],['☀','#fb923c','#9a3412'],
  ['✦','#ec4899','#831843'],['♞','#14b8a6','#134e4a'],['⬢','#3b82f6','#1e3a8a'],['◎','#ef4444','#7f1d1d'],['∞','#a855f7','#581c87'],['Ω','#0ea5e9','#0c4a6e'],
  ['λ','#84cc16','#365314'],['∑','#eab308','#713f12'],['π','#06b6d4','#164e63'],['⚑','#f97316','#7c2d12'],['☘','#22c55e','#14532d'],['❖','#d946ef','#701a75'],
  ['✪','#64748b','#1e293b'],['☂','#38bdf8','#075985'],['♜','#a3a3a3','#262626'],['✈','#2dd4bf','#115e59'],['◐','#facc15','#854d0e'],['⌘','#c084fc','#6b21a8']];
function avHTML(i, letter){ var a = AVS[(i | 0) % AVS.length]; return {bg: 'linear-gradient(135deg,' + a[1] + ',' + a[2] + ')', ch: letter || a[0]}; }
function paintAv(el, i){ if (!el) return; var a = avHTML(i); el.style.background = a.bg; el.textContent = a.ch; }

// ---------------------------------------------------------------- money formatting
function inr(n, sign){
  var neg = n < 0, a = Math.abs(n), s;
  if (PREF.compact && a >= 1000) {
    s = a >= 1e7 ? (a / 1e7).toFixed(2).replace(/\.?0+$/, '') + 'Cr' : a >= 1e5 ? (a / 1e5).toFixed(2).replace(/\.?0+$/, '') + 'L' : (a / 1e3).toFixed(1).replace(/\.0$/, '') + 'K';
  } else s = Math.round(a).toLocaleString('en-IN');
  return (neg ? '−' : sign && n > 0 ? '+' : '') + '₹' + s;
}
function cls(n){ return n >= 0 ? 'up' : 'dn'; }

// ---------------------------------------------------------------- routing + sidebar
var NAV = ['home', 'flow', 'journal', 'settings'];
function go(v){ OB.setView(v); window.scrollTo(0, 0); }
function viewFromHash(){ var h = (location.hash || '').slice(1).toLowerCase(); return ['home', 'flow', 'sec', 'journal', 'settings'].indexOf(h) > -1 ? h : null; }
window.addEventListener('hashchange', function(){ var v = viewFromHash(); if (v && v !== OB.VIEW) go(v); });
document.querySelectorAll('[data-nav]').forEach(function(a){
  a.addEventListener('click', function(e){ e.preventDefault(); go(a.dataset.nav); });
});
$('side-col').onclick = function(){ PREF.mini = !PREF.mini; savePrefs(); document.body.classList.toggle('side-mini', PREF.mini); setTimeout(function(){ window.dispatchEvent(new Event('resize')); }, 200); };
document.body.classList.toggle('side-mini', !!PREF.mini);
$('side-acc').onclick = function(){
  if (OB.isMember()) { go('flow'); return; }
  go('flow');
  var lb = $('lockbox'); if (lb) { lb.scrollIntoView({block: 'center'}); lb.animate && lb.animate([{boxShadow: '0 0 0 0 rgba(243,213,118,0)'}, {boxShadow: '0 0 0 3px #f3d576'}, {boxShadow: '0 0 0 0 rgba(243,213,118,0)'}], {duration: 900, iterations: 2}); }
};

function markNav(v){
  var nv = v === 'sec' ? 'flow' : v;
  document.querySelectorAll('[data-nav]').forEach(function(a){ a.classList.toggle('on', a.dataset.nav === nv); });
}
function displayName(){
  var u = OB.user();
  return (PREF.name || (u && u.displayName) || '').trim().split(' ')[0] || (u ? (u.email || '').split('@')[0] : 'Guest');
}
var lastSig = '';
function sideStatus(){
  var u = OB.user(), mem = OB.isMember(), open = OB.istOpen();
  var sig = [u && u.uid, mem, open, PREF.avatar, PREF.name].join('|');
  document.body.classList.toggle('ob-locked', !mem);
  ['side-mkt', 'h-mkt'].forEach(function(id){ var c = $(id); if (!c) return; c.classList.toggle('open', open); c.querySelector('b').textContent = open ? 'Market open' : 'Market closed'; });
  if (sig === lastSig) return; lastSig = sig;
  var acc = $('side-acc');
  acc.classList.toggle('ok', mem);
  $('acc-t').textContent = mem ? 'Live access' : 'Access Locked';
  $('acc-s').textContent = mem ? 'All tools unlocked' : (u ? 'Request access to unlock' : 'Sign in & request access');
  $('side-name').textContent = u ? displayName() : 'Guest';
  $('side-role').textContent = u ? (mem ? 'Member' : 'Signed in · locked') : 'Guest access';
  paintAv($('side-av'), PREF.avatar);
  if (OB.VIEW === 'journal') J.start();
  if (OB.VIEW === 'settings') S.render();
  if (OB.VIEW === 'home' && OB.D) home();
}
setInterval(sideStatus, 1500);

// ---------------------------------------------------------------- HOME
function home(){
  var D = OB.D; if (!D) return;
  var hr = new Date(Date.now() + (330 + new Date().getTimezoneOffset()) * 60000).getHours();
  var hi = hr < 12 ? 'Good morning' : hr < 17 ? 'Good afternoon' : 'Good evening';
  var u = OB.user();
  $('h-hello').innerHTML = esc(hi + (u ? ', ' + displayName() : '')) + '<small>' + new Date().toLocaleDateString('en-IN', {timeZone: 'Asia/Kolkata', weekday: 'long', day: 'numeric', month: 'long'}) + '</small>';
  $('h-asof').textContent = ' · AS OF ' + new Date(D.updated).toLocaleTimeString('en-IN', {timeZone: 'Asia/Kolkata', hour: '2-digit', minute: '2-digit', hour12: false});
  depthChart(D);
  // top cards with mini chart + order-block line
  function list(side){
    var ks = ((D.picks || {})[side] || []).slice();
    (D.board[side] || []).forEach(function(k){ if (ks.length < 3 && ks.indexOf(k) < 0) ks.push(k); });
    return ks.slice(0, 3).map(function(k, i){
      var s = D.stocks[k];
      return '<div class="tcard ' + (side === 'bullish' ? 'bull' : 'bear') + '" data-k="' + esc(k) + '"><div><div class="tn"><em>' + OB.two(i + 1) + '</em><b>' + OB.nm(k) + '</b></div><small>' + esc(OB.short(s.sector)) + ' · ' + esc((s.buildup || '').replace(/_/g, ' ')) + '</small><div class="tv ' + cls(s.pChange) + '">' + OB.pc(s.pChange) + '</div></div><canvas data-k="' + esc(k) + '"></canvas></div>';
    }).join('') || '<div class="jempty">—</div>';
  }
  $('h-bull').innerHTML = list('bullish'); $('h-bear').innerHTML = list('bearish');
  document.querySelectorAll('#home .tcard').forEach(function(c){ c.onclick = function(){ OB.openDetail(c.dataset.k); }; });
  document.querySelectorAll('#home .tcard canvas').forEach(function(cv){ miniChart(cv, D.stocks[cv.dataset.k]); });
  // journal + learning + quick actions
  homeJournal();
  var done = LS.get('ob_learn_done', 0), tot = 12;
  $('h-learn').innerHTML = '<div class="hlearn"><h4>LEARNING <a href="courses.html">ALL COURSES →</a></h4><div style="font-size:17px;font-weight:800">Order Block — basics se live trade tak</div>' +
    '<div class="bar"><i style="width:' + Math.round(done / tot * 100) + '%"></i></div><div class="sub">' + done + '/' + tot + ' lessons</div>' +
    '<ul><li>Order block kya hota hai <small>01</small></li><li>Liquidity aur stop hunt <small>02</small></li><li>Entry, stop-loss, R:R <small>03</small></li></ul>' +
    '<a class="hbtn" href="courses.html">▶ Start learning</a></div>';
  $('h-q').innerHTML = [
    ['＋', 'rgba(212,175,55,.15)', GOLD, 'Log a trade', 'Journal mein add karo', 'log'],
    ['▦', 'rgba(57,255,122,.12)', G, 'Open board', 'Live F&O flow', 'flow'],
    ['▶', 'rgba(59,130,246,.14)', '#7fb0ff', 'Browse lessons', 'All courses', 'courses'],
    ['⚙', 'rgba(255,255,255,.07)', '#cfd6d2', 'Settings', 'Profile, alerts', 'settings']
  ].map(function(q){ return '<a data-q="' + q[5] + '"><span class="qi" style="background:' + q[1] + ';color:' + q[2] + '">' + q[0] + '</span><span style="min-width:0"><b>' + q[3] + '</b><small>' + q[4] + '</small></span></a>'; }).join('');
  document.querySelectorAll('#h-q a').forEach(function(a){ a.onclick = function(){
    var q = a.dataset.q;
    if (q === 'log') { go('journal'); setTimeout(function(){ J.add(); }, 50); }
    else if (q === 'courses') location.href = 'courses.html';
    else go(q);
  }; });
  // sectors now
  var secs = D.sectors.filter(function(x){ return x.name !== 'Others'; });
  function srow(sc, i){
    var lead = sc.avg >= 0 ? sc.top : sc.bottom, ls = lead && D.stocks[lead];
    return '<div class="secrow"><span class="n">' + OB.two(i) + '</span><div><b>' + esc(OB.short(sc.name)) + '</b><small>' + sc.adv + '/' + sc.count + ' up</small></div><b class="' + cls(sc.avg) + '">' + OB.pc(sc.avg) + '</b><div style="text-align:right">' + (ls ? OB.nm(lead) + ' <span class="' + cls(ls.pChange) + '">' + OB.pc(ls.pChange) + '</span>' : '') + '</div></div>';
  }
  $('h-strong').innerHTML = secs.slice(0, 3).map(function(sc, i){ return srow(sc, i + 1); }).join('');
  $('h-weak').innerHTML = secs.slice(-3).reverse().map(function(sc, i){ return srow(sc, secs.length - i); }).join('');
  sectorChart(secs);
}
document.querySelectorAll('#home [data-go]').forEach(function(a){ a.onclick = function(){ go(a.dataset.go); }; });

function depthChart(D){
  var cv = $('h-depthc'); if (!cv) return;
  var g = OB.fit(cv), x = g.x, w = g.w, h = g.h; x.clearRect(0, 0, w, h);
  var dp = D.depth || {edges: [1, 2, 3, 4, 5], up: [], down: []}, e = dp.edges, n = e.length + 1;
  var up = [], dn = [];
  for (var i = 0; i < n; i++) { up.push((dp.up || [])[i] || 0); dn.push((dp.down || [])[i] || 0); }
  // left: +5%+ ... +0-1% | center | −0-1% ... −5%+
  var pts = [], tot = Object.keys(D.stocks).length || 1;
  function bl(i){ return i === n - 1 ? e[e.length - 1] + '%+' : (i ? e[i - 1] : 0) + '–' + e[i] + '%'; }
  for (i = n - 1; i >= 0; i--) pts.push({v: up[i], c: G, lab: '+' + bl(i)});
  for (i = 0; i < n; i++) pts.push({v: dn[i], c: R, lab: '−' + bl(i)});
  var mx = Math.max.apply(null, pts.map(function(p){ return p.v; }).concat([1]));
  var L = 14, Rr = w - 14, top = 38, bot = h - 22, cx = (L + Rr) / 2, step = (Rr - L) / (pts.length - 1);
  pts.forEach(function(p, j){ p.x = L + j * step; p.y = bot - Math.sqrt(p.v / mx) * (bot - top); });
  function area(a, b, col){
    var gr = x.createLinearGradient(0, top, 0, bot); gr.addColorStop(0, col === G ? 'rgba(57,255,122,.32)' : 'rgba(255,59,92,.32)'); gr.addColorStop(1, 'rgba(0,0,0,0)');
    x.beginPath(); x.moveTo(pts[a].x, bot);
    for (var k = a; k <= b; k++) x.lineTo(pts[k].x, pts[k].y);
    x.lineTo(pts[b].x, bot); x.closePath(); x.fillStyle = gr; x.fill();
    x.beginPath(); for (k = a; k <= b; k++) k === a ? x.moveTo(pts[k].x, pts[k].y) : x.lineTo(pts[k].x, pts[k].y);
    x.strokeStyle = col; x.lineWidth = 2; x.shadowColor = col; x.shadowBlur = 8; x.stroke(); x.shadowBlur = 0;
  }
  area(0, n - 1, G); area(n, pts.length - 1, R);
  // bars behind the curve near the center (density)
  x.strokeStyle = 'rgba(255,255,255,.5)'; x.setLineDash([3, 4]); x.beginPath(); x.moveTo(cx, top - 14); x.lineTo(cx, bot); x.stroke(); x.setLineDash([]);
  x.font = '600 9.5px JetBrains Mono, monospace'; x.textAlign = 'center';
  var thin = step < 46;
  pts.forEach(function(p, j){
    x.fillStyle = p.c; x.beginPath(); x.arc(p.x, p.y, 3.6, 0, 6.2832); x.fill();
    x.fillStyle = '#050607'; x.beginPath(); x.arc(p.x, p.y, 1.6, 0, 6.2832); x.fill();
    x.fillStyle = '#e8ece9'; x.fillText(p.v, p.x, p.y - 9);
    if (!thin || j === 0 || j === pts.length - 1 || j === n - 1 || j === n) { x.fillStyle = '#5d6762'; x.fillText(thin ? p.lab.replace(/^([+−])0–/, '$1') : p.lab, p.x, h - 6); }
  });
  var bp = Math.round(D.bull_count / tot * 100), bq = Math.round(D.bear_count / tot * 100);
  x.font = '800 12px JetBrains Mono, monospace';
  x.textAlign = 'right'; x.fillStyle = G; x.fillText('BULLISH ' + D.bull_count + ' · ' + bp + '%', cx - 12, top - 18);
  x.textAlign = 'left'; x.fillStyle = R; x.fillText(D.bear_count + ' · ' + bq + '% BEARISH', cx + 12, top - 18);
  x.textAlign = 'left';
}

function miniChart(cv, s){
  if (!s) return;
  var g = OB.fit(cv), x = g.x, w = g.w, h = g.h, p = s.path || []; x.clearRect(0, 0, w, h);
  if (p.length < 2) return;
  var up = s.pChange >= 0, col = up ? G : R, ob = null;
  // order-block zone as % from previous close
  var st = s.setup || {}, z = st.zone_lo != null ? (st.zone_lo + st.zone_hi) / 2 : null;
  if (z && s.price) { var prev = s.price / (1 + s.pChange / 100); ob = (z / prev - 1) * 100; }
  var vals = p.concat(ob != null ? [ob] : []), lo = Math.min.apply(null, vals), hi = Math.max.apply(null, vals), pad = (hi - lo) * 0.15 || 0.2;
  function Y(v){ return 4 + (hi + pad - v) / (hi - lo + 2 * pad) * (h - 8); }
  function X(i){ return 4 + i / (p.length - 1) * (w - 14); }
  if (ob != null && !OB.PV()) {
    x.strokeStyle = 'rgba(243,213,118,.7)'; x.setLineDash([3, 3]); x.beginPath(); x.moveTo(4, Y(ob)); x.lineTo(w - 4, Y(ob)); x.stroke(); x.setLineDash([]);
    x.font = '700 8.5px JetBrains Mono, monospace'; x.fillStyle = GOLD; x.fillText('OB', w - 22, Y(ob) - 3);
  }
  x.beginPath(); p.forEach(function(v, i){ i ? x.lineTo(X(i), Y(v)) : x.moveTo(X(i), Y(v)); });
  x.strokeStyle = col; x.lineWidth = 1.5; x.shadowColor = col; x.shadowBlur = 6; x.stroke(); x.shadowBlur = 0;
  x.lineTo(X(p.length - 1), h); x.lineTo(X(0), h); x.closePath();
  var gr = x.createLinearGradient(0, 0, 0, h); gr.addColorStop(0, up ? 'rgba(57,255,122,.2)' : 'rgba(255,59,92,.2)'); gr.addColorStop(1, 'rgba(0,0,0,0)'); x.fillStyle = gr; x.fill();
  x.fillStyle = col; x.beginPath(); x.arc(X(p.length - 1), Y(p[p.length - 1]), 2.6, 0, 6.2832); x.fill();
}

function sectorChart(secs){
  var cv = $('h-secc'); if (!cv) return;
  var g = OB.fit(cv), x = g.x, w = g.w, h = g.h; x.clearRect(0, 0, w, h);
  var all = []; secs.forEach(function(s){ all = all.concat(s.path || []); });
  if (!all.length) return;
  var lo = Math.min.apply(null, all.concat([-0.3])), hi = Math.max.apply(null, all.concat([0.3])), pad = (hi - lo) * 0.08;
  var L = 14, Rr = w - 128, top = 14, bot = h - 14;
  function Y(v){ return top + (hi + pad - v) / (hi - lo + 2 * pad) * (bot - top); }
  x.strokeStyle = 'rgba(255,255,255,.35)'; x.setLineDash([3, 4]); x.beginPath(); x.moveTo(L, Y(0)); x.lineTo(Rr, Y(0)); x.stroke(); x.setLineDash([]);
  var hl = secs.slice(0, 3).concat(secs.slice(-3));
  secs.forEach(function(s){
    var p = s.path || []; if (p.length < 2) return;
    var on = hl.indexOf(s) > -1, up = s.avg >= 0;
    x.beginPath(); p.forEach(function(v, i){ var X = L + i / (p.length - 1) * (Rr - L); i ? x.lineTo(X, Y(v)) : x.moveTo(X, Y(v)); });
    x.strokeStyle = on ? (up ? G : R) : up ? 'rgba(57,255,122,.16)' : 'rgba(255,59,92,.16)'; x.lineWidth = on ? 1.6 : 1;
    if (on) { x.shadowColor = up ? G : R; x.shadowBlur = 6; } x.stroke(); x.shadowBlur = 0;
  });
  // right-side labels for highlighted sectors (spread so they don't overlap)
  var labs = hl.map(function(s){ var p = s.path || [0]; return {s: s, y: Y(p[p.length - 1])}; }).sort(function(a, b){ return a.y - b.y; });
  for (var i = 1; i < labs.length; i++) if (labs[i].y - labs[i - 1].y < 15) labs[i].y = labs[i - 1].y + 15;
  x.font = '700 9.5px JetBrains Mono, monospace';
  labs.forEach(function(l){
    var up = l.s.avg >= 0;
    x.fillStyle = up ? 'rgba(57,255,122,.14)' : 'rgba(255,59,92,.14)'; x.fillRect(Rr + 6, l.y - 7, 118, 14);
    x.fillStyle = up ? G : R; x.fillRect(Rr + 6, l.y - 7, 2, 14);
    x.fillText(OB.short(l.s.name).slice(0, 10), Rr + 12, l.y + 3.5);
    x.textAlign = 'right'; x.fillText(OB.pc(l.s.avg), Rr + 120, l.y + 3.5); x.textAlign = 'left';
  });
}

function homeJournal(){
  var el = $('h-jr'); if (!el) return;
  var tr = J.list().filter(function(t){ return t.d.slice(0, 7) === today().slice(0, 7); });
  if (J.mode === 'sample' || !tr.length) {
    el.innerHTML = '<div class="hjr"><h4>TRADING JOURNAL <a data-j="1">OPEN →</a></h4><div style="font-size:17px;font-weight:800">' + (J.mode === 'sample' ? 'Apna trading journal shuru karo' : 'Is mahine ka pehla trade log karo') + '</div>' +
      '<div class="sub" style="margin-top:6px">Mahine ka P&amp;L, win rate aur equity curve yahan dikhega.</div><a class="hbtn" data-j="2">＋ Log a trade</a></div>';
  } else {
    var st = J.stats(tr), net = st.net;
    el.innerHTML = '<div class="hjr"><h4>TRADING JOURNAL · THIS MONTH <a data-j="1">OPEN →</a></h4><div class="big ' + cls(net) + '">' + inr(net, true) + '</div>' +
      '<div class="kpis"><div><b>' + tr.length + '</b>trades</div><div><b>' + Math.round(st.winRate) + '%</b>win rate</div><div><b>' + (isFinite(st.pf) ? st.pf.toFixed(2) : '∞') + '</b>profit factor</div></div><canvas id="h-jc"></canvas></div>';
    var cv = $('h-jc'), g = OB.fit(cv), x = g.x, w = g.w, h = g.h, eq = st.equity;
    var lo = Math.min.apply(null, eq.concat([0])), hi = Math.max.apply(null, eq.concat([0])), pad = (hi - lo) * 0.1 || 1;
    function Y(v){ return (hi + pad - v) / (hi - lo + 2 * pad) * h; }
    x.beginPath(); eq.forEach(function(v, i){ var X = eq.length > 1 ? i / (eq.length - 1) * w : w / 2; i ? x.lineTo(X, Y(v)) : x.moveTo(X, Y(v)); });
    x.strokeStyle = net >= 0 ? G : R; x.lineWidth = 1.8; x.stroke();
  }
  el.querySelectorAll('[data-j]').forEach(function(a){ a.onclick = function(){ go('journal'); if (a.dataset.j === '2') setTimeout(function(){ J.add(); }, 50); }; });
}

// ---------------------------------------------------------------- dates
function ist(d){ return new Date((d ? d.getTime() : Date.now()) + (330 + new Date().getTimezoneOffset()) * 60000); }
function ymd(d){ return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0'); }
function today(){ return ymd(ist()); }
function parseD(s){ var a = s.split('-'); return new Date(+a[0], +a[1] - 1, +a[2]); }
var MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
function fmtD(s){ var d = parseD(s); return d.getDate() + ' ' + MON[d.getMonth()]; }

// ---------------------------------------------------------------- TRADING JOURNAL
var SETUPS = [['Order Block', '#8b7cf6'], ['Breakout', '#38bdf8'], ['Pullback', '#2dd4bf'], ['Reversal', '#f59e0b'], ['Other', '#94a3b8']];
var MISTAKES = ['None', 'Revenge', 'Late entry', 'Oversized', 'FOMO', 'No stop-loss', 'Early exit'];
function setupColor(n){ for (var i = 0; i < SETUPS.length; i++) if (SETUPS[i][0] === n) return SETUPS[i][1]; return '#94a3b8'; }
function pnl(t){ return (t.ex - t.en) * (t.side === 'S' ? -1 : 1) * t.qty - (t.fee || 0); }

var J = {
  mode: 'sample', uid: null, trades: {}, ref: null, period: 'fy', fside: 'all', fsetup: 'all', fsym: '', note: '',
  list: function(){ var o = this.trades; return Object.keys(o).map(function(k){ return o[k]; }).filter(function(t){ return t && t.d; }).sort(function(a, b){ return a.d < b.d ? -1 : a.d > b.d ? 1 : (a.ts || 0) - (b.ts || 0); }); },
  start: function(){
    var u = OB.user(), mem = OB.isMember();
    if (!u && mem && !OB.fbOn()) u = {uid: 'device'};   // site running without Firebase: journal lives on this device
    var want = !u || !mem ? 'sample' : 'user:' + u.uid;
    if (this.key === want) { this.render(); return; }
    this.key = want;
    if (this.ref) { this.ref.off(); this.ref = null; }
    this.note = '';
    if (want === 'sample') { this.mode = 'sample'; this.uid = null; this.trades = sampleTrades(); this.render(); return; }
    this.uid = u.uid; this.trades = LS.get('ob_journal_' + u.uid, {}); this.mode = 'local';
    if (OB.fbReady()) {
      var self = this;
      this.ref = firebase.database().ref('journal/' + u.uid + '/trades');
      this.ref.on('value', function(snap){
        var cloud = snap.val() || {}, local = LS.get('ob_journal_' + u.uid, {});
        // trades saved on this device while cloud was off get pushed up once
        Object.keys(local).forEach(function(k){ if (!cloud[k]) { cloud[k] = local[k]; self.ref.child(k).set(local[k]).catch(function(){}); } });
        self.trades = cloud; self.mode = 'cloud'; self.note = ''; LS.set('ob_journal_' + u.uid, cloud); self.render(); if (OB.VIEW === 'home') homeJournal();
      }, function(){
        self.ref = null; self.mode = 'local';
        self.note = 'Cloud sync abhi band hai — trades isi device par save ho rahe hain. (Admin: Firebase rules update karke Publish karo.)';
        self.render();
      });
    }
    this.render();
  },
  saveTrade: function(t){
    this.trades[t.id] = t; if (this.uid) LS.set('ob_journal_' + this.uid, this.trades);
    if (this.mode === 'cloud' && this.ref) this.ref.child(t.id).set(t).catch(function(){ J.mode = 'local'; J.note = 'Cloud save fail hua — trade is device par save hai.'; J.render(); });
    this.render();
  },
  delTrade: function(id){
    delete this.trades[id]; if (this.uid) LS.set('ob_journal_' + this.uid, this.trades);
    if (this.mode === 'cloud' && this.ref) this.ref.child(id).remove().catch(function(){});
    this.render();
  },
  inPeriod: function(t){
    var p = this.period, td = today();
    if (p === 'all') return true;
    if (p === 'month') return t.d.slice(0, 7) === td.slice(0, 7);
    if (p === '30d') { var d = ist(); d.setDate(d.getDate() - 29); return t.d >= ymd(d); }
    var n = ist(), fy = n.getMonth() >= 3 ? n.getFullYear() : n.getFullYear() - 1;   // Indian FY from 1 April
    return t.d >= fy + '-04-01';
  },
  rangeText: function(){
    var p = this.period, n = ist(), s;
    if (p === 'all') { var l = this.list(); return l.length ? fmtD(l[0].d) + ' ' + l[0].d.slice(0, 4) + ' – ' + fmtD(today()) + ' ' + today().slice(0, 4) : ''; }
    if (p === 'month') s = new Date(n.getFullYear(), n.getMonth(), 1);
    else if (p === '30d') { s = new Date(n); s.setDate(s.getDate() - 29); }
    else s = new Date(n.getMonth() >= 3 ? n.getFullYear() : n.getFullYear() - 1, 3, 1);
    return s.getDate() + ' ' + MON[s.getMonth()] + ' ' + s.getFullYear() + ' – ' + n.getDate() + ' ' + MON[n.getMonth()] + ' ' + n.getFullYear();
  },
  stats: function(tr){
    var o = {n: tr.length, net: 0, fees: 0, wins: 0, losses: 0, gw: 0, gl: 0, long: {n: 0, p: 0}, short: {n: 0, p: 0}, equity: [], dd: [], days: {}, months: {}};
    var eq = 0, peak = 0, mdd = 0, mddDay = '';
    tr.forEach(function(t){
      var p = pnl(t); o.net += p; o.fees += t.fee || 0;
      if (p > 0) { o.wins++; o.gw += p; } else if (p < 0) { o.losses++; o.gl += -p; }
      var sd = t.side === 'S' ? o.short : o.long; sd.n++; sd.p += p;
      eq += p; peak = Math.max(peak, eq); o.equity.push(eq); o.dd.push(eq - peak);
      if (eq - peak < mdd) { mdd = eq - peak; mddDay = t.d; }
      o.days[t.d] = (o.days[t.d] || 0) + p;
      var m = t.d.slice(0, 7); o.months[m] = (o.months[m] || 0) + p;
    });
    o.maxDD = mdd; o.maxDDDay = mddDay;
    o.winRate = o.n ? o.wins / o.n * 100 : 0;
    o.pf = o.gl ? o.gw / o.gl : (o.gw ? Infinity : 0);
    o.exp = o.n ? o.net / o.n : 0;
    o.avgW = o.wins ? o.gw / o.wins : 0; o.avgL = o.losses ? o.gl / o.losses : 0;
    var dk = Object.keys(o.days); o.best = null; o.worst = null;
    dk.forEach(function(d){ var v = o.days[d]; if (v > 0 && (!o.best || v > o.days[o.best])) o.best = d; if (v < 0 && (!o.worst || v < o.days[o.worst])) o.worst = d; });
    // streaks by trade
    var cur = 0, curT = '', bestW = 0, bestL = 0, rw = 0, rl = 0;
    tr.forEach(function(t){ var p = pnl(t); if (p > 0) { rw++; rl = 0; } else if (p < 0) { rl++; rw = 0; } bestW = Math.max(bestW, rw); bestL = Math.max(bestL, rl); });
    if (rw) { cur = rw; curT = 'wins'; } else if (rl) { cur = rl; curT = 'losses'; }
    o.streak = cur; o.streakT = curT; o.bestW = bestW; o.bestL = bestL;
    o.gDays = dk.filter(function(d){ return o.days[d] > 0; }); o.rDays = dk.filter(function(d){ return o.days[d] < 0; });
    return o;
  },
  render: function(){
    var el = $('journal'); if (!el || OB.VIEW !== 'journal') return;
    var self = this, all = this.list(), tr = all.filter(function(t){ return self.inPeriod(t); }), st = this.stats(tr), sm = this.mode === 'sample';
    var B = sm ? ' blurv' : '';
    var srcTag = sm ? '<span class="tagx warn">SAMPLE JOURNAL</span>' : this.mode === 'cloud' ? '<span class="tagx ok">● SYNCED</span>' : '<span class="tagx warn">THIS DEVICE</span>';
    var h = '<div class="pg-h"><h2>Trading Journal</h2>' + srcTag + '<span class="fx1"></span>' +
      '<div class="pills" id="j-per">' + [['month', 'This month'], ['30d', 'Last 30 days'], ['fy', 'This FY'], ['all', 'All time']].map(function(p){ return '<button data-p="' + p[0] + '" class="' + (self.period === p[0] ? 'on' : '') + '">' + p[1] + '</button>'; }).join('') + '</div>' +
      '<span class="jrange">' + esc(this.rangeText()) + '</span><button class="bgold" id="j-add">＋ Log trade</button></div>';
    if (sm) {
      var u = OB.user();
      h += '<div class="jlock"><div class="sai" style="width:38px;height:38px"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" width="18" height="18"><rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/></svg></div><div class="t"><b>Ye sample journal hai</b><small>' +
        (u ? 'Apna journal kholne ke liye access approve hona chahiye.' : 'Google se sign in karo aur access request bhejo — phir apne trades yahan log karo.') + '</small></div>' +
        '<button class="bgold" id="j-unlock">' + (u ? 'Request access' : 'Sign in with Google') + '</button></div>';
    }
    if (this.note) h += '<div class="jnote">' + esc(this.note) + '</div>';
    // hero
    h += '<div class="card2 jhero"><div><div class="lbl">Net P&amp;L</div><div class="net ' + cls(st.net) + B + '">' + inr(st.net, true) + '</div>' +
      '<div class="meta"><b class="' + B + '">' + st.n + '</b> trades · <b class="' + B + '">' + st.wins + '</b> wins · <b class="' + B + '">' + inr(st.fees) + '</b> fees &amp; charges</div></div>' +
      '<div class="jls"><div><i style="background:rgba(57,255,122,.12);color:' + G + '">↗</i><span><small>Long · <span class="' + B + '">' + st.long.n + '</span> trades</small><b class="' + cls(st.long.p) + B + '">' + inr(st.long.p, true) + '</b></span></div>' +
      '<div><i style="background:rgba(255,59,92,.12);color:' + R + '">↘</i><span><small>Short · <span class="' + B + '">' + st.short.n + '</span> trades</small><b class="' + cls(st.short.p) + B + '">' + inr(st.short.p, true) + '</b></span></div></div>' +
      '<canvas id="j-eq"></canvas><div class="jleg"><span><i style="background:#8b7cf6"></i>Cumulative P&amp;L</span><span><i style="background:' + R + '"></i>Drawdown</span></div></div>';
    // stat tiles
    function tile(l, v, sub, c){ return '<div><span>' + l + '</span><b class="' + (c || '') + B + '">' + v + '</b><small class="' + B + '">' + sub + '</small></div>'; }
    h += '<div class="jstats">' +
      tile('Win rate', Math.round(st.winRate) + '%', st.wins + ' of ' + st.n + ' trades') +
      tile('Profit factor', !st.n ? '—' : isFinite(st.pf) ? st.pf.toFixed(2) : '∞', inr(st.gw) + ' won · ' + inr(st.gl) + ' lost', !st.n ? '' : st.pf >= 1 ? 'up' : 'dn') +
      tile('Expectancy', inr(st.exp, true), 'per trade', cls(st.exp)) +
      tile('Avg win / loss', inr(st.avgW) + ' / ' + inr(st.avgL), (st.avgL ? (st.avgW / st.avgL).toFixed(2) : '—') + '× payoff') +
      tile('Max drawdown', inr(st.maxDD), st.maxDDDay ? 'bottomed ' + fmtD(st.maxDDDay) : '—', 'dn') +
      tile('Best day', st.best ? inr(st.days[st.best], true) : '—', st.best ? fmtD(st.best) : '—', 'up') +
      tile('Worst day', st.worst ? inr(st.days[st.worst], true) : '—', st.worst ? fmtD(st.worst) : '—', 'dn') +
      tile('Current streak', st.streak ? st.streak + ' ' + st.streakT : '—', 'Best run ' + st.bestW + ' · worst ' + st.bestL, st.streakT === 'wins' ? 'up' : st.streakT ? 'dn' : '') + '</div>';
    // daily heatmap
    var gd = st.gDays.length, rd = st.rDays.length, avgG = gd ? st.gDays.reduce(function(a, d){ return a + st.days[d]; }, 0) / gd : 0, avgR = rd ? st.rDays.reduce(function(a, d){ return a + st.days[d]; }, 0) / rd : 0;
    h += '<div class="card2" style="margin-top:12px"><h4>Daily P&amp;L <span class="jhleg">Loss <i style="background:' + R + '"></i><i style="background:rgba(255,59,92,.45)"></i><i style="background:rgba(255,255,255,.06)"></i><i style="background:rgba(57,255,122,.45)"></i><i style="background:' + G + '"></i> Profit</span></h4>' +
      '<div class="jheat"><div class="jhm">' + heatmap(st.days) + '</div><div class="jside">' +
      '<div><span>Trading days</span><b class="' + B + '">' + (gd + rd) + '</b></div><div><span>Green days</span><b class="up' + B + '">' + gd + '</b></div><div><span>Red days</span><b class="dn' + B + '">' + rd + '</b></div>' +
      '<div><span>Avg green day</span><b class="up' + B + '">' + inr(avgG, true) + '</b></div><div><span>Avg red day</span><b class="dn' + B + '">' + inr(avgR, true) + '</b></div></div></div></div>';
    // monthly + donut
    h += '<div class="jgrid2"><div class="card2"><h4>Monthly P&amp;L</h4><canvas class="jc" id="j-mon"></canvas></div>' +
      '<div class="card2"><h4>Wins vs losses</h4><div class="jdonut"><canvas id="j-don"></canvas><div class="lg">' +
      '<div><span><i style="display:inline-block;width:8px;height:8px;border-radius:50%;background:' + G + ';margin-right:7px"></i>Wins</span><b class="' + B + '">' + st.wins + ' · ' + inr(st.gw) + '</b></div>' +
      '<div><span><i style="display:inline-block;width:8px;height:8px;border-radius:50%;background:' + R + ';margin-right:7px"></i>Losses</span><b class="' + B + '">' + st.losses + ' · ' + inr(st.gl) + '</b></div>' +
      '<div><span>Breakeven</span><b class="' + B + '">' + (st.n - st.wins - st.losses) + '</b></div></div></div></div></div>';
    // by setup + weekday
    h += '<div class="jgrid2"><div class="card2"><h4>P&amp;L by setup</h4><div class="jbars">' + group(tr, function(t){ return t.setup || 'Other'; }, B, setupColor) + '</div></div>' +
      '<div class="card2"><h4>P&amp;L by weekday</h4><canvas class="jc" id="j-wd"></canvas></div></div>';
    // by symbol + mistakes
    h += '<div class="jgrid2"><div class="card2"><h4>P&amp;L by symbol <small>top 6</small></h4><div class="jbars">' + group(tr, function(t){ return t.sym; }, B, null, 6) + '</div></div>' +
      '<div class="card2"><h4>Mistakes <small>kahan paisa gaya</small></h4><div class="jbars">' + group(tr.filter(function(t){ return t.mis && t.mis !== 'None'; }), function(t){ return t.mis; }, B, function(){ return R; }) + '</div></div></div>';
    // trades table
    var rows = tr.slice().reverse().filter(function(t){
      return (self.fside === 'all' || t.side === self.fside) && (self.fsetup === 'all' || t.setup === self.fsetup) && (!self.fsym || t.sym.indexOf(self.fsym.toUpperCase()) > -1);
    });
    var tot = rows.reduce(function(a, t){ return a + pnl(t); }, 0);
    h += '<div class="card2" style="margin-top:12px"><div class="jtbl-h"><h4 style="margin:0">Trades <small class="' + B + '">' + rows.length + ' trades · <span class="' + cls(tot) + '">' + inr(tot, true) + '</span></small></h4><span class="fx1"></span>' +
      '<div class="pills" id="j-fs">' + [['all', 'All'], ['L', 'Long'], ['S', 'Short']].map(function(p){ return '<button data-s="' + p[0] + '" class="' + (self.fside === p[0] ? 'on' : '') + '">' + p[1] + '</button>'; }).join('') + '</div>' +
      '<select class="jin" id="j-fset"><option value="all">All setups</option>' + SETUPS.map(function(s){ return '<option' + (self.fsetup === s[0] ? ' selected' : '') + '>' + s[0] + '</option>'; }).join('') + '</select>' +
      '<input class="jin" id="j-fsym" placeholder="Symbol" value="' + esc(this.fsym) + '" style="width:120px">' +
      (sm ? '' : '<button class="bghost" id="j-csv">⬇ CSV</button>') + '</div>' +
      '<div class="jtw"><table class="jtbl"><thead><tr><th>DATE ↓</th><th>SYMBOL</th><th class="num">QTY</th><th class="num">ENTRY → EXIT</th><th class="num">P&amp;L</th><th>SETUP</th><th>MISTAKE</th></tr></thead><tbody>' +
      (rows.length ? rows.slice(0, 200).map(function(t){
        var p = pnl(t), base = t.en * t.qty, pct = base ? p / base * 100 : 0;
        return '<tr class="tr" data-id="' + esc(t.id) + '"><td>' + fmtD(t.d) + '</td><td><b class="' + B + '">' + esc(t.sym) + '</b><span class="' + (t.side === 'S' ? 'side-s' : 'side-l') + '">' + (t.side === 'S' ? 'Short' : 'Long') + '</span></td>' +
          '<td class="num' + B + '">' + t.qty + '</td><td class="num' + B + '">' + t.en.toLocaleString('en-IN') + ' → ' + t.ex.toLocaleString('en-IN') + '</td>' +
          '<td class="num ' + cls(p) + B + '"><b>' + inr(p, true) + '</b><br><small>' + (pct >= 0 ? '+' : '') + pct.toFixed(2) + '%</small></td>' +
          '<td><span class="stag"><i style="background:' + setupColor(t.setup) + '"></i>' + esc(t.setup || 'Other') + '</span></td><td style="color:' + (t.mis && t.mis !== 'None' ? R : 'var(--md)') + '">' + esc(t.mis && t.mis !== 'None' ? t.mis : '—') + '</td></tr>';
      }).join('') : '<tr><td colspan="7" class="jempty">Is period mein koi trade nahi. ＋ Log trade se pehla trade add karo.</td></tr>') +
      '</tbody></table></div></div>';
    el.innerHTML = h;
    // charts
    equityChart($('j-eq'), st);
    monthChart($('j-mon'), st.months);
    donut($('j-don'), st.wins, st.losses, Math.round(st.winRate));
    weekdayChart($('j-wd'), tr);
    // events
    el.querySelectorAll('#j-per button').forEach(function(b){ b.onclick = function(){ self.period = b.dataset.p; self.render(); }; });
    el.querySelectorAll('#j-fs button').forEach(function(b){ b.onclick = function(){ self.fside = b.dataset.s; self.render(); }; });
    $('j-fset').onchange = function(){ self.fsetup = this.value; self.render(); };
    $('j-fsym').oninput = function(){ var v = this.value, pos = this.selectionStart; self.fsym = v; self.render(); var i = $('j-fsym'); i.focus(); try { i.setSelectionRange(pos, pos); } catch(e) {} };
    $('j-add').onclick = function(){ self.add(); };
    if ($('j-unlock')) $('j-unlock').onclick = unlockFlow;
    if ($('j-csv')) $('j-csv').onclick = function(){ csv(all); };
    el.querySelectorAll('tr.tr').forEach(function(r){ r.onclick = function(){ if (!sm) self.add(self.trades[r.dataset.id]); }; });
  },
  add: function(t){
    if (this.mode === 'sample') { unlockFlow(); return; }
    openForm(t);
  }
};

function unlockFlow(){
  if (!OB.fbOn()) { location.href = 'auth.html'; return; }
  if (!OB.user()) { OB.famLogin(); return; }
  go('flow');
  var b = $('lk-req') || $('lk-form'); if (b) b.scrollIntoView({block: 'center'});
}

function group(tr, keyf, B, colf, limit){
  var g = {};
  tr.forEach(function(t){ var k = keyf(t); if (!k) return; var o = g[k] || (g[k] = {n: 0, w: 0, p: 0}); o.n++; o.p += pnl(t); if (pnl(t) > 0) o.w++; });
  var ks = Object.keys(g).sort(function(a, b){ return Math.abs(g[b].p) - Math.abs(g[a].p); });
  if (limit) ks = ks.slice(0, limit);
  if (!ks.length) return '<div class="jempty">Abhi kuch nahi.</div>';
  var mx = Math.max.apply(null, ks.map(function(k){ return Math.abs(g[k].p); }).concat([1]));
  return ks.map(function(k){
    var o = g[k], c = colf ? colf(k) : (o.p >= 0 ? G : R);
    return '<div class="r"><div><b>' + esc(k) + '</b><small class="' + B + '">' + o.n + ' trades · ' + o.w + ' wins</small></div><div class="tr"><i style="width:' + Math.max(3, Math.abs(o.p) / mx * 100) + '%;background:' + (o.p >= 0 ? c : R) + '"></i></div><div class="v ' + cls(o.p) + B + '">' + inr(o.p, true) + '</div></div>';
  }).join('');
}

function heatmap(days){
  // last ~26 weeks, Monday-first columns like a contribution calendar
  var end = ist(); end.setHours(0, 0, 0, 0);
  var start = new Date(end); start.setDate(start.getDate() - 7 * 25 - ((end.getDay() + 6) % 7));
  var vals = Object.keys(days).map(function(k){ return Math.abs(days[k]); }), mx = Math.max.apply(null, vals.concat([1]));
  var cols = [], d = new Date(start);
  while (d <= end) { var wk = []; for (var i = 0; i < 7; i++) { wk.push(new Date(d)); d.setDate(d.getDate() + 1); } cols.push(wk); }
  var head = '<tr><td class="lb"></td>' + cols.map(function(wk, i){ var m = wk[0].getMonth(); return '<th>' + (i === 0 || cols[i - 1][0].getMonth() !== m ? MON[m] : '') + '</th>'; }).join('') + '</tr>';
  var body = '', names = ['Mon', '', 'Wed', '', 'Fri', '', ''];
  for (var r = 0; r < 7; r++) {
    body += '<tr><td class="lb">' + names[r] + '</td>' + cols.map(function(wk){
      var dd = wk[r], k = ymd(dd); if (dd > end) return '<td></td>';
      var v = days[k], bg = 'rgba(255,255,255,.045)';
      if (v) { var a = 0.3 + 0.7 * Math.min(1, Math.abs(v) / mx); bg = v > 0 ? 'rgba(57,255,122,' + a.toFixed(2) + ')' : 'rgba(255,59,92,' + a.toFixed(2) + ')'; }
      return '<td class="c" style="background:' + bg + '" title="' + fmtD(k) + (v ? ' · ' + inr(v, true) : '') + '"></td>';
    }).join('') + '</tr>';
  }
  return '<table>' + head + body + '</table>';
}

function axisFmt(v){ var a = Math.abs(v); return (v < 0 ? '−' : '') + (a >= 1e5 ? (a / 1e5).toFixed(1) + 'L' : a >= 1e3 ? Math.round(a / 1e3) + 'K' : Math.round(a)); }
function equityChart(cv, st){
  if (!cv) return;
  var g = OB.fit(cv), x = g.x, w = g.w, h = g.h, eq = [0].concat(st.equity), dd = [0].concat(st.dd); x.clearRect(0, 0, w, h);
  if (!st.n) { x.fillStyle = '#5d6762'; x.font = '13px Inter, sans-serif'; x.textAlign = 'center'; var msg = w > 520 ? 'Is period mein koi trade nahi — ＋ Log trade se shuru karo' : 'Abhi koi trade nahi'; x.fillText(msg, w / 2, h / 2); x.textAlign = 'left'; return; }
  var lo = Math.min.apply(null, eq.concat(dd)), hi = Math.max.apply(null, eq.concat([1])), pad = (hi - lo) * 0.08 || 1;
  var L = 44, Rr = w - 6, top = 8, bot = h - 18;
  function Y(v){ return top + (hi + pad - v) / (hi - lo + 2 * pad) * (bot - top); }
  function X(i){ return L + (eq.length > 1 ? i / (eq.length - 1) : 0.5) * (Rr - L); }
  x.font = '10px JetBrains Mono, monospace'; x.fillStyle = '#5d6762'; x.textAlign = 'right';
  for (var k = 0; k <= 4; k++) { var v = lo - pad + (hi - lo + 2 * pad) * k / 4; x.fillText(axisFmt(v), L - 6, Y(v) + 3); x.strokeStyle = 'rgba(255,255,255,.04)'; x.beginPath(); x.moveTo(L, Y(v)); x.lineTo(Rr, Y(v)); x.stroke(); }
  x.textAlign = 'left';
  x.strokeStyle = 'rgba(255,255,255,.2)'; x.beginPath(); x.moveTo(L, Y(0)); x.lineTo(Rr, Y(0)); x.stroke();
  // equity area
  var gr = x.createLinearGradient(0, top, 0, Y(0)); gr.addColorStop(0, 'rgba(139,124,246,.35)'); gr.addColorStop(1, 'rgba(139,124,246,.02)');
  x.beginPath(); x.moveTo(X(0), Y(0)); eq.forEach(function(v, i){ x.lineTo(X(i), Y(v)); }); x.lineTo(X(eq.length - 1), Y(0)); x.closePath(); x.fillStyle = gr; x.fill();
  x.beginPath(); eq.forEach(function(v, i){ i ? x.lineTo(X(i), Y(v)) : x.moveTo(X(i), Y(v)); }); x.strokeStyle = '#8b7cf6'; x.lineWidth = 2; x.stroke();
  x.beginPath(); dd.forEach(function(v, i){ i ? x.lineTo(X(i), Y(v)) : x.moveTo(X(i), Y(v)); }); x.strokeStyle = R; x.lineWidth = 1.4; x.stroke();
}
function monthChart(cv, months){
  if (!cv) return;
  var g = OB.fit(cv), x = g.x, w = g.w, h = g.h; x.clearRect(0, 0, w, h);
  var ks = Object.keys(months).sort().slice(-12);
  if (!ks.length) { x.fillStyle = '#5d6762'; x.font = '12px Inter, sans-serif'; x.fillText('Abhi koi data nahi', 10, 20); return; }
  var vals = ks.map(function(k){ return months[k]; }), lo = Math.min(0, Math.min.apply(null, vals)), hi = Math.max(0, Math.max.apply(null, vals)), pad = (hi - lo) * 0.1 || 1;
  var L = 44, Rr = w - 6, top = 8, bot = h - 20;
  function Y(v){ return top + (hi + pad - v) / (hi - lo + 2 * pad) * (bot - top); }
  x.font = '10px JetBrains Mono, monospace'; x.fillStyle = '#5d6762'; x.textAlign = 'right';
  for (var k = 0; k <= 3; k++) { var v = lo - pad + (hi - lo + 2 * pad) * k / 3; x.fillText(axisFmt(v), L - 6, Y(v) + 3); x.strokeStyle = 'rgba(255,255,255,.04)'; x.beginPath(); x.moveTo(L, Y(v)); x.lineTo(Rr, Y(v)); x.stroke(); }
  x.strokeStyle = 'rgba(255,255,255,.2)'; x.beginPath(); x.moveTo(L, Y(0)); x.lineTo(Rr, Y(0)); x.stroke();
  var bw = (Rr - L) / ks.length;
  x.textAlign = 'center';
  ks.forEach(function(m, i){
    var v = months[m], bwid = Math.min(bw * 0.6, 44), bx = L + i * bw + (bw - bwid) / 2, y0 = Y(0), y1 = Y(v);
    x.fillStyle = v >= 0 ? G : R; roundRect(x, bx, Math.min(y0, y1), bwid, Math.max(2, Math.abs(y1 - y0)), 3); x.fill();
    x.fillStyle = '#5d6762'; x.fillText(MON[+m.slice(5) - 1], bx + bwid / 2, h - 5);
  });
  x.textAlign = 'left';
}
function weekdayChart(cv, tr){
  if (!cv) return;
  var g = OB.fit(cv), x = g.x, w = g.w, h = g.h; x.clearRect(0, 0, w, h);
  var names = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri'], v = [0, 0, 0, 0, 0];
  tr.forEach(function(t){ var d = (parseD(t.d).getDay() + 6) % 7; if (d < 5) v[d] += pnl(t); });
  if (!tr.length) { x.fillStyle = '#5d6762'; x.font = '12px Inter, sans-serif'; x.fillText('Abhi koi data nahi', 10, 20); return; }
  var lo = Math.min(0, Math.min.apply(null, v)), hi = Math.max(0, Math.max.apply(null, v)), pad = (hi - lo) * 0.1 || 1;
  var L = 44, Rr = w - 6, top = 8, bot = h - 20;
  function Y(q){ return top + (hi + pad - q) / (hi - lo + 2 * pad) * (bot - top); }
  x.font = '10px JetBrains Mono, monospace'; x.fillStyle = '#5d6762'; x.textAlign = 'right';
  for (var k = 0; k <= 3; k++) { var q = lo - pad + (hi - lo + 2 * pad) * k / 3; x.fillText(axisFmt(q), L - 6, Y(q) + 3); x.strokeStyle = 'rgba(255,255,255,.04)'; x.beginPath(); x.moveTo(L, Y(q)); x.lineTo(Rr, Y(q)); x.stroke(); }
  var bw = (Rr - L) / 5; x.textAlign = 'center';
  v.forEach(function(q, i){
    var bwid = Math.min(bw * 0.56, 48), bx = L + i * bw + (bw - bwid) / 2, y0 = Y(0), y1 = Y(q);
    x.fillStyle = q >= 0 ? G : R; roundRect(x, bx, Math.min(y0, y1), bwid, Math.max(2, Math.abs(y1 - y0)), 4); x.fill();
    x.fillStyle = '#5d6762'; x.fillText(names[i], bx + bwid / 2, h - 5);
  });
  x.textAlign = 'left';
}
function donut(cv, wn, ls, pct){
  if (!cv) return;
  var g = OB.fit(cv), x = g.x, w = g.w, h = g.h, cx = w / 2, cy = h / 2, r = Math.min(w, h) / 2 - 10, t = wn + ls; x.clearRect(0, 0, w, h);
  x.lineWidth = 16; x.lineCap = 'butt';
  x.strokeStyle = 'rgba(255,255,255,.07)'; x.beginPath(); x.arc(cx, cy, r, 0, 6.2832); x.stroke();
  if (t) {
    var a0 = -Math.PI / 2, a1 = a0 + wn / t * 6.2832;
    x.strokeStyle = G; x.beginPath(); x.arc(cx, cy, r, a0, a1); x.stroke();
    x.strokeStyle = R; x.beginPath(); x.arc(cx, cy, r, a1, a0 + 6.2832); x.stroke();
  }
  x.textAlign = 'center'; x.fillStyle = '#e8ece9'; x.font = '800 22px JetBrains Mono, monospace';
  if (J.mode === 'sample') x.filter = 'blur(5px)';
  x.fillText((t ? pct : 0) + '%', cx, cy + 4); x.filter = 'none';
  x.font = '11px Inter, sans-serif'; x.fillStyle = '#7d8782'; x.fillText('win rate', cx, cy + 22); x.textAlign = 'left';
}
function roundRect(x, a, b, w, h, r){ r = Math.min(r, w / 2, h / 2); x.beginPath(); x.moveTo(a + r, b); x.arcTo(a + w, b, a + w, b + h, r); x.arcTo(a + w, b + h, a, b + h, r); x.arcTo(a, b + h, a, b, r); x.arcTo(a, b, a + w, b, r); x.closePath(); }

function csv(all){
  var lines = [['date', 'symbol', 'side', 'qty', 'entry', 'exit', 'fees', 'pnl', 'setup', 'mistake', 'note']].concat(all.map(function(t){
    return [t.d, t.sym, t.side === 'S' ? 'Short' : 'Long', t.qty, t.en, t.ex, t.fee || 0, pnl(t).toFixed(2), t.setup || '', t.mis || '', (t.note || '').replace(/[\r\n]+/g, ' ')];
  }));
  var txt = lines.map(function(r){ return r.map(function(c){ c = String(c); return /[",]/.test(c) ? '"' + c.replace(/"/g, '""') + '"' : c; }).join(','); }).join('\n');
  var a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([txt], {type: 'text/csv'})); a.download = 'trading-journal-' + today() + '.csv'; a.click();
}

// sample journal shown to locked visitors (deterministic, clearly labelled SAMPLE)
function sampleTrades(){
  var seed = 7; function rnd(){ seed = (seed * 16807) % 2147483647; return (seed - 1) / 2147483646; }
  var syms = ['RELIANCE', 'HDFCBANK', 'TATAMOTORS', 'SBIN', 'INFY', 'ICICIBANK', 'AXISBANK', 'BAJFINANCE', 'TCS', 'LT', 'MARUTI', 'ADANIENT'];
  var o = {}, d = ist(); d.setDate(d.getDate() - 160); var n = 0, end = ist();
  while (d <= end) {
    var wd = d.getDay();
    if (wd > 0 && wd < 6 && rnd() < 0.62) {
      var k = 1 + (rnd() < 0.3 ? 1 : 0);
      for (var j = 0; j < k; j++) {
        var en = Math.round(400 + rnd() * 2600), side = rnd() < 0.62 ? 'L' : 'S', win = rnd() < 0.6, mv = en * (0.004 + rnd() * 0.018) * (win ? 1 : -0.62);
        var ex = Math.round((en + (side === 'S' ? -mv : mv)) * 10) / 10, setup = SETUPS[Math.floor(Math.pow(rnd(), 1.6) * 4)][0];
        var id = 's' + (n++);
        o[id] = {id: id, d: ymd(d), sym: syms[Math.floor(rnd() * syms.length)], side: side, qty: 25 * (1 + Math.floor(rnd() * 8)), en: en, ex: ex, fee: Math.round(40 + rnd() * 60), setup: setup, mis: win ? 'None' : MISTAKES[Math.floor(rnd() * 5)], ts: n};
      }
    }
    d.setDate(d.getDate() + 1);
  }
  return o;
}

// trade form
function openForm(t){
  var m = $('jmodal');
  if (!m) { m = document.createElement('div'); m.id = 'jmodal'; document.body.appendChild(m); m.onclick = function(e){ if (e.target === m) m.classList.remove('on'); }; }
  var D = OB.D, syms = D ? Object.keys(D.stocks).filter(function(k){ return !/^X\d+$/.test(k); }) : [];
  var e = t || {d: today(), side: 'L', qty: '', en: '', ex: '', fee: 40, setup: 'Order Block', mis: 'None', sym: '', note: ''};
  m.innerHTML = '<form class="jform" id="jf"><h3>' + (t ? 'Edit trade' : 'Log a trade') + '<button type="button" id="jf-x" aria-label="Close">×</button></h3><div class="jf">' +
    '<label>Date<input class="jin" type="date" id="f-d" required value="' + esc(e.d) + '" max="' + today() + '"></label>' +
    '<label>Symbol<input class="jin" id="f-sym" required maxlength="24" list="f-syms" autocomplete="off" value="' + esc(e.sym) + '" placeholder="e.g. RELIANCE"></label>' +
    '<datalist id="f-syms">' + syms.slice(0, 400).map(function(k){ return '<option value="' + esc(k) + '">'; }).join('') + '</datalist>' +
    '<label>Side<div class="seg2" id="f-side"><button type="button" data-s="L" class="l' + (e.side !== 'S' ? ' on' : '') + '">Long</button><button type="button" data-s="S" class="s' + (e.side === 'S' ? ' on' : '') + '">Short</button></div></label>' +
    '<label>Quantity<input class="jin" type="number" id="f-q" required min="1" step="1" value="' + esc(e.qty) + '"></label>' +
    '<label>Entry price<input class="jin" type="number" id="f-en" required min="0" step="0.05" value="' + esc(e.en) + '"></label>' +
    '<label>Exit price<input class="jin" type="number" id="f-ex" required min="0" step="0.05" value="' + esc(e.ex) + '"></label>' +
    '<label>Fees &amp; charges (₹)<input class="jin" type="number" id="f-fee" min="0" step="1" value="' + esc(e.fee) + '"></label>' +
    '<label>Setup<select class="jin" id="f-set">' + SETUPS.map(function(s){ return '<option' + (e.setup === s[0] ? ' selected' : '') + '>' + s[0] + '</option>'; }).join('') + '</select></label>' +
    '<label class="full">Mistake (agar hui)<select class="jin" id="f-mis">' + MISTAKES.map(function(s){ return '<option' + (e.mis === s ? ' selected' : '') + '>' + s + '</option>'; }).join('') + '</select></label>' +
    '<label class="full">Note<input class="jin" id="f-note" maxlength="200" value="' + esc(e.note || '') + '" placeholder="Kya seekha? (optional)"></label>' +
    '<div class="jpnl"><span>P&amp;L</span><b id="f-pnl">—</b></div></div>' +
    '<div class="jfa">' + (t ? '<button type="button" class="bghost bdanger" id="f-del">Delete</button>' : '') + '<span class="fx1"></span><button type="button" class="bghost" id="f-cancel">Cancel</button><button class="bgold" type="submit">' + (t ? 'Save' : 'Add trade') + '</button></div></form>';
  m.classList.add('on');
  var side = e.side === 'S' ? 'S' : 'L';
  function cur(){ return {side: side, qty: +$('f-q').value || 0, en: +$('f-en').value || 0, ex: +$('f-ex').value || 0, fee: +$('f-fee').value || 0}; }
  function upd(){ var c = cur(), p = c.qty && c.en && c.ex ? pnl(c) : null, b = $('f-pnl'); b.textContent = p == null ? '—' : inr(p, true); b.className = p == null ? '' : cls(p); }
  m.querySelectorAll('#f-side button').forEach(function(b){ b.onclick = function(){ side = b.dataset.s; m.querySelectorAll('#f-side button').forEach(function(z){ z.classList.toggle('on', z === b); }); upd(); }; });
  ['f-q', 'f-en', 'f-ex', 'f-fee'].forEach(function(id){ $(id).oninput = upd; }); upd();
  $('jf-x').onclick = $('f-cancel').onclick = function(){ m.classList.remove('on'); };
  if ($('f-del')) $('f-del').onclick = function(){ if (confirm('Ye trade delete karna hai?')) { J.delTrade(t.id); m.classList.remove('on'); } };
  $('jf').onsubmit = function(ev){
    ev.preventDefault();
    var c = cur(), sym = $('f-sym').value.trim().toUpperCase().replace(/[^A-Z0-9&_.-]/g, '').slice(0, 24);
    if (!sym || !c.qty || !c.en || !c.ex) return;
    var id = t ? t.id : 't' + Date.now().toString(36) + Math.random().toString(36).slice(2, 6);
    J.saveTrade({id: id, d: $('f-d').value, sym: sym, side: side, qty: c.qty, en: c.en, ex: c.ex, fee: c.fee, setup: $('f-set').value, mis: $('f-mis').value, note: $('f-note').value.trim().slice(0, 200), ts: t ? t.ts : Date.now()});
    m.classList.remove('on');
  };
  setTimeout(function(){ (t ? $('f-ex') : $('f-sym')).focus(); }, 30);
}
document.addEventListener('keydown', function(e){ if (e.key === 'Escape') { var m = $('jmodal'); if (m) m.classList.remove('on'); } });

// ---------------------------------------------------------------- SETTINGS
var S = {
  msg: '',
  render: function(){
    var el = $('settings'); if (!el || OB.VIEW !== 'settings') return;
    var u = OB.user(), mem = OB.isMember(), a = avHTML(PREF.avatar);
    var status = !u ? 'Guest · sign in nahi kiya' : mem ? 'Approved member · live access' : 'Signed in · access locked';
    var h = '<div class="pg-h"><h2>Settings</h2><span class="tagx ' + (mem ? 'ok' : 'warn') + '">' + (mem ? '● LIVE ACCESS' : '🔒 ACCESS LOCKED') + '</span></div><div class="card2" style="padding:4px 20px">';
    // account
    h += '<div class="srow"><div><b>Account</b><small>Aapka login aur access status</small></div><div class="sacct"><span class="av" style="background:' + a.bg + '">' + a.ch + '</span><div class="who"><b>' + esc(u ? displayName() : 'Guest') + '</b><small>' + esc(u ? u.email : 'Google se sign in karo') + '<br>' + status + '</small></div><span style="flex:1"></span>' +
      (u ? (mem ? '' : '<button class="bgold" id="s-req">Request access</button>') : '<button class="bgold" id="s-in">Sign in with Google</button>') + '</div></div>';
    // profile
    h += '<div class="srow"><div><b>Profile</b><small>Sidebar aur greeting mein yahi picture aur naam dikhega</small></div><div>' +
      '<div class="sfl">Profile picture <small>Ek chuno</small></div><div class="avs" id="s-avs">' + AVS.map(function(v, i){ return '<button type="button" data-i="' + i + '" class="' + (i === PREF.avatar ? 'on' : '') + '" style="background:linear-gradient(135deg,' + v[1] + ',' + v[2] + ')" aria-label="Avatar ' + (i + 1) + '">' + v[0] + '</button>'; }).join('') + '</div>' +
      '<div class="sfl">Profile name <small id="s-nc">' + PREF.name.length + '/20</small></div><input class="jin sfi" id="s-name" maxlength="20" placeholder="' + esc(u && u.displayName ? u.displayName.split(' ')[0] : 'Aapka naam') + '" value="' + esc(PREF.name) + '"><div class="shint">Sirf letters · 20 tak</div>' +
      '<div class="sfl">WhatsApp</div><div class="sph"><span>+91</span><input id="s-ph" inputmode="numeric" maxlength="10" placeholder="10-digit number" value="' + esc(PREF.phone) + '"></div><div class="shint" style="margin-top:6px">Sirf aapke account ke liye — kahin public nahi dikhta</div>' +
      '<button class="bgold" id="s-save">Save profile</button><span class="smsg" id="s-msg">' + esc(this.msg) + '</span></div></div>';
    // preferences
    function tog(id, on){ return '<button type="button" class="tog' + (on ? ' on' : '') + '" id="' + id + '" role="switch" aria-checked="' + !!on + '"></button>'; }
    h += '<div class="srow"><div><b>Preferences</b><small>Terminal kaise khule aur alerts kaise aayein</small></div><div>' +
      '<div class="sopt"><div><b>Open after sign-in</b><small>Page kholte hi kaunsa screen aaye</small></div><div class="pills" id="s-open"><button data-o="home" class="' + (PREF.open === 'home' ? 'on' : '') + '">Home</button><button data-o="flow" class="' + (PREF.open === 'flow' ? 'on' : '') + '">Order Block</button></div></div>' +
      '<div class="sopt"><div><b>Sound alert</b><small>Jab naya stock top picks mein aaye, chhoti si chime</small></div>' + tog('s-sound', PREF.sound) + '</div>' +
      '<div class="sopt"><div><b>Visual alert</b><small>Naye top pick ka card chamke</small></div>' + tog('s-vis', PREF.visual) + '</div>' +
      '<div class="sopt"><div><b>Compact numbers</b><small>₹1,20,000 ki jagah ₹1.2L (journal mein)</small></div>' + tog('s-cmp', PREF.compact) + '</div>' +
      '<div class="sopt"><div><b>Collapsed sidebar</b><small>Sirf icons, zyada jagah board ke liye</small></div>' + tog('s-mini', PREF.mini) + '</div></div></div>';
    // data
    if (u && mem) h += '<div class="srow"><div><b>Journal data</b><small>' + (J.mode === 'cloud' ? 'Aapke trades aapke account mein sync hain' : 'Trades abhi is device par save hain') + '</small></div><div><button class="bghost" id="s-csv">⬇ Export journal (CSV)</button></div></div>';
    if (u) h += '<div class="srow"><div><b>Sign out</b><small>Is device par session band karo</small></div><div><button class="bghost bdanger" id="s-out">Sign out</button></div></div>';
    h += '</div>';
    el.innerHTML = h;
    var self = this;
    if ($('s-in')) $('s-in').onclick = function(){ OB.fbOn() ? OB.famLogin() : (location.href = 'auth.html'); };
    if ($('s-req')) $('s-req').onclick = unlockFlow;
    el.querySelectorAll('#s-avs button').forEach(function(b){ b.onclick = function(){ el.querySelectorAll('#s-avs button').forEach(function(z){ z.classList.toggle('on', z === b); }); self.av = +b.dataset.i; }; });
    $('s-name').oninput = function(){ this.value = this.value.replace(/[^A-Za-z ]/g, '').replace(/\s{2,}/g, ' ').slice(0, 20); $('s-nc').textContent = this.value.length + '/20'; };
    $('s-ph').oninput = function(){ this.value = this.value.replace(/\D/g, '').slice(0, 10); };
    $('s-save').onclick = function(){
      if (self.av != null) PREF.avatar = self.av;
      PREF.name = $('s-name').value.trim(); PREF.phone = $('s-ph').value.trim(); savePrefs();
      var uu = OB.user();
      if (uu && OB.fbReady()) firebase.database().ref('profiles/' + uu.uid).set({avatar: PREF.avatar, name: PREF.name, phone: PREF.phone, ts: Date.now()}).catch(function(){});
      self.msg = '✓ Saved'; lastSig = ''; sideStatus(); self.render(); setTimeout(function(){ self.msg = ''; var m = $('s-msg'); if (m) m.textContent = ''; }, 2500);
    };
    el.querySelectorAll('#s-open button').forEach(function(b){ b.onclick = function(){ PREF.open = b.dataset.o; savePrefs(); self.render(); }; });
    $('s-sound').onclick = function(){ PREF.sound = !PREF.sound; savePrefs(); if (PREF.sound) chime(); self.render(); };
    $('s-vis').onclick = function(){ PREF.visual = !PREF.visual; savePrefs(); self.render(); };
    $('s-cmp').onclick = function(){ PREF.compact = !PREF.compact; savePrefs(); self.render(); };
    $('s-mini').onclick = function(){ $('side-col').click(); self.render(); };
    if ($('s-csv')) $('s-csv').onclick = function(){ csv(J.list()); };
    if ($('s-out')) $('s-out').onclick = function(){ if (confirm('Sign out karna hai?')) { OB.signOut(); setTimeout(function(){ lastSig = ''; J.key = null; sideStatus(); self.render(); }, 600); } };
  }
};
// load profile from cloud once per sign-in (keeps avatar/name the same across devices)
var profLoaded = null;
setInterval(function(){
  var u = OB.user(); if (!u || profLoaded === u.uid || !OB.fbReady()) return;
  profLoaded = u.uid;
  firebase.database().ref('profiles/' + u.uid).once('value').then(function(s){
    var v = s.val(); if (!v) return;
    if (v.avatar != null) PREF.avatar = v.avatar; if (v.name != null) PREF.name = v.name; if (v.phone != null) PREF.phone = v.phone;
    savePrefs(); lastSig = ''; sideStatus();
  }).catch(function(){});
}, 2000);

// ---------------------------------------------------------------- new top-pick alerts
var prevPicks = null, audio = null;
function chime(){
  try {
    audio = audio || new (window.AudioContext || window.webkitAudioContext)();
    [880, 1320].forEach(function(f, i){
      var o = audio.createOscillator(), g = audio.createGain(), t0 = audio.currentTime + i * 0.14;
      o.type = 'sine'; o.frequency.value = f; g.gain.setValueAtTime(0.0001, t0); g.gain.exponentialRampToValueAtTime(0.18, t0 + 0.02); g.gain.exponentialRampToValueAtTime(0.0001, t0 + 0.35);
      o.connect(g); g.connect(audio.destination); o.start(t0); o.stop(t0 + 0.4);
    });
  } catch(e) {}
}
function onData(d){
  if (OB.VIEW === 'home') home();
  if (OB.PV() || !d || !d.picks) { prevPicks = null; return; }
  var now = (d.picks.bullish || []).concat(d.picks.bearish || []);
  if (prevPicks) {
    var fresh = now.filter(function(k){ return prevPicks.indexOf(k) < 0; });
    if (fresh.length) {
      if (PREF.sound) chime();
      if (PREF.visual) setTimeout(function(){
        fresh.forEach(function(k){ document.querySelectorAll('.card[data-sym="' + (window.CSS && CSS.escape ? CSS.escape(k) : k) + '"]').forEach(function(c){ c.classList.remove('newpick'); void c.offsetWidth; c.classList.add('newpick'); }); });
      }, 60);
    }
  }
  prevPicks = now;
}

// ---------------------------------------------------------------- hooks for the main script
window.OBX = {
  view: function(v){
    markNav(v);
    // keep a stock deep-link (#RELIANCE) while on the board; otherwise the hash names the view
    var isSym = /^#[A-Z0-9&_.%-]+$/.test(location.hash || '') && viewFromHash() === null;
    if (!(v === 'flow' && isSym) && location.hash !== '#' + v) { try { history.replaceState(null, '', location.pathname + location.search + '#' + v); } catch(e) {} }
    if (v === 'journal') J.start();
    else if (v === 'settings') S.render();
    sideStatus();
  },
  home: home,
  data: onData
};

// first screen: link hash wins, else the saved "open after sign-in" choice
var first = viewFromHash();
if (!first) { var hsym = decodeURIComponent((location.hash || '').slice(1)); first = hsym ? 'flow' : (PREF.open === 'flow' ? 'flow' : 'home'); }
go(first);
sideStatus();
})();
