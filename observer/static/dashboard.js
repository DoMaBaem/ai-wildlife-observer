import {LiveSensorHistory} from "./live-history.mjs";
import {createSkeletonBox, removeStyles} from "./lib/skullet-0.0.3/index.mjs";

const find = (selector) => document.querySelector(selector);
const all = (selector) => [...document.querySelectorAll(selector)];
const wsPort = document.body.dataset.mqttPort;
const toggle = find("#toggle");
const commandFeedback = find("#command-feedback");
const speciesLabels = new Map(all('#records-form select[name="species"] option')
  .map((option) => [option.value, option.textContent]));
const timeKst = new Intl.DateTimeFormat("ko-KR", {
  hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false, timeZone: "Asia/Seoul"
});
const dateKst = new Intl.DateTimeFormat("sv-SE", {
  year: "numeric", month: "2-digit", day: "2-digit", timeZone: "Asia/Seoul"
});
const modes = {
  off: "자동 추적 꺼짐", waiting: "관심종 대기 중", occluded: "대상 일시 가림",
  tracking: "자동 추적 중", searching: "대상 재탐색 중", camera_error: "카메라 오류"
};
const sensorCards = all("[data-sensor]");
const seriesKeys = sensorCards.map((card) => card.dataset.sensor);
const live = new LiveSensorHistory(seriesKeys);
const chartCaption = document.createElement("p");
chartCaption.className = "chart-caption";
find("#sensor-feedback").before(chartCaption);
const periodLabels = {
  live: "최근 측정 20회 · 지수이동평균(EMA)",
  day: "최근 30일 · 일평균과 최저–최고 범위",
  week: "최근 12주 · 주평균과 최저–최고 범위",
  month: "최근 12개월 · 월평균과 최저–최고 범위"
};
chartCaption.textContent = "숫자는 최신 측정값 · " + periodLabels.live;
for (const card of sensorCards) {
  const value = card.querySelector("[data-value]");
  value.setAttribute("aria-busy", "true");
  value.setAttribute("aria-label", "첫 센서 측정값 수신 대기");
  const box = createSkeletonBox({width: "2.4em", height: ".7em", radius: 3});
  box.setAttribute("aria-hidden", "true");
  value.replaceChildren(box);
}
const seenEvents = new Set();
const charts = new Map();
let lastState;
let mqtt;
let connected = false;
let pending;
let period = "live";
let historyRequest = 0;
let recordRequest = 0;
let speciesChoices = [];
const photoDialog = find("#observation-photo");

function formatTime(value) {
  return value ? timeKst.format(new Date(value)) : "–";
}

async function request(path, body) {
  const options = body === undefined ? {} : {
    method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)
  };
  const response = await fetch(path, options);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || "요청을 처리하지 못했어요.");
  return data;
}

function updateControls() {
  const busy = !connected || !lastState || Boolean(pending);
  for (const element of [toggle, ...all("[data-direction]")]) {
    element.disabled = busy || lastState.motion_ready === false;
  }
}

function renderState(state) {
  if (!state) return;
  const targets = state.interest_species ?? (state.target_species ? [state.target_species] : []);
  if (!lastState || JSON.stringify(targets) !== JSON.stringify(lastState.interest_species ??
      (lastState.target_species ? [lastState.target_species] : []))) {
    const items = (targets.length ? targets : ["등록 없음"]).map((name) => {
      const item = document.createElement("li");
      item.textContent = speciesLabels.get(name) || name;
      return item;
    });
    find("#target-species").replaceChildren(...items);
  }
  lastState = state;
  toggle.textContent = state.auto_enabled ? "켜짐" : "꺼짐";
  toggle.setAttribute("aria-pressed", String(state.auto_enabled));
  const badge = find("#mode");
  badge.dataset.mode = state.mode;
  badge.textContent = modes[state.mode] ?? state.mode;
  let position = "서보 보정 필요";
  if (state.motion_ready !== false) {
    position = state.pan_us != null && state.tilt_us != null
      ? `팬 ${state.pan_us} µs · 틸트 ${state.tilt_us} µs`
      : `팬 ${state.pan_deg}° · 틸트 ${state.tilt_deg}°`;
  }
  find("#angles").textContent = position;
  const cameraState = find("#camera-state");
  cameraState.textContent = state.camera_ok
    ? (state.mode === "tracking" ? "추적 ID " + state.track_id : cameraState.dataset.readyLabel)
    : "카메라 프레임 대기 중";
  if (pending && pending.id === state.applied_request_id) {
    finishCommand("적용됐어요.");
  }
  updateControls();
}

function finishCommand(message) {
  if (pending) clearTimeout(pending.timeout);
  pending = undefined;
  commandFeedback.textContent = message;
  updateControls();
}

