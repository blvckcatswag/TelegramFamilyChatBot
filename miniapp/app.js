"use strict";

const labels = {
  ru: {
    title: "Семейный стол", round: "Раздача", demo: "ДЕМО", language: "Українська",
    hit: "Ещё", stand: "Хватит", double: "Удвоить", repeat: "Сыграть ещё",
    history: "История", empty: "Заверши раздачу, чтобы увидеть результат.",
    turn: "Твой ход", result: "Итог", hand: "Рука", dealer: "Дилер", close: "Закрыть",
    balance: "Баланс", bet: "Ставка", hidden: "Закрытая карта", seconds: "с",
    opening: "Две руки после сплита", perHand: "Ставка за руку", deal: "Раздать карты",
    invalid: "Чётное число от 2 до 10 000 000", low: "Не хватает фишек", reserve: "Резерв",
    emptyWallet: "Мало фишек. Обнови страницу для новой демосессии.",
    tip: "Чаевые", tipHint: "У кота есть секрет…",
    thanks: "Мур-р! На рыбку!", ready: "Мяу! Следующий перебор спасу.",
    saved: "Кот заменил карту", spent: "Фух! Вытянул тебя на 21!",
    expired: "Ни одного спасения. Мур!", more: "Мур! Бонус уже был.", profile: "Профиль", session: "С начала сессии",
    rounds: "Завершено раздач", wins: "Победы", draws: "Ничьи", losses: "Поражения",
    earned: "Выиграно", lost: "Проиграно", net: "Чистый итог", rate: "Доля побед",
    rules: "Исход по сумме двух рук до чаевых. Чистый итог учитывает все чаевые.",
  },
  uk: {
    title: "Сімейний стіл", round: "Роздача", demo: "ДЕМО", language: "Русский",
    hit: "Ще", stand: "Досить", double: "Подвоїти", repeat: "Зіграти ще",
    history: "Історія", empty: "Заверши роздачу, щоб побачити результат.",
    turn: "Твій хід", result: "Підсумок", hand: "Рука", dealer: "Дилер", close: "Закрити",
    balance: "Баланс", bet: "Ставка", hidden: "Закрита карта", seconds: "с",
    opening: "Дві руки після спліту", perHand: "Ставка за руку", deal: "Роздати карти",
    invalid: "Парне число від 2 до 10 000 000", low: "Бракує фішок", reserve: "Резерв",
    emptyWallet: "Замало фішок. Онови сторінку для нової демосесії.",
    tip: "Чайові", tipHint: "У кота є таємниця…",
    thanks: "Мур-р! На рибку!", ready: "Няв! Наступний перебір за мною.",
    saved: "Кіт замінив карту", spent: "Дідько! Витягнув тебе на 21!",
    expired: "Жодного порятунку. Мур!", more: "Мур! Бонус уже був.", profile: "Профіль", session: "Від початку сесії",
    rounds: "Завершено роздач", wins: "Перемоги", draws: "Нічиї", losses: "Поразки",
    earned: "Виграно", lost: "Програно", net: "Чистий підсумок", rate: "Частка перемог",
    rules: "Результат за сумою обох рук до чайових. Чистий підсумок враховує всі чайові.",
  },
};

// В фиксированной раздаче туз появляется только как спасение при 20 очках.
function newRound(number, bet) {
  return {
    number, active: 0, tips: 0, rescued: false, message: "tipHint",
    dealer: ["7♦", "10♥"],
    hands: [
      { cards: ["8♠", "3♥"], draw: ["9♣", "6♥"], bet },
      { cards: ["8♣", "K♦"], draw: ["6♠"], bet },
    ],
  };
}

function score(cards) {
  return cards.reduce((sum, card) => sum + (card.startsWith("A") ? 1 : parseInt(card, 10) || 10), 0);
}

function difference(hand, dealer) {
  const points = score(hand.cards);
  return points > 21 ? -hand.bet : Math.sign(points - score(dealer)) * hand.bet;
}

function play(round, action) {
  const hand = round.hands[round.active];
  if (!hand || (action === "double" && hand.cards.length !== 2)) return;
  if (action === "double") hand.bet *= 2;
  if (action !== "stand") {
    hand.cards.push(hand.draw.shift());
    if (score(hand.cards) > 21 && round.tips >= 10 && !round.rescued) {
      hand.replaced = hand.cards.pop();
      hand.cards.push(score(hand.cards) === 20 ? "A♣" : "3♠");
      round.rescued = true;
      round.message = "spent";
    }
  }
  if (action === "hit" && score(hand.cards) < 21) return;
  round.active++;
  if (round.active === round.hands.length) {
    round.result = round.hands.reduce((sum, h) => sum + difference(h, round.dealer), 0);
  }
}

