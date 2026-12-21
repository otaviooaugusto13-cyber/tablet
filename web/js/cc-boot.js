/* Inicialização: modo convidado (QR da Dropzone), primeira configuração, relógio, polling. */
(function () {
  'use strict';
  const { $ } = CC;

  // Convidado: QR traz  #drop=TOKEN  (fragmento nunca vai ao servidor). Libera SÓ a Dropzone neste aparelho (sessão).
  const m = /[#&]drop=([^&]+)/.exec(location.hash);
  if (m) { CC.guestToken(decodeURIComponent(m[1])); history.replaceState(null, '', location.pathname + location.search); }

  CC.buildShell();
  if (CC.guest) {
    for (const id of CC.order) if (id !== 'drop') { $('#nb-' + id).style.display = 'none'; }
    $('#con').style.display = 'none'; $('#btn-settings').style.display = 'none'; $('#b-link').style.display = 'none';
    $('#host-sub').textContent = 'modo convidado · Dropzone';
  } else {
    CC.initConsole();
    $('#btn-settings').addEventListener('click', CC.openSettings);
    $('#host-sub').textContent = location.host || 'local';
  }
  CC.startClock(); CC.applyPrefs();

  const wanted = CC.guest ? 'drop' : (location.hash === '#dropzone' ? 'drop' : CC.store.get('cc.tab', 'hud'));
  CC.show(CC.tabs[wanted] ? wanted : 'hud');
  if (!CC.guest && !CC.store.get('cc.token')) CC.openSettings();       // primeira vez: pede o token
  CC.loadConfig();
  setInterval(() => CC.tick(false), 1000);
})();
