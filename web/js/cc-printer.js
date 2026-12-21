/* Aba 3 · Impressora 3D (OctoPrint · Elegoo Neptune 3) */
(function () {
  'use strict';
  const { h, num, fmt, dash } = CC;

  CC.registerTab('printer', 'Impressora', {
    build(root) {
      this.bar = CC.bar('xl');
      this.pct = h('div', { class: 'big', style: { fontSize: 'clamp(48px,9vw,110px)' }, text: dash });
      this.state = h('span'); this.file = h('div', { class: 'sub' }); this.eta = h('div', { class: 'sub' }); this.msg = h('div');
      this.nozzle = h('div', { class: 'big' }); this.nozzleT = h('div', { class: 'sub' }); this.bed = h('div', { class: 'big' }); this.bedT = h('div', { class: 'sub' });
      const cmd = (label, cmd, cls, confirm) => h('button', { class: 'btn ' + (cls || ''), type: 'button', 'data-cmd': cmd, onclick: async (e) => {
        if (confirm && !(await CC.confirm(confirm))) return;
        await CC.act(e.currentTarget, () => CC.post('/api/octoprint/command', confirm ? { cmd, confirm: true } : { cmd }), label);
        CC.tick(true);
      } }, label);
      this.btns = { preheat: cmd('🔥 Pré-aquecer PLA', 'preheat_pla', 'primary'), home: cmd('⌂ Home', 'home'), cool: cmd('❄ Resfriar', 'cooldown'),
        pause: cmd('⏸ Pausar', 'pause'), resume: cmd('▶ Retomar', 'resume'),
        cancel: cmd('■ Cancelar', 'cancel', 'danger', { title: 'Cancelar impressão', text: 'A peça em andamento será perdida. Cancelar mesmo?', label: 'Cancelar impressão', danger: true }) };
      root.append(h('div', { class: 'grid' },
        h('div', { class: 'card s8' }, h('div', { class: 'ch' }, h('h2', { text: 'Progresso' }), h('div', { class: 'sp' }), this.state),
          h('div', { class: 'row', style: { alignItems: 'baseline', justifyContent: 'space-between' } }, this.pct, h('div', { style: { textAlign: 'right' } }, this.eta, this.file)),
          h('div', { style: { margin: '14px 0 6px' } }, this.bar), this.msg),
        h('div', { class: 'card s4' }, h('div', { class: 'ch' }, h('h2', { text: 'Temperaturas' })),
          h('div', { class: 'sub', text: 'BICO' }), this.nozzle, this.nozzleT, h('div', { class: 'sub', style: { marginTop: '12px' }, text: 'MESA' }), this.bed, this.bedT),
        h('div', { class: 'card s12' }, h('div', { class: 'ch' }, h('h2', { text: 'Controle' })), h('div', { class: 'row' }, ...Object.values(this.btns)))));
    },
    render(p) {
      const T = this;
      const off = !p || p.estado !== 'ONLINE';
      const badge = CC.badge(!p ? 'OFFLINE' : p.estado); T.state.replaceWith(badge); T.state = badge;
      const busy = !off && (p.imprimindo || p.pausada), conn = !off && p.conectada;
      CC.clear(T.msg);
      if (off) {
        T.pct.textContent = dash; T.bar.set(0); T.eta.textContent = ''; T.file.textContent = '';
        T.msg.append(CC.empty(!p ? 'SEM RESPOSTA DA PI' : p.estado, !p ? '' : p.motivo));
        T.nozzle.textContent = T.bed.textContent = dash; T.nozzleT.textContent = T.bedT.textContent = '';
      } else {
        T.pct.textContent = busy && p.progresso != null ? num(p.progresso, 0) + '%' : conn ? 'LIVRE' : 'DESCONECTADA';
        T.bar.set(busy ? p.progresso : 0);
        T.eta.textContent = busy ? `restam ${fmt.dur(p.restante_s)} · decorridos ${fmt.dur(p.decorrido_s)}` : `OctoPrint: ${p.octoprint_estado}`;
        T.file.textContent = busy && p.arquivo ? p.arquivo : '';
        const t = (o) => (o && typeof o.atual === 'number' ? o.atual.toFixed(1) + '°C' : dash), a = (o) => (o && o.alvo ? `alvo ${o.alvo}°C` : 'alvo desligado');
        T.nozzle.textContent = t(p.bico); T.nozzleT.textContent = conn ? a(p.bico) : 'impressora desconectada do OctoPrint';
        T.bed.textContent = t(p.mesa); T.bedT.textContent = conn ? a(p.mesa) : '';
        if (!conn) T.msg.append(CC.empty('Impressora desconectada', 'ligue-a e conecte a porta USB no OctoPrint'));
      }
      const B = T.btns;
      for (const k of ['preheat', 'home', 'cool']) B[k].disabled = off || !conn || busy;
      B.pause.disabled = off || !(p && p.imprimindo); B.resume.disabled = off || !(p && p.pausada); B.cancel.disabled = off || !busy;
    },
  });
  CC.poll('printer', async () => { const r = await CC.get('/api/octoprint/status'); CC.tabs.printer.render(r.ok ? r.data : null); }, 3000, ['printer']);
})();
