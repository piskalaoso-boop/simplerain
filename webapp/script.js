const tg = window.Telegram?.WebApp;
if (tg) {
  tg.ready();
  tg.expand();
}

const player = document.getElementById("music-player");

window.playMusic = function playMusic() {
  if (!player) return;
  player.play();
};

window.pauseMusic = function pauseMusic() {
  if (!player) return;
  player.pause();
};
