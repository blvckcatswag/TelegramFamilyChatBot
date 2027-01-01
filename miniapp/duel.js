"use strict";

function startDuel(initial, language, bearer) {
  const scene = document.getElementById("duelScene").content.cloneNode(true);
  document.querySelectorAll("link[rel=stylesheet]").forEach(link => link.remove());
  document.body.replaceChildren(scene);
  const $ = selector => document.querySelector(selector);
  const main = $("#duel"), action = $("#action"), decline = $("#decline"), sound = $("#sound");
  const url = "/api/v1/table";
  const headers = { Authorization: "Bearer " + bearer };
  const copy = {
    ru: {
      waiting: "Дуэль", expired: "Закрыто", rolling: "Замри…", fired: "Бах!", finished: "Итог",
      win: "Победа!", loss: "Промах!", rematch: "Реванш?", offered: "Реванш?",
      you: "Ты", viewer: "Зритель", challenger: "Инициатор", opponent: "Соперник", winner: "Победитель",
      accept: "Принять", decline: "Отказаться", offer: "Предложить", agree: "Согласиться", audio: "Звук",
      joke: "Кто зарядил мою праздничную пушку?!", sheriff: "ШЕРИФ МУР", hush: "Тише… Даже блохи замерли.", closed: "Вызов больше не действует.",
      intro: m => "Шансы 50/50. Мут на " + m + " мин. Админу — 10% свободного баланса, минимум 100, до нуля.",
      retry: "Проигравший может предложить реванш.", asked: "Ждём согласия победителя.",
      double: "Вторая победа подряд удвоит наказание. При смене победителя — обычное.",
      mute: "Мут, мин.", fine: "Штраф", none: "Без наказания", won: "В яблочко!", lost: "Зато шляпа цела.",
      offline: "Связь прервалась. Проверяем результат…", denied: "Ход недоступен.",
      forbidden: "Нет доступа. Открой дуэль заново в чате."
    },
    uk: {
      waiting: "Дуель", expired: "Закрито", rolling: "Завмри…", fired: "Бах!", finished: "Підсумок",
      win: "Перемога!", loss: "Повз ціль!", rematch: "Реванш?", offered: "Реванш?",
      you: "Ти", viewer: "Глядач", challenger: "Ініціатор", opponent: "Суперник", winner: "Переможець",
      accept: "Прийняти", decline: "Відмовитись", offer: "Запропонувати", agree: "Погодитись", audio: "Звук",
      joke: "Хто зарядив мою святкову гармату?!", sheriff: "ШЕРИФ МУР", hush: "Тихіше… Навіть блохи завмерли.", closed: "Виклик уже не діє.",
      intro: m => "Шанси 50/50. Мут на " + m + " хв. Адміну — 10% вільного балансу, мінімум 100, до нуля.",
      retry: "Переможений може запропонувати реванш.", asked: "Чекаємо згоди переможця.",
      double: "Друга перемога поспіль подвоїть покарання. Зміна переможця — звичайне покарання.",
      mute: "Мут, хв", fine: "Штраф", none: "Без покарання", won: "У яблучко!", lost: "Зате капелюх цілий.",
      offline: "Зв’язок перервався. Перевіряємо результат…", denied: "Хід недоступний.",
      forbidden: "Немає доступу. Відкрий дуель знову в чаті."
    }
  };
  let state, deadline, busy = false, notice = "", enabled = true, portraitRequested = false;
  let nextRead = 0, polling;
  const terminal = () => ["finished", "expired"].includes(state.phase) || notice === "forbidden";

  async function portrait() {
    portraitRequested = true;
    try {
      const response = await fetch(url + "/photo", { headers });
      if (!response.ok) return;
      const reader = new FileReader();
      reader.onload = () => {
        $("#portrait").onload = () => { $("#portrait").hidden = false; };
        $("#portrait").src = reader.result;
      };
      reader.readAsDataURL(await response.blob());
    } catch {
      // Без фото остаётся штатная мишень.
    }
  }

  function play(clip) {
    if (!enabled || document.hidden) return;
    clip.play().catch(error => {
      if (error.name === "AbortError") return;
      enabled = false;
      render();
    });
  }

  function render() {
    const t = copy[language];
    const { phase, role, winner, actions, penalty } = state;
    document.documentElement.lang = language;
    document.title = t.waiting;
    main.dataset.phase = phase;
    if (terminal()) $("#countdown").textContent = "";
    $("#lang").textContent = language === "ru" ? "UK" : "RU";
    sound.setAttribute("aria-label", t.audio);
    sound.setAttribute("aria-pressed", String(enabled));
    const won = winner === role;
    let title = t[phase], quip = t.intro(state.minutes);
    if (phase === "rolling") {
      quip = t.hush;
      if (main.classList.contains("fired")) title = t.fired;
    } else if (phase === "expired") quip = t.closed;
    else if (phase === "rematch" || phase === "offered") {
      quip = (phase === "rematch" ? t.retry : t.asked) + " " + t.double;
    } else if (phase === "finished") {
      const result = role === "viewer" ? "" : won ? t.won : t.lost;
      if (role !== "viewer") title = won ? t.win : t.loss;
      quip = result + " " + t[penalty] + (penalty === "none" ? "" : ": " + state.amount);
    }
    main.classList.toggle("rare", state.rare);
    if (state.rare && main.classList.contains("fired")) quip = t.joke;
    $("h1").textContent = title;
    $("h1").classList.toggle("long", title.length > 7);
    const sides = role === "opponent" ? ["opponent", "challenger"] : ["challenger", "opponent"];
    document.querySelectorAll(".players div").forEach((panel, index) => {
      const side = sides[index];
      panel.querySelector("span").textContent = state[side + "_name"];
      const label = winner === side && phase !== "rolling" ? t.winner : t[side];
      panel.querySelector("small").textContent = (role === side ? t.you + " · " : "") + label;
    });
    $("aside b").textContent = t.sheriff;
    $("#quip").textContent = quip;
    $("#duelStatus").textContent = notice ? t[notice] : role === "viewer" ? t.viewer : "";
    action.dataset.move = actions[0] || "";
    action.textContent = t[actions[0]] || "";
    action.hidden = !actions.length;
    decline.hidden = !actions.includes("decline");
    decline.textContent = t.decline;
    action.disabled = decline.disabled = busy || notice === "offline" || terminal() || Date.now() >= deadline;
  }

  function apply(latest) {
    const changed = latest.version !== state?.version;
    state = latest;
    deadline = Date.now() + (state.deadline - state.now) * 1000;
    if (changed) {
      main.className = "";
      if (state.phase === "rolling") {
        const remaining = deadline - Date.now();
        if (remaining > 1150) {
          main.className = "armed";
          play($("#cock"));
        } else if (remaining > 0) {
          main.className = "fired";
          if (remaining > 900) play($("#shot"));
        }
      } else if (state.winner === state.role) main.className = "win";
    }
    if (!portraitRequested && state.role !== "viewer" && state.hasOpponent) portrait();
    nextRead = Math.min(Date.now() + 1200, deadline + 30);
    render();
  }

  async function sync(move) {
    if (busy || terminal() || (!move && polling)) return;
    const controller = new AbortController();
    if (move) {
      polling?.abort();
      polling = undefined;
      busy = true;
      render();
    } else polling = controller;
    const timeout = setTimeout(() => controller.abort(), 6000);
    try {
      const options = { headers, signal: controller.signal };
      if (move) {
        options.method = "POST";
        options.headers = { ...headers, "Content-Type": "application/json" };
        options.body = JSON.stringify({ action: move, version: state.version });
      }
      const response = await fetch(url + (move ? "/actions" : ""), options);
      if (!move && polling !== controller) return;
      if ([401, 403].includes(response.status)) {
        notice = "forbidden";
        return;
      }
      if (![200, 409, 422].includes(response.status)) throw new Error();
      const latest = await response.json();
      if (!move && polling !== controller) return;
      notice = response.status === 422 ? "denied" : "";
      apply(latest);
    } catch {
      if (!move && polling !== controller) return;
      notice = "offline";
      nextRead = Date.now() + (move ? 0 : 2000);
    } finally {
      clearTimeout(timeout);
      if (move) busy = false;
      if (polling === controller) polling = undefined;
      render();
    }
  }

  function tick() {
    if (document.hidden || terminal()) return;
    const remaining = deadline - Date.now();
    $("#countdown").textContent = Math.max(0, Math.ceil(remaining / 1000)) + " с";
    if (remaining <= 0) action.disabled = decline.disabled = true;
    if (remaining <= 1150 && main.classList.contains("armed")) {
      main.className = remaining > 0 ? "fired" : "";
      if (remaining > 900) play($("#shot"));
      render();
    }
    if (Date.now() >= nextRead) sync();
  }

  action.onclick = () => sync(action.dataset.move);
  decline.onclick = () => sync("decline");
  $("#lang").onclick = () => {
    language = language === "ru" ? "uk" : "ru";
    render();
  };
  sound.onclick = () => {
    enabled = !enabled;
    if (enabled) play($("#cock"));
    else [$("#cock"), $("#shot")].forEach(clip => clip.pause());
    render();
  };
  document.addEventListener("visibilitychange", () => { if (!document.hidden) sync(); });
  apply(initial);
  tick();
  setInterval(tick, 80);
}
