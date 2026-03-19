const tg = window.Telegram.WebApp;
tg.ready();
tg.expand();

const queryInput = document.getElementById("query");
const searchBtn = document.getElementById("searchBtn");
const chipsRoot = document.getElementById("chips");

const popular = [
  "Imagine Dragons Believer",
  "Eminem Lose Yourself",
  "Queen Bohemian Rhapsody",
  "Arctic Monkeys 505",
  "Linkin Park Numb",
];

function sendSearch(query) {
  const clean = String(query || "").trim();
  if (!clean) return;

  tg.sendData(JSON.stringify({ action: "search", query: clean }));
  tg.HapticFeedback.notificationOccurred("success");
}

searchBtn.addEventListener("click", () => sendSearch(queryInput.value));
queryInput.addEventListener("keydown", (e) => {
  if (e.key === "Enter") sendSearch(queryInput.value);
});

popular.forEach((title) => {
  const btn = document.createElement("button");
  btn.className = "chip";
  btn.textContent = title;
  btn.addEventListener("click", () => {
    queryInput.value = title;
    sendSearch(title);
  });
  chipsRoot.appendChild(btn);
});
