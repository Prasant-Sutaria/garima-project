"""Writes the usage-pattern JSON files and a self-contained HTML dashboard."""

from __future__ import annotations

import json
from pathlib import Path

from model_component import PATTERN_VERSION

CHART_JS_URL = "https://cdn.jsdelivr.net/npm/chart.js@4.4.6/dist/chart.umd.min.js"

_PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Mobile usage patterns</title>
<style>
  body { font-family: system-ui, sans-serif; margin: 2rem auto; max-width: 1080px; color: #1d1d1f; padding: 0 1rem; }
  h1 { font-size: 1.6rem; }
  h2 { margin-top: 2.5rem; border-bottom: 1px solid #ddd; padding-bottom: .3rem; }
  .banner { background: #fff4e5; border-left: 4px solid #f0a020; padding: .75rem 1rem; margin: 1rem 0; }
  .note { color: #555; font-size: .9rem; }
  .grid { display: grid; grid-template-columns: 1fr 1fr; gap: 1.5rem; }
  .card { border: 1px solid #e3e3e3; border-radius: 8px; padding: 1rem; }
  .hourly { grid-column: 1 / -1; overflow-x: auto; min-width: 0; }
  .hourly-plot { min-width: 760px; height: 380px; }
  table { border-collapse: collapse; width: 100%; font-size: .9rem; }
  th, td { border-bottom: 1px solid #eee; padding: .35rem .5rem; text-align: left; }
  @media (max-width: 800px) { .grid { grid-template-columns: 1fr; } }
  .heat { overflow-x: auto; margin-bottom: 1.5rem; }
  .heat table { width: auto; font-size: .75rem; }
  .heat th, .heat td { border: 1px solid #fff; padding: .3rem .35rem; text-align: center; min-width: 1.9rem; }
  .heat th.row { text-align: right; white-space: nowrap; }
  .heat h3 { font-size: 1rem; margin-bottom: .4rem; }
</style>
</head>
<body>
<h1>Mobile usage patterns</h1>
<p class="note">Pattern analysis only. Results describe groups of participants and are not diagnoses or clinical risk scores.</p>

<h2 id="real-heading">Daily pattern (real data)</h2>
<div id="real-body">
<div class="grid">
  <div class="card"><canvas id="weekdayChart"></canvas></div>
  <div class="card"><table id="metricsTable"></table></div>
</div>
</div>

<h2>Time of day and addiction type</h2>
<div class="banner">Synthetic data only. Addiction types come from daily minutes in eight app categories (gaming, binge watching, gambling, stock market, e-shopping, doom scrolling, social media, online dating). The real snapshots store only daily totals, so no real time-of-day pattern is shown here.</div>
<p class="note">The four dayparts are morning 06-11, afternoon 12-16, evening 17-20 and night 21-05. Night spans 9 hours and the others span 4 to 6, so compare the hourly heatmaps when judging intensity.</p>
<div id="tod-status"></div>
<div id="tod-body">
<p class="note">The hourly chart shows each app category's usage across all participants, not total phone usage for an addiction-type group. Hours are local time; stock-market activity follows weekday Indian market hours (09:15-15:30), with limited after-hours and weekend checking.</p>
<div class="grid">
  <div class="card hourly"><div class="hourly-plot"><canvas id="hourlyTypeChart"></canvas></div></div>
  <div class="card"><canvas id="daypartTypeChart"></canvas></div>
  <div class="card"><canvas id="categoryTypeChart"></canvas></div>
  <div class="card"><table id="typeTable"></table></div>
</div>
</div>

<h2>Heat maps: where usage is concentrated</h2>
<p class="note">Darker cells mean more screen time. Values are minutes per participant-day; "suppressed" rows have fewer than 5 participants.</p>
<div id="heatmaps"></div>

<script type="application/json" id="pattern-data">__DATA_JSON__</script>
<script src="__CHART_JS_URL__"></script>
<script>
(function () {
  const data = JSON.parse(document.getElementById("pattern-data").textContent);
  const palette = ["#2f6fdb", "#e0703a", "#2ca58d", "#9b59b6", "#c0392b", "#7f8c8d", "#f0a020", "#16a085", "#8e44ad", "#34495e"];
  const typeNames = {
    gaming: "Gaming", binge_watching: "Binge watching", gambling: "Gambling", stock_market: "Stock market",
    e_shopping: "E-shopping", doom_scrolling: "Doom scrolling", social_media: "Social media",
    online_dating: "Online dating", none: "No type flagged"
  };
  const categoryNames = Object.assign({ other: "Other apps" }, typeNames);
  const partNames = { morning: "Morning 06-11", afternoon: "Afternoon 12-16", evening: "Evening 17-20", night: "Night 21-05" };
  const hourLabels = Array.from({ length: 24 }, function (_, h) { return String(h).padStart(2, "0") + ":00"; });

  function text(parent, value) {
    const node = document.createElement("div");
    node.textContent = value;
    parent.appendChild(node);
  }
  function table(target, header, rows) {
    target.textContent = "";
    const thead = document.createElement("tr");
    header.forEach(function (h) { const th = document.createElement("th"); th.textContent = h; thead.appendChild(th); });
    target.appendChild(thead);
    rows.forEach(function (row) {
      const tr = document.createElement("tr");
      row.forEach(function (cell) { const td = document.createElement("td"); td.textContent = cell; tr.appendChild(td); });
      target.appendChild(tr);
    });
  }
  function pct(v) { return (v * 100).toFixed(1) + "%"; }
  function hh(h) { return h === null || h === undefined ? "-" : String(h).padStart(2, "0") + ":00"; }
  function nameOf(key, map) { return map[key] || key; }

  const real = data.real;
  if (real.status !== "ok") {
    document.getElementById("real-heading").hidden = true;
    document.getElementById("real-body").hidden = true;
  } else {
    new Chart(document.getElementById("weekdayChart"), {
      type: "bar",
      data: {
        labels: real.weekday_profile.map(function (d) { return d.weekday; }),
        datasets: [
          { label: "Observed mean (h/day)", data: real.weekday_profile.map(function (d) { return d.observed_mean_hours; }), backgroundColor: palette[0] },
          { label: "Model-learned effect (h/day)", type: "line", data: real.weekday_profile.map(function (d) { return d.model_effect_hours; }), borderColor: palette[1], backgroundColor: palette[1] }
        ]
      },
      options: { plugins: { title: { display: true, text: "Usage by weekday" } }, scales: { y: { title: { display: true, text: "hours" } } } }
    });
    table(document.getElementById("metricsTable"), ["Validation (grouped by participant)", "MAE (hours/day)"], [
      ["Model", real.metrics.model_mae_hours.toFixed(3)],
      ["Baseline: previous day", real.metrics.baseline_previous_day_mae_hours.toFixed(3)],
      ["Baseline: trailing 7-day mean", real.metrics.baseline_trailing_7day_mae_hours.toFixed(3)]
    ]);
  }

  const tod = data.time_of_day;
  const types = tod.by_primary_addiction_type || {};
  const visible = Object.keys(types).filter(function (k) { return !types[k].suppressed; });
  const dayparts = Object.keys(tod.dayparts || {});
  const categories = visible.length ? Object.keys(types[visible[0]].category_minutes_per_day) : [];

  text(document.getElementById("tod-status"), "Source: synthetic (" + tod.data_origin + "). " + tod.participants +
    " participants, " + tod.date_range[0] + " to " + tod.date_range[1] + ".");

  if (!visible.length) {
    document.getElementById("tod-body").hidden = true;
  } else {
    const categoryHours = tod.overall.category_hourly_minutes_per_day;
    const hourlyShare = function (minutes) {
      const total = minutes.reduce(function (a, b) { return a + b; }, 0);
      return minutes.map(function (v) { return total > 0 ? v / total * 100 : 0; });
    };
    new Chart(document.getElementById("hourlyTypeChart"), {
      type: "line",
      data: {
        labels: hourLabels,
        datasets: Object.keys(categoryHours).filter(function (k) { return k !== "other"; }).map(function (k, i) {
          return { label: nameOf(k, categoryNames), data: hourlyShare(categoryHours[k]), borderColor: palette[i % palette.length], backgroundColor: palette[i % palette.length], pointRadius: 0, tension: 0.3 };
        })
      },
      options: { maintainAspectRatio: false, plugins: { title: { display: true, text: "Share of screen time by hour, per app category (%)" } }, scales: { x: { ticks: { autoSkip: false, maxRotation: 0, font: { size: 10 } }, title: { display: true, text: "Hour (local time)" } }, y: { title: { display: true, text: "% of category's screen time" } } } }
    });
    new Chart(document.getElementById("daypartTypeChart"), {
      type: "bar",
      data: {
        labels: visible.map(function (k) { return nameOf(k, typeNames); }),
        datasets: dayparts.map(function (part, i) {
          return { label: nameOf(part, partNames), data: visible.map(function (k) { return types[k].daypart_shares[part] * 100; }), backgroundColor: palette[i % palette.length] };
        })
      },
      options: { indexAxis: "y", plugins: { title: { display: true, text: "Daypart share by addiction type (%)" } }, scales: { x: { stacked: true, max: 100 }, y: { stacked: true } } }
    });
    new Chart(document.getElementById("categoryTypeChart"), {
      type: "bar",
      data: {
        labels: visible.map(function (k) { return nameOf(k, typeNames); }),
        datasets: categories.map(function (cat, i) {
          return { label: nameOf(cat, categoryNames), data: visible.map(function (k) { return types[k].category_minutes_per_day[cat]; }), backgroundColor: palette[i % palette.length] };
        })
      },
      options: { indexAxis: "y", plugins: { title: { display: true, text: "Minutes per day by app category, per addiction type" } }, scales: { x: { stacked: true, title: { display: true, text: "minutes per day" } }, y: { stacked: true } } }
    });
  }

  table(document.getElementById("typeTable"),
    ["Addiction type", "Participants", "Mean h/day", "Peak daypart", "Peak hour", "Top category"],
    Object.keys(types).map(function (k) {
      const p = types[k];
      if (p.suppressed) { return [nameOf(k, typeNames), p.participants, "suppressed", "-", "-", "-"]; }
      const cats = p.category_minutes_per_day;
      const top = Object.keys(cats).reduce(function (a, b) { return cats[b] > cats[a] ? b : a; });
      return [nameOf(k, typeNames), p.participants, p.mean_daily_hours.toFixed(2), nameOf(p.peak_daypart, partNames), hh(p.peak_hour), nameOf(top, categoryNames)];
    }));

  function heatColour(value, max) {
    const t = max > 0 ? Math.min(value / max, 1) : 0;
    const light = 96 - t * 62;
    return "hsl(" + (48 - t * 48) + ", 90%, " + light + "%)";
  }
  function heatmap(spec, title, rowLabel, colLabel, digits) {
    const wrapper = document.createElement("div");
    wrapper.className = "heat card";
    const heading = document.createElement("h3");
    heading.textContent = title + " (" + spec.unit + ")";
    wrapper.appendChild(heading);
    const grid = document.createElement("table");
    const head = document.createElement("tr");
    head.appendChild(document.createElement("th"));
    spec.columns.forEach(function (c) { const th = document.createElement("th"); th.textContent = colLabel(c); head.appendChild(th); });
    grid.appendChild(head);
    const all = [].concat.apply([], spec.values.filter(Boolean)).filter(function (v) { return v !== null; });
    const max = all.length ? Math.max.apply(null, all) : 0;
    spec.rows.forEach(function (row, i) {
      const tr = document.createElement("tr");
      const th = document.createElement("th");
      th.className = "row";
      th.textContent = rowLabel(row);
      tr.appendChild(th);
      const values = spec.values[i];
      spec.columns.forEach(function (c, j) {
        const td = document.createElement("td");
        const value = values ? values[j] : null;
        if (value === null || value === undefined) {
          td.textContent = "-";
          td.title = "suppressed (n<5)";
        } else {
          td.textContent = value.toFixed(digits);
          td.style.background = heatColour(value, max);
          if (value / max > 0.6) { td.style.color = "#fff"; }
          td.title = rowLabel(row) + ", " + colLabel(c) + ": " + value.toFixed(2) + " " + spec.unit;
        }
        tr.appendChild(td);
      });
      grid.appendChild(tr);
    });
    wrapper.appendChild(grid);
    document.getElementById("heatmaps").appendChild(wrapper);
  }
  const hourColumn = function (h) { return String(h).padStart(2, "0"); };
  const heat = tod.heatmap_hour_by_addiction_type;
  if (heat) {
    heatmap({ rows: heat.rows, columns: heat.columns, values: heat.values, unit: heat.unit }, "Hour of day by addiction type",
      function (k) { return nameOf(k, typeNames); }, hourColumn, 1);
  }
  const overall = tod.overall;
  if (overall && !overall.suppressed) {
    const cdp = overall.category_daypart_minutes_per_day;
    heatmap({
      rows: categories,
      columns: dayparts,
      values: categories.map(function (cat) { return dayparts.map(function (part) { return cdp[cat][part]; }); }),
      unit: "minutes per participant-day"
    }, "App category by daypart, all participants",
      function (cat) { return nameOf(cat, categoryNames); }, function (part) { return nameOf(part, partNames); }, 1);
  }
})();
</script>
</body>
</html>
"""


def _safe_json(payload: object) -> str:
    """Serialise for embedding in a script tag; '</' cannot close the tag early."""
    return json.dumps(payload, separators=(",", ":"), allow_nan=False).replace("</", "<\\/")


def write_outputs(
    output_dir: Path,
    real_result: dict[str, object],
    time_of_day_result: dict[str, object],
    manifest: dict[str, object],
) -> None:
    data_dir = output_dir / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "real_daily_patterns.json").write_text(
        json.dumps(real_result, indent=2), encoding="utf-8"
    )
    (data_dir / "synthetic_time_of_day.json").write_text(
        json.dumps(time_of_day_result, indent=2), encoding="utf-8"
    )
    (output_dir / "run_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    combined = {"real": real_result, "time_of_day": time_of_day_result, "version": PATTERN_VERSION}
    html = _PAGE.replace("__DATA_JSON__", _safe_json(combined)).replace("__CHART_JS_URL__", CHART_JS_URL)
    (output_dir / "index.html").write_text(html, encoding="utf-8")