async function command(action, values) {
  if (!connected || pending) return;
  const id = Array.from(crypto.getRandomValues(new Uint32Array(4)), (word) => word.toString(16)).join("-");
  const body = {request_id: id, action, ...values};
  commandFeedback.textContent = "적용 대기 중…";
  pending = {id, timeout: setTimeout(() => finishCommand("명령 적용 응답이 없어요."), 5500)};
  updateControls();
  try {
    if (wsPort) {
      const message = new Paho.Message(JSON.stringify(body));
      message.destinationName = "wildlife/cmd";
      message.qos = 1;
      mqtt.send(message);
    } else {
      renderState(await request("/api/demo/command", body));
    }
  } catch (error) {
    finishCommand(error.message);
  }
}

function showAppearance(event) {
  if (seenEvents.has(event.event_id)) return;
  seenEvents.add(event.event_id);
  if (seenEvents.size > 300) seenEvents.delete(seenEvents.values().next().value);
  find("#appearance").textContent =
    (speciesLabels.get(event.species) || event.species) + " 출현 · " + formatTime(event.observed_at);
  getRecords();
}

function connection(status) {
  connected = status;
  const transport = wsPort ? "MQTT" : "로컬";
  find("#connection").textContent = document.body.dataset.device + " · " + transport + (connected ? " 연결" : " 끊김");
  find("#connection").dataset.connected = String(connected);
  updateControls();
}

async function pollDemo() {
  try {
    const result = await request("/api/demo/state");
    connection(true);
    renderState(result.state);
    receiveSamples(result.telemetry);
    result.appearances.forEach(showAppearance);
  } catch {
    connection(false);
  } finally {
    setTimeout(pollDemo, 1000);
  }
}

function startMqtt() {
  if (!window.Paho) {
    find("#connection").textContent = "Paho MQTT 라이브러리를 불러오지 못했어요.";
    return;
  }
  const scheme = location.protocol === "https:" ? "wss://" : "ws://";
  const url = scheme + location.hostname + ":" + wsPort + "/mqtt";
  const clientId = "wildlife-web-" + Math.random().toString(36).slice(2, 13);
  mqtt = new Paho.Client(url, clientId);
  mqtt.onConnected = () => {
    mqtt.subscribe("wildlife/state", {qos: 1});
    mqtt.subscribe("wildlife/telemetry", {qos: 0});
    mqtt.subscribe("wildlife/appearance", {qos: 1});
    connection(true);
    primeTelemetry();
    getRecords();
  };
  mqtt.onConnectionLost = () => connection(false);
  mqtt.onMessageArrived = (message) => {
    try {
      const data = JSON.parse(message.payloadString);
      if (message.destinationName === "wildlife/state") renderState(data);
      if (message.destinationName === "wildlife/telemetry") receiveSamples([data]);
      if (message.destinationName === "wildlife/appearance") showAppearance(data);
    } catch (error) {
      console.warn("MQTT message could not be processed", error);
    }
  };
  const connect = () => {
    mqtt.connect({timeout: 5, reconnect: true, onFailure: () => {
      connection(false);
      setTimeout(connect, 3000);
    }});
  };
  connect();
}

function displayValue(key, value) {
  if (value === null || value === undefined) return null;
  return key === "light_adc" ? 100 * value / 4095 : value;
}

function receiveSamples(samples) {
  if (!live.merge(samples)) return;
  const latest = live.rows.at(-1);
  for (const card of sensorCards) {
    const value = displayValue(card.dataset.sensor, latest[card.dataset.sensor]);
    card.querySelector("[data-value]").textContent = value === null ? "–" : value.toFixed(1);
  }
  if (period === "live") renderCharts([]);
}

async function primeTelemetry() {
  try {
    const history = await request("/api/sensors/history?period=live");
    receiveSamples(history.items);
  } catch {
    find("#sensor-feedback").textContent = "센서 이력을 불러오지 못했어요.";
  } finally {
    for (const value of all("[data-value][aria-busy]")) {
      if (value.firstElementChild) value.textContent = "–";
      value.removeAttribute("aria-busy");
      value.removeAttribute("aria-label");
      removeStyles();
    }
    if (period === "live" && !live.rows.length) renderCharts([]);
  }
}

function labelTimeAxis(scale) {
  const ticks = scale.ticks;
  const limit = scale.chart.width < 275 ? 2 : 4;
  if (ticks.length > limit) {
    scale.ticks = Array.from({length: limit}, (_, i) => ticks[Math.round(i * (ticks.length - 1) / (limit - 1))]);
  }
}

