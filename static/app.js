// jd-forge frontend — vanilla JS, no frameworks.

const $ = (sel) => document.querySelector(sel);

function getFormPayload() {
  return {
    role_title: $("#role_title").value,
    level: $("#level").value,
    region: $("#region").value,
    company: $("#company").value,
    team: $("#team").value,
    industry: $("#industry").value,
    responsibilities: $("#responsibilities").value,
    must_haves: $("#must_haves").value,
    nice_to_haves: $("#nice_to_haves").value,
    culture_cues: $("#culture_cues").value,
    benefits: $("#benefits").value,
    salary_band: $("#salary_band").value,
    remote_policy: $("#remote_policy").value,
    tone: $("#tone").value,
    eoe_statement: $("#eoe_statement").checked,
  };
}

async function postJSON(url, payload) {
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const t = await res.text();
    throw new Error(`HTTP ${res.status}: ${t}`);
  }
  return res.json();
}

async function getJSON(url) {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}

function fmtCurrency(n) {
  return "$" + n.toLocaleString("en-US");
}

function renderScore(score) {
  const overall = score.overall;
  $("#score_num").textContent = overall.toFixed(1);
  const numEl = $("#score_num");
  numEl.style.color =
    overall >= 80 ? "var(--good)" :
    overall >= 60 ? "var(--accent)" :
    overall >= 40 ? "var(--warn)" : "var(--danger)";
  const subs = score.subscores;
  const labels = {
    inclusivity: "Inclusivity",
    specificity: "Specificity",
    completeness: "Completeness",
    length_fit: "Length-fit",
    tone_calibration: "Tone",
  };
  $("#subscores").innerHTML = Object.keys(labels).map(k => `
    <div class="subscore">
      <div class="v">${subs[k].toFixed(0)}</div>
      <div class="l">${labels[k]}</div>
    </div>
  `).join("");
}

function renderSalary(salary) {
  if (!salary) {
    $("#salary_card").hidden = true;
    return;
  }
  $("#salary_card").hidden = false;
  $("#salary_range").textContent =
    `${fmtCurrency(salary.low_usd)} – ${fmtCurrency(salary.high_usd)} (mid ${fmtCurrency(salary.base_midpoint_usd)})`;
  $("#salary_rationale").textContent = salary.rationale;
}

function renderMissing(missing) {
  const ul = $("#missing_list");
  if (!missing.length) {
    ul.innerHTML = `<li class="empty">✅ Nothing critical missing — looking solid.</li>`;
    return;
  }
  ul.innerHTML = missing.map(m => `
    <li class="${m.severity}">
      <span class="sev">${m.severity}</span>
      <strong>${m.kind.replace(/_/g, " ")}</strong> — ${m.message}
      <span class="fix">💡 ${m.fix}</span>
    </li>
  `).join("");
}

function renderBias(flags) {
  const ul = $("#bias_list");
  if (!flags.length) {
    ul.innerHTML = `<li class="empty">✅ No biased / exclusionary phrases detected.</li>`;
    return;
  }
  ul.innerHTML = flags.map(f => `
    <li class="bias">
      <span class="sev">${f.category}</span>
      <strong>"${f.phrase}"</strong> → ${f.suggestion}
    </li>
  `).join("");
}

async function generate() {
  const btn = $("#generate");
  btn.disabled = true; btn.textContent = "Generating…";
  try {
    const payload = getFormPayload();
    const data = await postJSON("/api/generate", payload);
    $("#jd_text").textContent = data.jd_text;
    renderScore(data.score);
    renderSalary(data.salary);
    renderMissing(data.missing);
    renderBias(data.bias_flags);
    await loadHistory();
    // Save last JD id for download
    window._lastJD = data.id;
  } catch (err) {
    alert("Error: " + err.message);
  } finally {
    btn.disabled = false; btn.textContent = "Generate JD";
  }
}