const byId = id => document.getElementById(id);
const historyDialog = document.querySelector("dialog");
const records = [];
const turnSeconds = 24;
const startingBalance = 5000;
const stats = { rounds: 0, wins: 0, losses: 0, earned: 0, lost: 0, tips: 0 };
let round = null;
let lang = "ru";
let remaining = turnSeconds;
let blockedUntil = 0;
let clockStarted = false;

function signed(value) {
  return value > 0 ? "+" + value : String(value);
}

function cardsMarkup(cards, hidden = false) {
  const row = cards.map(card => {
    const suit = card.slice(-1);
    const color = "♥♦".includes(suit) ? " red" : "";
    return `<span class="card${color}">${card.slice(0, -1)}<b>${suit}</b></span>`;
  });
  if (hidden) row.push(`<span class="card back" role="img" aria-label="${labels[lang].hidden}"></span>`);
  return `<div class="cards">${row.join("")}</div>`;
}

function seat(cards, hidden = false) {
  return cardsMarkup(cards, hidden) + `<strong class="total">${score(cards)}</strong>`;
}

function renderHand(hand, index) {
  const t = labels[lang];
  const active = round.active === index;
  const stake = round.result === undefined
    ? `<i class="coin" title="${t.bet}"></i>${hand.bet}`
    : signed(difference(hand, round.dealer));
  return `<div class="hand${active ? " active" : ""}" role="group"
      aria-label="${t.hand} ${index + 1}${active ? ", " + t.turn : ""}">
    ${cardsMarkup(hand.cards)}
    <div class="stake">${score(hand.cards)} · ${stake}</div>
  </div>`;
}

function renderClock() {
  byId("timer").textContent = round.result === undefined
    ? remaining + " " + labels[lang].seconds
    : signed(round.result);
}

function net() {
  return stats.earned - stats.lost - stats.tips;
}

function playing() {
  return round !== null && round.result === undefined;
}

function available() {
  const reserved = playing() ? round.hands.reduce((sum, hand) => sum + hand.bet, 0) : 0;
  return startingBalance + net() - reserved;
}

function recordRound() {
  if (round.message === "ready") round.message = "expired";
  stats.rounds++;
  if (round.result > 0) {
    stats.wins++;
    stats.earned += round.result;
  } else if (round.result < 0) {
    stats.losses++;
    stats.lost -= round.result;
  }
  records.unshift(round);
  if (records.length > 10) records.pop();
}

const dealButton = document.querySelector('[data-action="deal"]');
const stakeInput = byId("stake");
const chips = document.querySelectorAll("[data-chip]");

function selectedStake() {
  const value = stakeInput.value.trim();
  const bet = Number(value);
  return /^\d+$/.test(value) && bet >= 2 && bet <= 10000000 && bet % 2 === 0 ? bet : 0;
}

function renderBet() {
  const t = labels[lang];
  const bet = selectedStake();
  const balance = available();
  chips.forEach(chip => {
    const value = Number(chip.dataset.chip);
    chip.disabled = 2 * value > balance;
    chip.setAttribute("aria-pressed", String(value === bet));
  });
  const reserve = byId("reserve");
  if (balance < 4) reserve.textContent = t.emptyWallet;
  else if (!bet) reserve.textContent = t.invalid;
  else if (bet * 2 > balance) reserve.textContent = t.low;
  else reserve.textContent = `${t.reserve} · ${bet} × 2 = ${bet * 2}`;
  dealButton.disabled = !bet || bet * 2 > balance;
  stakeInput.setAttribute("aria-invalid", String(dealButton.disabled));
}

function renderTable() {
  const t = labels[lang];
  const done = !playing();
  byId("dealer").innerHTML = seat(done ? round.dealer : round.dealer.slice(0, 1), !done);
  byId("left").innerHTML = seat(["10♣", "6♦"]);
  byId("right").innerHTML = seat(["9♠", "7♠"]);
  byId("hands").innerHTML = round.hands.map(renderHand).join("");
  byId("status").textContent = done ? t.result : t.turn;
  byId("timer").classList.toggle("result", done);
  renderClock();
  byId("meow").textContent = t[round.message];
  byId("progress").textContent = round.tips < 10 ? round.tips + " / 10" : "✓ " + round.tips;
  byId("tip").disabled = done || available() < 1;
}

