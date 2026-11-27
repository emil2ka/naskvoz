// Раскладка до первого кадра: панели начинаются под верхней полосой и кончаются над нижней панелью вкладок,
// какой бы высоты они ни были (на телефоне вкладки уезжают вниз). Обычный скрипт в конце body, без отложенной загрузки.
(function () {
  var root = document.documentElement, bar = document.querySelector('.bar'), tabs = document.querySelector('.tabs');
  if (!bar) return;
  function fit() {
    root.style.setProperty('--top', Math.round(bar.getBoundingClientRect().bottom + 12) + 'px');
    var bottom = 16;
    if (tabs) {
      var r = tabs.getBoundingClientRect();
      if (r.height && r.top > window.innerHeight / 2) bottom = Math.round(window.innerHeight - r.top + 12);
    }
    root.style.setProperty('--bottom', bottom + 'px');
  }
  fit();
  if (window.ResizeObserver) { var ro = new ResizeObserver(fit); ro.observe(bar); if (tabs) ro.observe(tabs); }
  addEventListener('resize', fit);
})();
