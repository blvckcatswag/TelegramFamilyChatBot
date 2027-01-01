"use strict";

const labels = {
  ru: {
    duel: "Дуэль", opponent: "Соперник в этом чате", confirmDuel: "Отправить вызов в чат",
    conditions: "Шансы 50/50. Проигравшему — мут на 30 мин. Администратору — штраф 10% свободного баланса, минимум 100, без ухода в минус. При повторном проигрыше наказание удваивается.",
    duelMissing: "Не удалось загрузить дуэль. Открой карточку заново в чате.",
    duelDenied: "Вызов недоступен. Попробуй /duel ответом на сообщение соперника в чате.",
    choose: "Выбери чат", reselect: "Список изменился. Выбери чат заново.", soloButton: "Одиночная", tableButton: "Общий стол", train: "Тренировка",
    publish: "Новая игра появится в выбранном чате. Для другой группы открой приложение заново.",
    resume: "Продолжить", join: "К столу", noRooms: "Вызови /blackjack в нужном чате.",
    table: "ОБЩИЙ СТОЛ", solo: "СОЛО", me: "Ты", start: "Начать", leave: "Выйти",
    bet: "Поставить", changeBet: "Изменить", players: "За столом", wait: "Ждём игроков",
    playing: "Ходит", full: "Свободных мест нет", closed: "Игра завершена. Открой /blackjack в чате.",
    unavailable: "Ставки недоступны", forbidden: "Нет доступа. Открой новую карточку /blackjack в своём чате.",
    profile: "Профиль", wins: "Победы", losses: "Поражения", draws: "Ничьи", total: "Сыграно рук", rate: "Доля побед",
    archive: "До 30 раздач этого чата за 30 дней. Таймер не останавливается.",
    tip: "Для игры на фишки чата открой /blackjack в чате.",
    history: "История", close: "Закрыть", empty: "Завершённых раздач пока нет.",
    dealer: "Дилер", hand: "Рука", stake: "Ставка", balance: "Баланс", timeout: "Время вышло",
    win: "Победа", loss: "Поражение", draw: "Ничья", historyError: "Не удалось загрузить историю. Открой её ещё раз.",
    retention: "Последние 10 раздач тренировки. Таймер хода продолжает идти.",
    practice: "ТРЕНИРОВКА", welcome: "Стол ждёт тебя",
    enter: "Открой игру заново через бота в Telegram.",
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
    duel: "Дуель", opponent: "Суперник у цьому чаті", confirmDuel: "Надіслати виклик у чат",
    conditions: "Шанси 50/50. Переможеному — мут на 30 хв. Адміністратору — штраф 10% вільного балансу, мінімум 100, без виходу в мінус. За повторну поразку покарання подвоюється.",
    duelMissing: "Не вдалося завантажити дуель. Відкрий картку знову в чаті.",
    duelDenied: "Виклик недоступний. Спробуй /duel у відповідь на повідомлення суперника в чаті.",
    choose: "Вибери чат", reselect: "Список змінився. Вибери чат знову.", soloButton: "Одиночна", tableButton: "Спільний стіл", train: "Тренування",
    publish: "Нова гра з’явиться у вибраному чаті. Для іншої групи відкрий застосунок знову.",
    resume: "Продовжити", join: "До столу", noRooms: "Виклич /blackjack у потрібному чаті.",
    table: "СПІЛЬНИЙ СТІЛ", solo: "СОЛО", me: "Ти", start: "Почати", leave: "Вийти",
    bet: "Поставити", changeBet: "Змінити", players: "За столом", wait: "Чекаємо на гравців",
    playing: "Ходить", full: "Вільних місць немає", closed: "Гру завершено. Відкрий /blackjack у чаті.",
    unavailable: "Ставки недоступні", forbidden: "Немає доступу. Відкрий нову картку /blackjack у своєму чаті.",
    profile: "Профіль", wins: "Перемоги", losses: "Поразки", draws: "Нічиї", total: "Зіграно рук", rate: "Частка перемог",
    archive: "До 30 роздач цього чату за 30 днів. Відлік часу триває.",
    tip: "Для гри на фішки чату відкрий /blackjack у чаті.",
    history: "Історія", close: "Закрити", empty: "Завершених роздач поки немає.",
    dealer: "Дилер", hand: "Рука", stake: "Ставка", balance: "Баланс", timeout: "Час вийшов",
    win: "Перемога", loss: "Поразка", draw: "Нічия", historyError: "Не вдалося завантажити історію. Відкрий її ще раз.",
    retention: "Останні 10 роздач тренування. Таймер ходу продовжує відлік.",
    practice: "ТРЕНУВАННЯ", welcome: "Стіл чекає на тебе",
    enter: "Відкрий гру знову через бота в Telegram.",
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
let forbidden = false;
const table = document.querySelector(".table");
let state;
let renderedSeats;
let deadline = 0;
let busy = false;
let background;
let historyRequest;
const dialog = el("historyDialog");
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

function renderPlayers() {
  const t = labels[lang];
  const list = el("players");
  list.hidden = state.mode !== "table";
  if (list.hidden) return;
  const seats = state.players.map(player => {
    const box = node("player" + (player.turn ? " current" : ""));
    const name = (player.host ? "♛ " : "") + (player.me ? t.me : player.name);
    box.append(node("name", (player.turn ? "▶ " : "") + name), node("buyin", "● " + player.stake));
    player.hands.forEach((hand, index) => {
      const active = player.active === index;
      const row = node("summary" + (active ? " currentHand" : ""));
      const score = hand.score + (hand.delta == null ? "" : " · " + signed(hand.delta));
      row.append(node("ranks", hand.cards.join(" ")), node("points", (active ? "▸ " : "") + score));
      box.append(row);
    });
    return box;
  });
  list.replaceChildren(...seats);
  if (!seats.length) list.append(node("placeholder", t.wait));
}

function renderSeats() {
  renderPlayers();
  if (state.phase === "lobby" || state.phase === "closed") return;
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
  const t = labels[lang];
  const current = state.players?.find(player => player.turn);
  el("status").textContent = !playing ? t.result : current && !current.me
    ? t.playing + " · " + current.name : t.turn;
  el("timer").classList.toggle("result", !playing);
  if (!playing) el("timer").textContent = state.delta == null ? "" : signed(state.delta);
}

function renderTime() {
  const text = Math.max(0, Math.ceil((deadline - Date.now()) / 1000))
    + " " + labels[lang].seconds;
  const timer = state.phase === "play" ? el("timer") : el("clock");
  if (timer.textContent !== text) timer.textContent = text;
}

function locked() {
  return busy || cooldown !== undefined || message === "offline" || message === "duelMissing";
}

function updateControls() {
  el("refresh").disabled = busy;
  el("history").disabled = !state || busy;
  buttons.forEach(button => button.disabled = locked());
  renderStake();
  if (state?.mode === "choose") chooseRoom();
}

function myBet() {
  return state.mode === "table" ? state.players.find(player => player.me)?.stake || 0 : 0;
}

function renderStake() {
  if (state?.phase !== "lobby") return;
  const t = labels[lang];
  const value = el("stake").value.trim();
  const stake = Number(value);
  const invalid = !/^\d+$/.test(value) || stake < 2 || stake > 10000000 || stake % 2 !== 0;
  const available = state.balance + myBet();
  const low = stake > available;
  el("reserve").textContent = invalid ? t.invalid : low ? t.low : t.left + " · " + (available - stake);
  el("stake").setAttribute("aria-invalid", String(invalid || low));
  for (const button of buttons) {
    if (["deal", "bet"].includes(button.dataset.action)) button.disabled = locked() || invalid || low;
  }
  chips.forEach(chip => {
    chip.disabled = Number(chip.dataset.chip) > available;
    chip.setAttribute("aria-pressed", String(Number(chip.dataset.chip) === stake));
  });
}

function selectedRoom() {
  return state.rooms?.find(room => room.key === el("room").value);
}

function chooseRoom() {
  const room = selectedRoom();
  const t = labels[lang];
  el("openDuel").hidden = room?.table == null || !state.actions.includes("duel");
  el("openDuel").disabled = locked() || !room?.enabled;
  el("confirmDuel").disabled = el("openDuel").disabled;
  if (room?.key !== challenge.dataset.room || state.version !== challenge.dataset.version) challenge.close();
  el("room").hidden = !state.rooms.length;
  el("roomHint").textContent = room ? t.publish : (state.rooms.length ? t.reselect : t.noRooms);
  el("balance").textContent = room ? room.balance.toLocaleString(lang) : "—";
  for (const action of ["solo", "table"]) {
    const button = document.querySelector('[data-action="' + action + '"]');
    button.hidden = !room || room[action] == null || !state.actions.includes(action);
    const resume = action === "solo" ? t.resume : t.join;
    button.textContent = room?.[action] ? resume : t[action + "Button"];
    button.disabled = locked() || !room || (!room.enabled && !room[action]);
  }
}

function renderMode() {
  const t = labels[lang];
  const lobby = state.phase === "lobby";
  const closed = state.phase === "closed";
  const choosing = state.mode === "choose";
  table.dataset.mode = state.mode || "practice";
  table.dataset.phase = state.phase;
  document.querySelector(".demo").textContent = state.mode ? t[state.mode] : cloud ? t.practice : t.demo;
  el("profile").hidden = !state.profile;
  el("retention").textContent = state.mode ? t.archive : t.retention;
  el("clock").hidden = !(state.mode && (lobby || (state.mode === "table" && state.phase === "result")));
  const stakeAllowed = state.actions.includes("deal") || state.actions.includes("bet");
  el("betting").hidden = !lobby || !stakeAllowed;
  if (lobby && state.mode) {
    el("betting").querySelector("h2").textContent = state.mode === "solo" ? t.perHand : t.players + " · " + state.players.length + "/6";
    document.querySelector('[data-action="bet"]').textContent = myBet() ? t.changeBet : t.bet;
  }
  let hint = "";
  if (closed) hint = t.closed;
  else if (lobby && !stakeAllowed) hint = state.players?.length === 6 ? t.full : t.unavailable;
  else if (lobby && !state.mode) hint = t.tip;
  el("hint").hidden = !hint;
  el("hint").textContent = hint;
  el("round").hidden = state.mode === "solo";
  el("round").textContent = closed || choosing || state.mode === "solo" ? "" : t.round + " " + state.round;
  el("chooser").hidden = !choosing;
  if (!choosing) el("openDuel").hidden = true;
  el("history").hidden = choosing;
  if (choosing) {
    const select = el("room");
    const previous = select.options.length ? select.value : state.rooms[0]?.key;
    const options = state.rooms.map(room => new Option(room.title, room.key));
    if (!state.rooms.some(room => room.key === previous)) {
      const prompt = new Option(t.choose, "");
      prompt.disabled = true;
      options.unshift(prompt);
    }
    select.replaceChildren(...options);
    select.value = options[0].disabled ? "" : previous;
    chooseRoom();
  }
  if (dialog.open && !el("stats").hidden) {
    el("heading").textContent = t.profile;
    renderProfile();
  }
}

function render() {
  const t = labels[lang];
  document.documentElement.lang = lang;
  document.title = t.title;
  el("close").setAttribute("aria-label", t.close);
  document.querySelectorAll("[data-t]").forEach(item => item.textContent = t[item.dataset.t]);
  if (forbidden) el("login").querySelector("p").textContent = t.forbidden;
  el("language").textContent = lang === "ru" ? "UK" : "RU";
  el("notice").hidden = !message;
  el("notice").textContent = t[message] || "";
  updateControls();
  if (!state) return;
  document.querySelector("main").classList.remove("waiting");

  el("balance").textContent = state.balance?.toLocaleString(lang) || "—";
  buttons.forEach(button => {
    button.hidden = !state.actions.includes(button.dataset.action);
    if (!state.mode && button.dataset.action === "repeat" && state.balance < 2) button.textContent = t.reset;
  });
  renderMode();
  if (state.mode === "choose") return;
  // Сохраняем прокрутку длинных рук между фоновыми опросами.
  if (renderedSeats?.version !== state.version || renderedSeats.lang !== lang) {
    renderSeats();
    renderedSeats = { version: state.version, lang };
  }
  if (state.phase === "play" || !el("clock").hidden) renderTime();
}

function renderProfile() {
  const t = labels[lang];
  const profile = state.profile;
  const rate = profile.total_games ? 100 * profile.wins / profile.total_games : 0;
  const list = document.createElement("dl");
  const totals = {
    balance: state.balance.toLocaleString(lang), total: profile.total_games,
    wins: profile.wins, losses: profile.losses, draws: profile.draws,
    rate: rate.toLocaleString(lang, { maximumFractionDigits: 1 }) + "%",
  };
  for (const [key, value] of Object.entries(totals)) {
    const name = document.createElement("dt");
    const amount = document.createElement("dd");
    name.textContent = t[key];
    amount.textContent = value;
    list.append(name, amount);
  }
  el("stats").replaceChildren(node("rank", profile.title), list, node("badges", profile.achievements));
}

function historyRow(round) {
  const t = labels[lang];
  const article = document.createElement("article");
  const title = document.createElement("h3");
  title.textContent = t.round + " " + round.round + " · " + signed(round.delta);
  const describe = hand => hand.cards.join(" ") + " = " + hand.score;
  const lines = [t.dealer + " · " + describe(round.dealer)];
  for (const player of round.players || [{ hands: round.hands }]) {
    if (player.name) lines.push(player.name);
    player.hands.forEach((hand, index) => {
      const outcome = hand.delta > 0 ? t.win : hand.delta < 0 ? t.loss : t.draw;
      lines.push(t.hand + " " + (index + 1) + " · " + describe(hand));
      if (hand.moves.length) lines.push(hand.moves.map(move => t[move]).join(" → "));
      lines.push(t.stake + " " + hand.stake + " · " + outcome + " " + signed(hand.delta));
    });
  }
  lines.push(t.balance + " · " + round.balance.toLocaleString(lang));
  article.append(title, lines.join("\n"));
  return article;
}

async function loadHistory() {
  historyRequest?.abort();
  const controller = new AbortController();
  historyRequest = controller;
  const timeout = setTimeout(() => controller.abort(), 5000);
  const records = el("records");
  try {
    const response = await fetch(endpoint + "/history", {
      signal: controller.signal, headers: cloud ? { Authorization: "Bearer " + token } : {},
    });
    if (historyRequest !== controller) return;
    if (response.status === 401 || response.status === 403) return requestLaunch(response.status);
    if (!response.ok) throw new Error();
    const { rounds } = await response.json();
    if (historyRequest !== controller) return;
    records.replaceChildren(...rounds.map(historyRow));
    if (!rounds.length) records.textContent = labels[lang].empty;
  } catch {
    if (historyRequest === controller) records.textContent = labels[lang].historyError;
  } finally {
    clearTimeout(timeout);
  }
}

function showDetails(profile) {
  el("heading").textContent = profile ? labels[lang].profile : labels[lang].history;
  el("stats").hidden = !profile;
  el("records").hidden = profile;
  el("retention").hidden = profile;
  if (profile) renderProfile();
  el("records").textContent = "…";
  dialog.showModal();
  el("scroll").scrollTop = 0;
  if (!profile) loadHistory();
}
el("history").onclick = () => showDetails(false);
el("profile").onclick = () => showDetails(true);
const challenge = el("challenge");
el("openDuel").onclick = () => {
  const room = selectedRoom();
  challenge.dataset.room = room.key;
  challenge.dataset.version = state.version;
  el("challengeTitle").textContent = labels[lang].duel + " · " + room.title;
  el("duelForm").reset();
  challenge.showModal();
};
el("cancelDuel").onclick = () => challenge.close();
el("duelForm").onsubmit = event => {
  event.preventDefault();
  if (!challenge.open || locked()) return;
  challenge.close();
  sync("duel");
};
el("room").onchange = chooseRoom;
dialog.onclose = () => {
  historyRequest?.abort();
  historyRequest = undefined;
};

function requestLaunch(status) {
  challenge.close();
  el("openDuel").hidden = true;
  forbidden = status === 403;
  el("chooser").hidden = true;
  el("players").hidden = true;
  el("clock").hidden = true;
  el("hint").hidden = true;
  el("round").textContent = "";
  table.dataset.mode = "";
  table.dataset.phase = "";
  el("login").querySelector("p").textContent = labels[lang][forbidden ? "forbidden" : "enter"];
  background?.abort();
  background = undefined;
  dialog.close();
  token = undefined;
  state = undefined;
  message = "";
  document.querySelector("main").classList.add("waiting");
  el("betting").hidden = false;
  el("login").hidden = false;
}

let dueling = false;
async function sync(action = "", silent = false) {
  if (dueling || !el("login").hidden || busy || (action && locked())) return;
  if (silent && background) return;
  const controller = new AbortController();
  const polling = silent && state && message !== "offline";
  if (polling) {
    background = controller;
  } else {
    background?.abort();
    background = undefined;
    busy = true;
    updateControls();
  }
  let redraw = !polling;
  const timeout = setTimeout(() => controller.abort(), 5000);
  try {
    if (cloud && !token) {
      if (!telegram?.initData) return requestLaunch();
      const session = await fetch("/api/v1/session", {
        method: "POST", signal: controller.signal,
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ initData: telegram.initData }),
      });
      if (session.status === 401 || session.status === 403) return requestLaunch(session.status);
      if (!session.ok) throw new Error();
      const login = await session.json();
      token = login.token;
      if (["ru", "uk"].includes(login.locale)) lang = login.locale;
    }
    const options = { signal: controller.signal, headers: {} };
    if (cloud) options.headers.Authorization = "Bearer " + token;
    if (action) {
      const command = { version: state.version, action };
      if (action === "duel") {
        command.room = challenge.dataset.room;
        command.username = el("opponent").value;
      }
      if (action === "solo" || action === "table") command.room = el("room").value;
      if (action === "deal" || action === "bet") command.stake = Number(el("stake").value);
      options.method = "POST";
      options.headers["Content-Type"] = "application/json";
      options.body = JSON.stringify(command);
    }
    const response = await fetch(endpoint + (action ? "/actions" : ""), options);
    if (polling && background !== controller) return;
    if (response.status === 401 || response.status === 403) {
      redraw = true;
      return requestLaunch(response.status);
    }
    if (![200, 409, 422].includes(response.status)) throw new Error();
    const latest = await response.json();
    if (polling && background !== controller) return;
    if (latest.mode === "duel") {
      if (typeof startDuel !== "function") {
        message = "duelMissing";
        redraw = true;
        nextSync = Date.now() + 8000;
        return;
      }
      clearInterval(tablePoll);
      clearTimeout(cooldown);
      dueling = true;
      startDuel(latest, lang, token);
      return;
    }
    message = response.status === 409 ? "changed" : response.status === 422 ? (action === "duel" ? "duelDenied" : "denied") : "";
    const changed = state && (latest.version !== state.version || state.mode !== latest.mode);
    if (state && !changed) {
      redraw ||= latest.balance !== state.balance || latest.phase !== state.phase
        || JSON.stringify(latest.actions) !== JSON.stringify(state.actions)
        || JSON.stringify(latest.profile) !== JSON.stringify(state.profile)
        || JSON.stringify(latest.rooms) !== JSON.stringify(state.rooms);
    }
    state = latest;
    deadline = Date.now() + (state.remaining || 0) * 1000;
    redraw ||= changed;
    if (!redraw && !message && !el("notice").hidden) {
      el("notice").hidden = true;
      el("notice").textContent = "";
    }
    if (changed && state.phase === "result" && dialog.open && el("stats").hidden) loadHistory();
    if (action || changed) {
      clearTimeout(cooldown);
      cooldown = setTimeout(() => {
        cooldown = undefined;
        updateControls();
      }, 350);
    }
    nextSync = Date.now() + 3000;
  } catch {
    if (polling && background !== controller) return;
    message = "offline";
    redraw = true;
    nextSync = Date.now() + 8000;
  } finally {
    clearTimeout(timeout);
    if (polling) {
      if (background === controller) background = undefined;
    } else {
      busy = false;
    }
    if (!dueling && redraw) render();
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
const tablePoll = setInterval(() => {
  if (document.hidden || busy || !el("login").hidden) return;
  const playing = state?.phase === "play";
  if (playing || !el("clock").hidden) renderTime();
  if (Date.now() >= nextSync || (playing && message !== "offline" && Date.now() >= deadline)) sync("", true);
}, 250);
render();
telegram?.ready();
telegram?.expand();
sync();
