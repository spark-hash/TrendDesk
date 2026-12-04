'use strict';
(() => {
  const key = 'td-theme';
  const system = window.matchMedia('(prefers-color-scheme: dark)');
  const choices = ['dark', 'light', 'system'];
  let preference = 'dark';
  function apply(value) {
    preference = choices.includes(value) ? value : 'dark';
    document.documentElement.dataset.theme = preference === 'system'
      ? (system.matches ? 'dark' : 'light') : preference;
    const picker = document.getElementById('theme-choice');
    if (picker) picker.value = preference;
  }
  try { apply(localStorage.getItem(key)); } catch { apply('dark'); }
  system.addEventListener('change', () => { if (preference === 'system') apply(preference); });
  window.addEventListener('storage', event => {
    if (event.key === key || event.key === null) apply(event.newValue);
  });
  document.addEventListener('DOMContentLoaded', () => {
    const picker = document.getElementById('theme-choice');
    if (!picker) return;
    picker.value = preference;
    picker.addEventListener('change', () => {
      apply(picker.value);
      try { localStorage.setItem(key, preference); } catch { /* Available for this tab. */ }
    });
  });
})();
