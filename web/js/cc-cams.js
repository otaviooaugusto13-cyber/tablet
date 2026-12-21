/* Aba 6 · Câmeras: mosaico 2x2 para WebRTC (go2rtc / MediaMTX). A Pi NÃO decodifica nem grava vídeo:
   cada slot só abre um iframe com a página WebRTC servida pelo go2rtc/MediaMTX (URL em CC_CAMn_URL). */
(function () {
  'use strict';
  const { h } = CC;
  const icon = () => h('svg', { viewBox: '0 0 24 24' }, h('path', { d: 'M3 7h11v10H3zM14 11l7-4v10l-7-4' }));

  CC.registerTab('cams', 'Câmeras', {
    build(root) {
      this.grid = h('div', { class: 'cams' });
      root.append(h('div', { class: 'card' }, h('div', { class: 'ch' }, h('h2', { text: 'Mosaico de câmeras' }), h('div', { class: 'sp' }), h('span', { class: 'sub', text: 'RTSP → WebRTC · sem gravação na Pi' })), this.grid));
      this.draw();
      CC.cfgListeners.push(() => this.draw());
    },
    draw() {
      const cams = (CC.cfg && CC.cfg.cameras) || [1, 2, 3, 4].map((n) => ({ slot: n, name: 'Câmera ' + n, url: '' }));
      CC.clear(this.grid);
      for (const c of cams) {
        const ok = /^https?:\/\//i.test(c.url || '');
        const cell = h('div', { class: 'cam' }, h('span', { class: 'nm', text: c.name }));
        if (ok) cell.append(h('iframe', { src: c.url, loading: 'lazy', allow: 'autoplay; fullscreen', referrerpolicy: 'no-referrer', title: c.name }));
        else cell.append(h('div', { class: 'ph' }, icon(), 'CÂMERA NÃO CONFIGURADA'));
        this.grid.append(cell);
      }
    },
    onshow() { this.draw(); },
  });
  // os iframes só existem enquanto a aba está aberta: ao sair, descarrega o vídeo (poupa a rede e a bateria do tablet)
  const orig = CC.show;
  CC.show = function (id) { if (CC.current === 'cams' && id !== 'cams' && CC.tabs.cams.grid) CC.tabs.cams.grid.querySelectorAll('iframe').forEach((f) => f.remove()); return orig.call(CC, id); };
})();