function render() {
  const t = labels[lang];
  document.documentElement.lang = lang;
  document.title = t.title;
  document.querySelectorAll("[data-t]").forEach(el => el.textContent = t[el.dataset.t]);
  byId("language").textContent = lang === "ru" ? "UK" : "RU";
  byId("language").setAttribute("aria-label", t.language);
  byId("close").setAttribute("aria-label", t.close);
  byId("round").textContent = t.round + " " + (round ? round.number : 18 + stats.rounds);
  byId("balance").textContent = available().toLocaleString(lang);
  byId("balance").setAttribute("aria-label", t.balance + " " + available());
  byId("betting").hidden = Boolean(round);
  byId("tip").hidden = !round;
  if (round) renderTable();
  else renderBet();

  document.querySelectorAll("[data-action]").forEach(button => {
    const action = button.dataset.action;
    if (!round) button.hidden = action !== "deal";
    else if (!playing()) button.hidden = action !== "repeat";
    else {
      const hand = round.hands[round.active];
      button.hidden = action === "deal" || action === "repeat" ||
        (action === "double" && hand.cards.length !== 2);
      if (action === "double") button.disabled = hand.bet > available();
    }
  });
}

function act(action) {
  const now = performance.now();
  if (now < blockedUntil || historyDialog.open) return;
  if (action === "deal") {
    const bet = selectedStake();
    if (round || !bet || bet * 2 > available()) return;
    round = newRound(18 + stats.rounds, bet);
    clockStarted = false;
  } else if (action === "repeat") {
    if (!round || playing()) return;
    round = null;
  } else {
    if (!playing()) return;
    if (action === "double" && round.hands[round.active].bet > available()) return;
    play(round, action);
    clockStarted = true;
    if (!playing()) recordRound();
  }
  blockedUntil = now + 400;
  remaining = turnSeconds;
  render();
}

function historyEntry(item) {
  const t = labels[lang];
  const hands = item.hands.map((hand, i) => {
    const saved = hand.replaced ? `<br>🐾 ${t.saved} · ${hand.replaced} → ${hand.cards.at(-1)}` : "";
    return `<div>${t.hand} ${i + 1} · ${hand.cards.join(" ")} = ${score(hand.cards)}${saved}
      <br>${t.bet} ${hand.bet} · ${t.result} ${signed(difference(hand, item.dealer))}</div>`;
  });
  return `<article>
    <h3>${t.round} ${item.number} · ${signed(item.result)}</h3>
    <div>${t.dealer} · ${item.dealer.join(" ")} = ${score(item.dealer)}</div>
    ${hands.join("")}
    <div>${t.tip} · ${item.tips} · ${t.net} ${signed(item.result - item.tips)}</div>
  </article>`;
}

function profileMarkup() {
  const t = labels[lang];
  const rate = stats.rounds ? (100 * stats.wins / stats.rounds).toLocaleString(lang, { maximumFractionDigits: 1 }) : "0";
  const rows = {
    rounds: stats.rounds, wins: stats.wins, draws: stats.rounds - stats.wins - stats.losses,
    losses: stats.losses, rate: rate + "%", earned: stats.earned, lost: stats.lost,
    tip: stats.tips, net: signed(net()),
  };
  return `<h3>${t.session}</h3><dl>${Object.entries(rows).map(([name, value]) =>
    `<dt>${t[name]}</dt><dd>${value}</dd>`).join("")}</dl><small>${t.rules}</small>`;
}

function openDetails(profile) {
  const t = labels[lang];
  byId("heading").textContent = profile ? t.profile : t.history;
  byId("stats").innerHTML = profile ? profileMarkup() : "";
  byId("historyTitle").hidden = !profile;
  byId("records").innerHTML = records.length ? records.map(historyEntry).join("") : t.empty;
  historyDialog.showModal();
  byId("scroll").scrollTop = 0;
}

byId("profile").onclick = () => openDetails(true);
byId("history").onclick = () => openDetails(false);
stakeInput.oninput = renderBet;
chips.forEach(chip => {
  chip.onclick = () => {
    stakeInput.value = chip.dataset.chip;
    renderBet();
  };
});
byId("tip").onclick = () => {
  if (!playing() || historyDialog.open || available() < 1) return;
  stats.tips++;
  round.tips++;
  round.message = round.rescued ? "more" : round.tips >= 10 ? "ready" : "thanks";
  render();
};
byId("language").onclick = () => {
  lang = lang === "ru" ? "uk" : "ru";
  render();
};
document.querySelectorAll("[data-action]").forEach(button => {
  button.onclick = () => act(button.dataset.action);
});

// Дадим осмотреть стол. Таймер идёт после первого действия, пока виден стол.
setInterval(() => {
  if (!clockStarted || document.hidden || historyDialog.open || !playing()) return;
  remaining--;
  if (remaining <= 0) act("stand");
  else renderClock();
}, 1000);
render();
