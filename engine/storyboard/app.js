// Storyboard: play the cut voice (1x / 1.75x / 2x); the big picture follows it beat by beat (Play view), or see every beat's
// picture + words top to bottom (All beats view). Hold the mic (or M) to talk a note on a beat: audio pauses, local Whisper
// writes the words on the card, audio plays on. Several reels = one batch; "Send" writes that reel's notes.json, then the next reel.
(() => {
  const ALL = window.SB.jobs, $ = (s, r = document) => r.querySelector(s);
  const audio = $("#audio"), film = $("#film"), list = $("#list"), side = $("#side"), hint = $("#hint"), typeBox = $("#type");
  const MIC = '<svg viewBox="0 0 24 24"><path d="M12 14a3 3 0 0 0 3-3V5a3 3 0 0 0-6 0v6a3 3 0 0 0 3 3zm5-3a5 5 0 0 1-10 0H5a7 7 0 0 0 6 6.92V21h2v-3.08A7 7 0 0 0 19 11z"/></svg>';
  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const fmt = (t) => `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, "0")}`;
  const store = (k, v) => { try { if (v === undefined) return localStorage.getItem("sb-" + k); localStorage.setItem("sb-" + k, v); } catch (e) { return null; } };
  const words = (b) => (b.words.length ? b.words.map((w) => `<span>${esc(w.w)}</span>`).join(" ") : esc(b.say));
  let J, B, texts = {}, cur = -1, thumbs = [], rows = [], view = new URLSearchParams(location.search).get("view") || store("view") || "play", rate = +store("rate") || 1, editing = null;
  const sent = new Set(ALL.filter((j) => j.reviewed).map((j) => j.job)), counts = {};
  const sheet = $("#sheet"), K = () => ALL.indexOf(J);
  document.body.classList.toggle("single", ALL.length < 2);

  // ---- the queue: ‹ 3 / 10 › name ▾ (click the name = every reel of the batch, with its status) ----
  function paintReels() {
    $("#qn").textContent = `${K() + 1} / ${ALL.length}`; $("#qtitle").textContent = J.name; $("#qname").title = J.name;
    $("#prev").disabled = K() === 0; $("#next").disabled = K() === ALL.length - 1;
    const left = ALL.filter((j) => !sent.has(j.job)), secs = left.reduce((s, j) => s + (j.duration || 0), 0) / rate;
    sheet.innerHTML = `<div class="sh"><span>${left.length ? `${left.length} of ${ALL.length} waiting for you` : `All ${ALL.length} reels done`}</span>
      <span>${left.length ? `~${Math.max(1, Math.round(secs / 60))} min at ${rate}×` : "Tell Claude “apply my notes”"}</span></div>` +
      ALL.map((j, k) => `<button class="it${j === J ? " on" : ""}${sent.has(j.job) ? " sent" : ""}" data-k="${k}"><b>${k + 1}</b><span class="d"></span>
        <span class="n">${esc(j.name)}</span><small>${counts[j.job] ? `<em>${counts[j.job]} note${counts[j.job] > 1 ? "s" : ""}</em> · ` : ""}${sent.has(j.job) ? "sent" : `${j.beats.length} beats · ${fmt(j.duration || 0)}`}</small></button>`).join("");
  }
  const openSheet = (on) => { sheet.hidden = !on; if (on) paintReels(); };
  $("#qname").onclick = (e) => { e.stopPropagation(); if (ALL.length > 1) openSheet(sheet.hidden); };
  sheet.onclick = (e) => { const b = e.target.closest(".it"); if (b) { openSheet(false); if (ALL[+b.dataset.k] !== J) loadJob(+b.dataset.k); } };
  addEventListener("click", (e) => { if (!sheet.hidden && !e.target.closest(".queue")) openSheet(false); });
  $("#prev").onclick = () => K() > 0 && loadJob(K() - 1);
  $("#next").onclick = () => K() < ALL.length - 1 && loadJob(K() + 1);

  function loadJob(k, startBeat) {
    audio.pause(); closeType(true); J = ALL[k]; B = J.beats; texts = {}; cur = -1;
    audio.src = `/j/${J.job}/voice.wav`; audio.defaultPlaybackRate = rate; audio.playbackRate = rate;
    thumbs = B.map((b, i) => {
      const t = document.createElement("button");
      t.className = "t"; t.title = b.say; t.onclick = () => jump(i);
      t.innerHTML = `${b.still ? `<img src="${b.still}" alt="">` : `<span class="ph"></span>`}<b>${b.id}</b><i class="bar"></i>`;
      return t;
    });
    film.replaceChildren(...thumbs);
    rows = B.map((b, i) => {
      const r = document.createElement("article");
      r.className = "row";
      r.innerHTML = `<button class="rno">${b.id}</button>${b.still ? `<img src="${b.still}" alt="Beat ${b.id}" loading="lazy">` : `<span class="ph"></span>`}
        <div><p class="say">${words(b)}</p><div class="note"><p></p><button class="x" aria-label="Remove note">×</button></div>
        <div class="acts"><button class="mic" aria-label="Hold to talk on beat ${b.id}">${MIC}</button><button class="link type">Type instead</button></div></div>`;
      for (const el of r.querySelectorAll(".rno,img,.say")) el.onclick = () => jump(i);
      wireNote(r, () => i); holdToTalk($(".mic", r), () => i);
      return r;
    });
    list.replaceChildren(...rows);
    paintReels(); paintSend();
    fetch(`/j/${J.job}/draft`).then((r) => r.json()).then((d) => { B.forEach((b, i) => d[b.id] && setText(i, d[b.id].text, false)); });
    jump(Math.max(0, B.findIndex((b) => b.id === startBeat)));
  }

  // ---- views ----
  function setView(v) {
    view = v; store("view", v);
    document.querySelectorAll("#view button").forEach((b) => b.classList.toggle("on", b.dataset.v === v));
    $("#stage").hidden = v !== "play"; list.hidden = v !== "list"; document.body.classList.toggle("v-list", v === "list");
    if (cur >= 0) (v === "list" ? rows[cur].scrollIntoView({ block: "center" }) : closeType());
  }
  $("#view").onclick = (e) => e.target.dataset.v && setView(e.target.dataset.v);

  // ---- speed ----
  function setRate(r) {
    rate = r; store("rate", r); audio.defaultPlaybackRate = r; audio.playbackRate = r;
    document.querySelectorAll("#speed button").forEach((b) => b.classList.toggle("on", +b.dataset.r === r));
    if (J) paintReels();
  }
  $("#speed").onclick = (e) => e.target.dataset.r && setRate(+e.target.dataset.r);

  // ---- sync: the beat under the playhead ----
  const beatAt = (t) => { for (let i = B.length - 1; i >= 0; i--) if (t >= B[i].t0 - 0.001) return i; return 0; };
  function show(i) {
    if (i === cur) return;
    if (cur >= 0) { thumbs[cur].classList.remove("on"); $(".bar", thumbs[cur]).style.width = 0; rows[cur].classList.remove("cur"); }
    cur = i; const b = B[i];
    thumbs[i].classList.add("on"); rows[i].classList.add("cur");
    thumbs[i].scrollIntoView({ inline: "center", block: "nearest", behavior: "smooth" });
    if (view === "list" && !editing) rows[i].scrollIntoView({ block: "center", behavior: "smooth" });
    $("#big").src = b.still || ""; $("#no").textContent = b.id; $(".say", side).innerHTML = words(b);
    if (editing && editing.box === side) closeType(true);
    paintNote(i);
  }
  function tick() {
    const t = audio.currentTime, i = beatAt(t), b = B[i];
    show(i);
    $("#clock").textContent = fmt(t);
    $(".bar", thumbs[i]).style.width = `${Math.min(1, (t - b.t0) / (b.t1 - b.t0)) * 54}px`;
    for (const box of [side, rows[i]]) { const s = $(".say", box).children; b.words.forEach((w, k) => s[k] && s[k].classList.toggle("said", t >= w.s)); }
    if (!audio.paused) requestAnimationFrame(tick);
  }
  function jump(i) { audio.currentTime = B[i].t0 + 0.005; show(i); tick(); }
  audio.addEventListener("play", () => { document.body.classList.add("playing"); requestAnimationFrame(tick); });
  audio.addEventListener("pause", () => { document.body.classList.remove("playing"); tick(); });
  audio.addEventListener("seeked", tick);
  const toggle = () => (audio.paused ? audio.play() : audio.pause());
  $("#play").onclick = toggle;

  // ---- notes: one card per beat (side card shows the current beat) ----
  function paintNote(i) {
    const txt = texts[B[i].id] || "";
    thumbs[i].classList.toggle("has", !!txt); rows[i].classList.toggle("has", !!txt);
    const boxes = [rows[i]].concat(i === cur ? [side] : []);
    for (const box of boxes) {
      if (editing && editing.box === box) continue;
      $(".note p", box).textContent = txt; $(".note", box).classList.toggle("on", !!txt);
      $(".type", box).style.display = txt ? "none" : "";
    }
  }
  function paintSend() {
    const n = Object.values(texts).filter(Boolean).length; counts[J.job] = n;
    $("#send").textContent = n ? `Send ${n} note${n > 1 ? "s" : ""}` : "Approve all"; $("#send").classList.toggle("has", !!n);
    paintReels();
  }
  function setText(i, txt, push = true) {
    const id = B[i].id; texts[id] = (txt || "").trim();
    paintNote(i); paintSend();
    if (push) fetch(`/j/${J.job}/text`, { method: "POST", body: JSON.stringify({ beat: id, text: texts[id] }) });
  }
  function wireNote(box, idx) {
    $(".note .x", box).onclick = () => setText(idx(), "");
    $(".note p", box).onclick = () => openType(idx(), box);
    $(".type", box).onclick = () => openType(idx(), box);
  }
  wireNote(side, () => cur);

  // ---- typing (only when she wants it): one text box, moved to the beat being edited ----
  function openType(i, box) {
    audio.pause(); closeType(true); editing = { i, box, job: J };
    typeBox.value = texts[B[i].id] || ""; $(".note", box).classList.remove("on"); $(".type", box).style.display = "none";
    $(".note", box).before(typeBox); typeBox.classList.add("on"); typeBox.focus();
  }
  function closeType(save) {
    if (!editing) return;
    const e = editing; editing = null; typeBox.classList.remove("on"); document.body.appendChild(typeBox);
    if (save && e.job === J) setText(e.i, typeBox.value); else if (e.job === J) paintNote(e.i);
    if (e.job === J && e.box === side && e.i !== cur) paintNote(cur);
  }
  typeBox.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); closeType(true); }
    if (e.key === "Escape") closeType(false);
  });
  typeBox.addEventListener("blur", () => setTimeout(() => editing && closeType(true), 0));

  // ---- voice: hold mic / M -> pause, record -> local Whisper -> words on the card -> audio plays on ----
  let stream = null, rec = null, held = null;
  async function startRec(i, btn) {
    if (rec || held) return;
    held = { i, btn, job: J, wasPlaying: !audio.paused, t: performance.now(), chunks: [] };
    audio.pause(); btn.classList.add("rec"); hint.textContent = "Listening…"; hint.className = "hint busy";
    try { stream = stream || await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } }); }
    catch (e) { btn.classList.remove("rec"); held = null; resetHint(); return toast("Mic blocked: allow it in the address bar, or type."); }
    if (!held) return;
    const h = held;
    rec = new MediaRecorder(stream);
    rec.ondataavailable = (e) => e.data.size && h.chunks.push(e.data);
    rec.onstop = () => finish(h);
    rec.start();
  }
  function stopRec() {
    if (!held) return;
    held.btn.classList.remove("rec");
    if (rec && rec.state !== "inactive") rec.stop(); else resetHint();
    rec = null; held = null;
  }
  async function finish(h) {
    if (performance.now() - h.t < 400) { resetHint(); if (h.wasPlaying) audio.play(); return toast("Hold while you talk."); }
    hint.textContent = "Writing it down…";
    const r = await sendVoice(h.i, new Blob(h.chunks, { type: h.chunks[0]?.type || "audio/webm" }), h.job);
    resetHint();
    if (h.wasPlaying && h.job === J) setTimeout(() => audio.play(), r && r.heard ? 900 : 0);   // let her see it was understood
  }
  async function sendVoice(i, blob, job = J) {
    try {
      const r = await (await fetch(`/j/${job.job}/note?beat=${job.beats[i].id}`, { method: "POST", body: blob })).json();
      if (r.heard && job === J) setText(i, r.text, false); else if (!r.heard) toast("Didn't catch that. Try again or type.");
      return r;
    } catch (e) { toast("Not heard: " + e.message); }
  }
  const resetHint = () => { hint.innerHTML = "Hold to talk <span>· or hold <kbd>M</kbd></span>"; hint.className = "hint"; };
  function holdToTalk(btn, idx) {
    btn.addEventListener("pointerdown", (e) => { e.preventDefault(); btn.setPointerCapture(e.pointerId); startRec(idx(), btn); });
    btn.addEventListener("pointerup", stopRec); btn.addEventListener("pointercancel", stopRec);
  }
  holdToTalk($("#mic"), () => cur);

  // ---- send: this reel's notes.json, then the next reel of the batch ----
  $("#send").onclick = async () => {
    closeType(true);
    const job = J, r = await (await fetch(`/j/${job.job}/send`, { method: "POST", body: JSON.stringify({ texts }) })).json();
    sent.add(job.job); paintReels();
    const msg = r.notes.length ? `Sent ${r.notes.length} note${r.notes.length > 1 ? "s" : ""} for ${job.name}` : `${job.name}: all approved`;
    const k = K(), order = ALL.slice(k + 1).concat(ALL.slice(0, k)), next = order.find((j) => !sent.has(j.job));   // the next one still waiting
    if (next) { toast(`${msg}. Next: ${ALL.indexOf(next) + 1} / ${ALL.length}`, 2500); setTimeout(() => loadJob(ALL.indexOf(next)), 1200); }
    else { toast(`${msg}. All ${ALL.length} reels done: tell Claude “apply my notes”.`, 6000); openSheet(true); }
  };

  // ---- keys: Space play · ← → beat · hold M talk ----
  addEventListener("keydown", (e) => {
    if (e.target === typeBox) return;
    if (e.code === "Space") { e.preventDefault(); toggle(); }
    else if (e.code === "ArrowRight" || e.code === "ArrowDown") { e.preventDefault(); jump(Math.min(cur + 1, B.length - 1)); }
    else if (e.code === "ArrowLeft" || e.code === "ArrowUp") { e.preventDefault(); jump(Math.max(cur - 1, 0)); }
    else if (e.code === "KeyM" && !e.repeat) startRec(cur, view === "list" ? $(".mic", rows[cur]) : $("#mic"));
  });
  addEventListener("keyup", (e) => { if (e.code === "KeyM") stopRec(); });

  let tt; function toast(msg, ms = 3000) { const t = $("#toast"); t.textContent = msg; t.classList.add("show"); clearTimeout(tt); tt = setTimeout(() => t.classList.remove("show"), ms); }

  // ---- start: #3 = beat 3 of the first reel, #t1-mirroir/3 = beat 3 of that reel ----
  window.SBtest = { sendVoice, jump, setView, setRate, loadJob, state: () => ({ job: J.job, cur: B[cur].id, rate: audio.playbackRate, view }) };
  const [hj, hb] = decodeURIComponent(location.hash.slice(1)).includes("/") ? location.hash.slice(1).split("/") : ["", location.hash.slice(1)];
  setRate([1, 1.75, 2].includes(rate) ? rate : 1);
  const first = ALL.findIndex((j) => j.job === hj), waiting = ALL.findIndex((j) => !sent.has(j.job));
  loadJob(first >= 0 ? first : Math.max(0, waiting), +hb || 1);   // no reel named: open the first one still waiting
  setView(view);
})();