async function scanOnly() {
  const payload = getFormPayload();
  const blob = [payload.responsibilities, payload.must_haves, payload.nice_to_haves, payload.culture_cues].join("\n");
  try {
    const data = await postJSON("/api/scan", { text: blob });
    renderBias(data.bias_flags);
    alert(`Scan complete. Words: ${data.word_count}. Flags: ${data.bias_flags.length}`);
  } catch (err) {
    alert("Error: " + err.message);
  }
}

async function loadHistory() {
  try {
    const list = await getJSON("/api/jds");
    const ul = $("#history_list");
    if (!list.length) {
      ul.innerHTML = `<li class="meta" style="background:transparent;border:none;padding:4px 0;">No saved JDs yet — generate one above.</li>`;
      return;
    }
    ul.innerHTML = list.map(j => {
      const cls = j.score >= 80 ? "high" : j.score >= 60 ? "" : "low";
      const date = new Date(j.created_at).toLocaleString();
      return `
        <li>
          <div>
            <span class="score-badge ${cls}">${j.score}</span>
            <strong>${j.role_title}</strong>
            <span class="meta"> · ${j.level} · ${j.region} · ${j.tone} · ${date}</span>
          </div>
          <div>
            <button onclick="loadJD(${j.id})">Load</button>
            <button onclick="deleteJD(${j.id})">Delete</button>
          </div>
        </li>
      `;
    }).join("");
  } catch (err) {
    console.warn("history load failed", err);
  }
}

async function loadJD(id) {
  try {
    const data = await getJSON(`/api/jds/${id}`);
    const inputs = data.inputs;
    $("#role_title").value = inputs.role_title || "";
    $("#level").value = inputs.level || "mid";
    $("#region").value = inputs.region || "us-other";
    $("#company").value = inputs.company || "";
    $("#team").value = inputs.team || "";
    $("#industry").value = inputs.industry || "";
    $("#responsibilities").value = (inputs.responsibilities || []).join("\n");
    $("#must_haves").value = (inputs.must_haves || []).join("\n");
    $("#nice_to_haves").value = (inputs.nice_to_haves || []).join("\n");
    $("#culture_cues").value = inputs.culture_cues || "";
    $("#benefits").value = (inputs.benefits || []).join("\n");
    $("#salary_band").value = inputs.salary_band || "";
    $("#remote_policy").value = inputs.remote_policy || "";
    $("#tone").value = inputs.tone || "startup-casual";
    $("#eoe_statement").checked = !!inputs.eoe_statement;
    // Re-render outputs
    $("#jd_text").textContent = data.outputs.jd_text;
    renderScore(data.outputs.score);
    renderSalary(data.outputs.salary);
    renderMissing(data.outputs.missing);
    renderBias(data.outputs.bias_flags);
    window._lastJD = id;
  } catch (err) {
    alert("Error loading JD: " + err.message);
  }
}

async function deleteJD(id) {
  if (!confirm("Delete this JD?")) return;
  try {
    await fetch(`/api/jds/${id}`, { method: "DELETE" });
    await loadHistory();
  } catch (err) {
    alert("Error deleting: " + err.message);
  }
}

function copyJD() {
  const text = $("#jd_text").textContent;
  navigator.clipboard.writeText(text).then(
    () => { $("#copy_jd").textContent = "Copied!"; setTimeout(() => $("#copy_jd").textContent = "Copy", 1200); },
    (err) => alert("Copy failed: " + err)
  );
}

async function downloadFile(id, fmt) {
  const res = await fetch(`/api/export/${id}?format=${fmt}`);
  if (!res.ok) { alert("Export failed"); return; }
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `jd-${id}.${fmt}`;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}

// --- Bindings ---
$("#generate").addEventListener("click", generate);
$("#scan_only").addEventListener("click", scanOnly);
$("#copy_jd").addEventListener("click", copyJD);
$("#download_md").addEventListener("click", () => {
  if (window._lastJD) downloadFile(window._lastJD, "md");
  else alert("Generate a JD first.");
});
$("#download_json").addEventListener("click", () => {
  if (window._lastJD) downloadFile(window._lastJD, "json");
  else alert("Generate a JD first.");
});

// Initial load
loadHistory();
