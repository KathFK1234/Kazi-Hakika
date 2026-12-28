// Applies a saved light/dark choice and a collapsed left pane before the page
// paints (no flash, no jump). Loaded as a plain script from <head>; mirrors
// src/theme.ts and src/pane.ts.
;(function () {
  try {
    var saved = window.localStorage.getItem('kh-theme')
    if (saved === 'light' || saved === 'dark') document.documentElement.dataset.theme = saved
    if (window.localStorage.getItem('kh-pane') === 'slim') document.documentElement.dataset.pane = 'slim'
  } catch {
    // Storage blocked: follow the device setting.
  }
})()