function renderCharts(items) {
  if (!window.Chart) {
    find("#sensor-feedback").textContent = "Chart.js를 불러오지 못했어요.";
    return;
  }
  const realtime = period === "live";
  Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
  const entries = live.rows;
  const labels = realtime ? entries.map((row) => formatTime(row.sampled_at))
    : items.map((row) => period === "month" ? row.start.slice(0, 7) : row.start);
  seriesKeys.forEach((key, index) => {
    const card = sensorCards[index];
    const color = getComputedStyle(card).getPropertyValue("--series").trim();
    const data = realtime ? entries.map((sample) => displayValue(key, sample.smoothed[key]))
      : items.map((row) => displayValue(key, row[key].avg));
    const datasets = [{label: realtime ? "EMA" : "평균", data, borderColor: color,
      backgroundColor: color, borderWidth: 2, pointRadius: realtime ? 1.7 : 3.5,
      pointHoverRadius: 5, spanGaps: false}];
    if (!realtime) {
      datasets.push({type: "bar", label: "최저–최고", order: 1, backgroundColor: color + "42",
        maxBarThickness: 16, data: items.map((row, i) => {
          const {min, max} = row[key];
          return {x: labels[i], y: min == null || max == null ? null : [displayValue(key, min), displayValue(key, max)]};
        })});
    }
    const canvas = card.querySelector("canvas");
    const count = data.filter((v) => v != null).length;
    canvas.setAttribute("aria-label", card.querySelector("h3").textContent + " · " + periodLabels[period] + " · 유효 구간 " + count + "개");
    card.querySelector(".chart-wrap").dataset.empty = String(!count);
    if (charts.has(key)) {
      const chart = charts.get(key);
      chart.data = {labels, datasets};
      chart.options.scales.x.offset = !realtime;
      chart.update("none");
    } else {
      const chart = new Chart(canvas, {
        type: "line", data: {labels, datasets},
        options: {animation: false, maintainAspectRatio: false, plugins: {legend: {display: false},
          tooltip: {callbacks: {label: (ctx) => {
            const unit = card.querySelector(".value small").textContent;
            const values = ctx.dataset.type === "bar" ? ctx.raw.y : [ctx.parsed.y];
            return values ? ctx.dataset.label + "  " + values.map((v) => v.toFixed(2)).join("–") + " " + unit : "";
          }}}},
          interaction: {mode: "index", intersect: false},
          scales: {
            x: {offset: !realtime, grid: {display: false}, border: {display: false}, afterBuildTicks: labelTimeAxis,
              ticks: {color: "#58685e", autoSkip: false, maxRotation: 0, font: {size: 10}}},
            y: {beginAtZero: false, grid: {color: "#dce5dd"}, border: {display: false},
              ticks: {color: "#58685e", maxTicksLimit: 4, font: {size: 10}}}
          }}
      });
      charts.set(key, chart);
    }
  });
}

async function changePeriod(selection) {
  period = selection;
  chartCaption.textContent = "숫자는 최신 측정값 · " + periodLabels[selection];
  const current = ++historyRequest;
  for (const button of all("[data-period]")) {
    button.setAttribute("aria-pressed", String(button.dataset.period === period));
  }
  find("#sensor-feedback").textContent = "";
  if (period === "live") {
    renderCharts([]);
    return;
  }
  try {
    const data = await request("/api/sensors/history?period=" + selection);
    if (current === historyRequest) renderCharts(data.items);
  } catch (error) {
    if (current === historyRequest) {
      renderCharts([]);
      find("#sensor-feedback").textContent = error.message;
    }
  }
}

async function getRecords() {
  const current = ++recordRequest;
  const form = find("#records-form");
  const date = form.elements.date.value;
  if (!date) return;
  const filterLabel = form.elements.species.selectedOptions[0].textContent;
  const params = new URLSearchParams({date, species: form.elements.species.value});
  const feedback = find("#records-feedback");
  try {
    const {items} = await request("/api/observations?" + params);
    if (current !== recordRequest) return;
    const lastSeen = items.reduce((last, item) => item.last_seen_at > last ? item.last_seen_at : last, "");
    const latestTime = lastSeen ? dateKst.format(new Date(lastSeen)) + " " + formatTime(lastSeen) : "–";
    find("#records-summary").textContent =
      date + " · " + filterLabel + " · 출현 " + items.length + "건 · 마지막 관측 " + latestTime;
    const rows = items.map((item) => {
      const row = document.createElement("tr");
      const label = speciesLabels.get(item.species) || item.species;
      const values = [label,
        formatTime(item.first_seen_at), formatTime(item.last_seen_at),
        (item.confidence * 100).toFixed(1) + "%", item.first_tracked_at ? "추적함" : "–"];
      for (const value of values) row.insertCell().textContent = value;
      const picture = row.insertCell();
      if (item.image_url) {
        const button = document.createElement("button");
        button.type = "button";
        button.dataset.photoId = item.observation_events_id;
        const caption = label + " · " + formatTime(item.first_seen_at) + " 관측 사진";
        button.textContent = "보기";
        button.setAttribute("aria-label", caption + " 보기");
        button.setAttribute("aria-haspopup", "dialog");
        button.addEventListener("click", () => {
          find("#photo-title").textContent = caption;
          const image = find("#photo-image");
          image.alt = caption;
          image.src = item.image_url;
          photoDialog.dataset.photoId = button.dataset.photoId;
          photoDialog.showModal();
        });
        picture.append(button);
      } else picture.textContent = "–";
      return row;
    });
    const focusedPhoto = document.activeElement?.closest("#observation-list [data-photo-id]");
    find("#observation-list").replaceChildren(...rows);
    if (focusedPhoto) restorePhotoFocus(focusedPhoto.dataset.photoId);
    feedback.textContent = rows.length ? "" : "이 날짜의 관측 기록이 없어요.";
  } catch (error) {
    if (current === recordRequest) feedback.textContent = error.message;
  }
}

