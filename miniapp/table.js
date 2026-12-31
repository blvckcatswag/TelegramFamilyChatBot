"use strict";

const labels = {
  ru: {
    practice: "ТРЕНИРОВКА", welcome: "Стол ждёт тебя",
    enter: "Открой игру заново через тестового бота в Telegram.",
    launch: "Открыть в Telegram",
    title: "Семейный стол", round: "Раздача", demo: "ЛОКАЛЬНО", sandbox: "Демо",
    opening: "Стол с двумя ботами", perHand: "Твоя ставка", deal: "Раздать карты",
    hit: "Ещё", stand: "Хватит", double: "Удвоить", split: "Сплит", repeat: "Сыграть ещё",
    turn: "Твой ход", result: "Итог", seconds: "с", refresh: "Обновить",
    reset: "Пополнить до 5 000", invalid: "Чётное число от 2 до 10 000 000",
    low: "Не хватает фишек", left: "Останется", hidden: "Закрытая карта",
    changed: "Стол изменился. Проверь карты.", denied: "Ход недоступен",
    offline: "Нет ответа. Обнови стол.", loading: "Загружаю стол…",
  },
  uk: {
    practice: "ТРЕНУВАННЯ", welcome: "Стіл чекає на тебе",
    enter: "Відкрий гру знову через тестового бота в Telegram.",
    launch: "Відкрити в Telegram",
    title: "Сімейний стіл", round: "Роздача", demo: "ЛОКАЛЬНО", sandbox: "Демо",
    opening: "Стіл із двома ботами", perHand: "Твоя ставка", deal: "Роздати карти",
    hit: "Ще", stand: "Досить", double: "Подвоїти", split: "Спліт", repeat: "Зіграти ще",
    turn: "Твій хід", result: "Підсумок", seconds: "с", refresh: "Оновити",
    reset: "Поповнити до 5 000", invalid: "Парне число від 2 до 10 000 000",
    low: "Бракує фішок", left: "Залишиться", hidden: "Закрита карта",
    changed: "Стіл змінився. Перевір карти.", denied: "Хід недоступний",
    offline: "Немає відповіді. Онови стіл.", loading: "Завантажую стіл…",
  },
};

const el = id => document.getElementById(id);
const buttons = document.querySelectorAll("[data-action]");
const chips = document.querySelectorAll("[data-chip]");
const endpoint = "/api/v1/table";
const cloud = Boolean(el("sdk"));
const telegram = cloud ? window.Telegram?.WebApp : null;
const locale = String(telegram?.initDataUnsafe?.user?.language_code || navigator.language);
let lang = cloud ? (locale.startsWith("uk") ? "uk" : "ru") : (location.hash === "#uk" ? "uk" : "ru");
let token;
let state;
let renderedSeats;
let deadline = 0;
let busy = false;
let cooldown;
let message = "loading";
let nextSync = 0;

function signed(n) {
  return n > 0 ? "+" + n : String(n);
}

function node(className, text = "") {
  const span = document.createElement("span");
  span.className = className;
  span.textContent = text;
  return span;
}

function cards(hand, hidden = false) {
  const row = node("cards");
  for (const value of hand.cards) {
    const suit = value.slice(-1);
    const card = node("♥♦".includes(suit) ? "card red" : "card", value.slice(0, -1));
    const symbol = document.createElement("b");
    symbol.textContent = suit;
    card.append(symbol);
    row.append(card);
  }
  if (hidden) {
    const back = node("card back");
    back.setAttribute("aria-label", labels[lang].hidden);
    row.append(back);
  }
  return row;
}

function renderSeats() {
  const playing = state.phase === "play";
  [state.dealer, ...state.guests].forEach((hand, i) => {
    el(["dealer", "left", "right"][i]).replaceChildren(
      cards(hand, playing && i === 0), node("total", hand.score)
    );
  });
  el("hands").replaceChildren(...state.hands.map((hand, i) => {
    const box = node(i === state.active ? "hand active" : "hand");
    const stake = node("stake", hand.score + " · ");
    if (playing) stake.append(node("coin"), String(hand.stake));
    else stake.append(signed(hand.delta));
    box.append(cards(hand), stake);
    return box;
  }));
  el("status").textContent = playing ? labels[lang].turn : labels[lang].result;
  el("timer").classList.toggle("result", !playing);
  if (!playing) el("timer").textContent = signed(state.delta);
}

function renderTime() {
  el("timer").textContent = Math.max(0, Math.ceil((deadline - Date.now()) / 1000))
    + " " + labels[lang].seconds;
}

function locked() {
  return busy || cooldown !== undefined || message === "offline";
}

function updateControls() {
  el("refresh").disabled = busy;
  buttons.forEach(button => button.disabled = locked());
  renderStake();
}

function renderStake() {
  if (state?.phase !== "lobby") return;
  const t = labels[lang];
  const value = el("stake").value.trim();
  const stake = Number(value);
  const invalid = !/^\d+$/.test(value) || stake < 2 || stake > 10000000 || stake % 2 !== 0;
  const low = stake > state.balance;
  el("reserve").textContent = invalid ? t.invalid : low ? t.low : t.left + " · " + (state.balance - stake);
  el("stake").setAttribute("aria-invalid", String(invalid || low));
  document.querySelector('[data-action="deal"]').disabled = locked() || invalid || low;
  chips.forEach(chip => {
    chip.disabled = Number(chip.dataset.chip) > state.balance;
    chip.setAttribute("aria-pressed", String(Number(chip.dataset.chip) === stake));
  });
}

function render() {
  const t = labels[lang];
  document.documentElement.lang = lang;
  document.title = t.title;
  document.querySelectorAll("[data-t]").forEach(item => item.textContent = t[item.dataset.t]);
  if (cloud) document.querySelector(".demo").textContent = t.practice;
  el("language").textContent = lang === "ru" ? "UK" : "RU";
  el("notice").hidden = !message;
  el("notice").textContent = t[message] || "";
  updateControls();
  if (!state) return;
  document.querySelector("main").classList.remove("waiting");
  el("round").textContent = t.round + " " + state.round;
  el("balance").textContent = state.balance.toLocaleString(lang);
  buttons.forEach(button => {
    button.hidden = !state.actions.includes(button.dataset.action);
    if (button.dataset.action === "repeat" && state.balance < 2) button.textContent = t.reset;
  });
  el("betting").hidden = state.phase !== "lobby";
  if (state.phase === "lobby") return;
  // Сохраняем прокрутку длинных рук между фоновыми опросами.
  if (renderedSeats?.version !== state.version || renderedSeats.lang !== lang) {
    renderSeats();
    renderedSeats = { version: state.version, lang };
  }
  if (state.phase === "play") renderTime();
}

function requestLaunch() {
  token = undefined;
  state = undefined;
  message = "";
  document.querySelector("main").classList.add("waiting");
  el("betting").hidden = false;
  el("login").hidden = false;
}

async function sync(action = "") {
  if (!el("login").hidden || busy || (action && locked())) return;
  busy = true;
  updateControls();
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 5000);
  try {
    if (cloud && !token) {
      if (!telegram?.initData) return requestLaunch();
      const session = await fetch("/api/v1/session", {
        method: "POST", signal: controller.signal,
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ initData: telegram.initData }),
      });
      if (session.status === 401) return requestLaunch();
      if (!session.ok) throw new Error();
      token = (await session.json()).token;
    }
    const options = { signal: controller.signal, headers: {} };
    if (cloud) options.headers.Authorization = "Bearer " + token;
    if (action) {
      const command = { version: state.version, action };
      if (action === "deal") command.stake = Number(el("stake").value);
      options.method = "POST";
      options.headers["Content-Type"] = "application/json";
      options.body = JSON.stringify(command);
    }
    const response = await fetch(endpoint + (action ? "/actions" : ""), options);
    if (response.status === 401) return requestLaunch();
    if (![200, 409, 422].includes(response.status)) throw new Error();
    const latest = await response.json();
    message = response.status === 409 ? "changed" : response.status === 422 ? "denied" : "";
    const changed = state && latest.version !== state.version;
    state = latest;
    deadline = Date.now() + (state.remaining || 0) * 1000;
    if (action || changed) {
      clearTimeout(cooldown);
      cooldown = setTimeout(() => {
        cooldown = undefined;
        updateControls();
      }, 350);
    }
    nextSync = Date.now() + 3000;
  } catch {
    message = "offline";
    nextSync = Date.now() + 8000;
  } finally {
    clearTimeout(timeout);
    busy = false;
    render();
  }
}

el("stake").oninput = renderStake;
chips.forEach(chip => chip.onclick = () => {
  el("stake").value = chip.dataset.chip;
  renderStake();
});
buttons.forEach(button => button.onclick = () => sync(button.dataset.action));
el("language").onclick = () => {
  lang = lang === "ru" ? "uk" : "ru";
  if (!cloud) history.replaceState(null, "", "#" + lang);
  render();
};
el("refresh").onclick = () => sync();
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) sync();
});
setInterval(() => {
  if (document.hidden || busy || !el("login").hidden) return;
  const playing = state?.phase === "play";
  if (playing) renderTime();
  if (Date.now() >= nextSync || (playing && message !== "offline" && Date.now() >= deadline)) sync();
}, 250);
render();
telegram?.ready();
telegram?.expand();
sync();