function restorePhotoFocus(id) {
  const button = all("#observation-list [data-photo-id]").find((element) => element.dataset.photoId === id);
  (button || find("#records-title")).focus({preventScroll: true});
}

photoDialog.addEventListener("close", () => restorePhotoFocus(photoDialog.dataset.photoId));

toggle.addEventListener("click", () => command("set_auto", {enabled: !lastState.auto_enabled}));
for (const button of all("[data-direction]")) {
  button.addEventListener("click", () => command("move_camera", {direction: button.dataset.direction}));
}
for (const button of all("[data-period]")) {
  button.addEventListener("click", () => changePeriod(button.dataset.period));
}

function followAgentConversation(conversation, update) {
  const atBottom = conversation.scrollHeight - conversation.clientHeight - conversation.scrollTop < 24;
  update();
  if (atBottom) conversation.scrollTop = conversation.scrollHeight;
}

function revealAgentReply(reply, text, conversation) {
  const characters = Array.from(text);
  if (matchMedia("(prefers-reduced-motion: reduce)").matches || characters.length < 2) {
    followAgentConversation(conversation, () => { reply.textContent = text; });
    return Promise.resolve();
  }
  const duration = Math.min(1600, characters.length * 28);
  const started = performance.now();
  return new Promise((resolve) => {
    const reveal = (now) => {
      const shown = Math.min(characters.length, 1 + Math.floor((now - started) * characters.length / duration));
      followAgentConversation(conversation, () => { reply.textContent = characters.slice(0, shown).join(""); });
      if (shown === characters.length) resolve();
      else requestAnimationFrame(reveal);
    };
    requestAnimationFrame(reveal);
  });
}

find("#agent-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const input = form.elements.message;
  const button = form.querySelector("button");
  if (button.disabled) return;
  const conversation = find("#agent-conversation");
  const announcement = find("#agent-announcement");
  const choices = find("#species-choices");
  const message = input.value.trim();
  if (!message) return;
  const selected = speciesChoices.find((choice) => [choice.species, choice.label]
    .some((name) => name?.toLowerCase() === message.toLowerCase()));
  const requestMessage = selected?.message ?? message;
  speciesChoices = [];
  const prompt = document.createElement("p");
  prompt.className = "prompt-sample";
  prompt.textContent = message;
  const answer = document.createElement("p");
  answer.className = "reply";
  answer.textContent = "요청 처리 중…";
  choices.replaceChildren();
  conversation.append(prompt, answer, choices);
  conversation.scrollTop = conversation.scrollHeight;
  announcement.textContent = answer.textContent;
  input.value = "";
  button.disabled = true;
  try {
    const result = await request("/api/agent", {message: requestMessage});
    await revealAgentReply(answer, result.answer, conversation);
    announcement.textContent = result.answer;
    speciesChoices = result.species_choices ?? [];
    const options = speciesChoices.map((choice) => {
      const option = document.createElement("button");
      option.type = "button";
      option.textContent = choice.label;
      option.addEventListener("click", () => {
        input.value = choice.message;
        form.requestSubmit();
      });
      return option;
    });
    followAgentConversation(conversation, () => choices.replaceChildren(...options));
  } catch (error) {
    followAgentConversation(conversation, () => { answer.textContent = error.message; });
    announcement.textContent = error.message;
    if (!input.value) input.value = requestMessage;
  } finally {
    button.disabled = false;
  }
});
find("#records-form").addEventListener("submit", (event) => {
  event.preventDefault();
  getRecords();
});
find("#records-form").elements.date.value = dateKst.format(new Date());
getRecords();
setInterval(getRecords, 6000);
primeTelemetry().finally(() => {
  if (wsPort) startMqtt();
  else pollDemo();
});
